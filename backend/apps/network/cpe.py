"""Customer routers that set themselves up (zero-touch) and report in, with an admin on/off switch.

How a router gets online, and why nobody can get free internet through it:

1. In the store, staff register the router (serial + WAN MAC) and get a one-time *setup key*. The bootstrap script
   (pasted into the router once) holds that key and a temporary *setup login*.
2. Staff — or the technician on that customer's open installation job — assign the router to the customer.
3. Only when the customer's plan is paid does NetPilot create the setup login on RADIUS. It lasts 24 hours, runs at
   2 Mbps, and the site router's firewall lets it reach nothing but NetPilot (walled garden).
4. Plugged in at the customer's home, the router signs in with the setup login and asks NetPilot for its settings
   (serial + MAC + setup key). NetPilot checks all of it again; any mismatch is refused and flagged.
5. The answer is the customer's own internet login and a 1-minute check-in. The setup key is burnt, the setup login
   deleted, and the router gets its own device token for check-ins.

Afterwards the internet login is still decided by RADIUS, paid-until times and the 5-minute paid-access guard — the
router never switches internet on by itself. The admin switch (off) blocks the login whatever the payments say.
"""
import hashlib
import hmac
import logging
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.core.audit import audit
from apps.core.integrations import integration_mode

from .models import CustomerRouter

logger = logging.getLogger("netpilot.cpe")

SETUP_LOGIN_HOURS = 24
SETUP_PROFILE = "np-setup"
OFFLINE_ALERT_AFTER = timedelta(minutes=10)


class Refused(Exception):
    """The router may not get settings. `status` is the HTTP status, `alert` whether staff are flagged."""

    def __init__(self, message, status=403, alert=None):
        super().__init__(message)
        self.status, self.alert = status, alert


# ------------------------------------------------------------------------------------------------ helpers
def _hash(value):
    return hashlib.sha256(str(value).encode()).hexdigest()


def norm_mac(mac):
    m = re.sub(r"[^0-9A-Fa-f]", "", str(mac or "")).upper()
    return ":".join(m[i:i + 2] for i in range(0, 12, 2)) if len(m) == 12 else ""


def clean_serial(serial):
    return re.sub(r"[^A-Za-z0-9_-]", "", str(serial or ""))[:60]


def _q(value):
    """Quote a value for a RouterOS script."""
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$") + '"'


def _setup_password(key_hash):
    return hmac.new(settings.SECRET_KEY.encode(), f"np-setup:{key_hash}".encode(), hashlib.sha256).hexdigest()[:20]


def _setup_username(router):
    return f"np-setup-{router.serial_number.lower()}"[:60]


def _alert(code, title, detail, target=""):
    from apps.core.operations import _alert as raise_alert

    raise_alert(code, "critical", title, detail, target=target)


def _base_url():
    return settings.PUBLIC_SITE_URL.rstrip("/")


def plan_paid(sub):
    """The plan behind this router is paid for (running, or paid and waiting for installation)."""
    if sub is None:
        return False
    if sub.status in ("active", "grace"):
        return True
    return sub.status in ("pending", "pending_installation") and sub.payments.filter(status="completed").exists()


def switched_off(subscription):
    """An admin switched off a router of this plan: its internet login must stay blocked."""
    return CustomerRouter.objects.filter(subscription=subscription, admin_enabled=False).exclude(state="retired").exists()


def _internet_plan(customer):
    return (customer.subscriptions.filter(package__category="internet")
            .exclude(status__in=("cancelled", "expired")).order_by("-created_at").first())


# ------------------------------------------------------------------------------------------------ store: register + key
def register(serial, mac="", model="", label="", by=None):
    serial = clean_serial(serial)
    if len(serial) < 4:
        raise ValueError("Enter the router's serial number (on the label under the router).")
    if mac and not norm_mac(mac):
        raise ValueError("That MAC address doesn't look right (e.g. 48:8F:5A:12:34:56).")
    if CustomerRouter.objects.filter(serial_number__iexact=serial).exists():
        raise ValueError("A router with this serial number is already registered.")
    r = CustomerRouter.objects.create(serial_number=serial, mac_address=norm_mac(mac), model=model[:60], label=label[:100])
    audit("cpe.registered", category="network", target=r, metadata={"serial": serial}, actor=by)
    return r


def issue_setup_key(router, by=None):
    """A new one-time setup key and the bootstrap script that holds it. Shown once; only the hash is kept.

    Issuing a key for a router that was already set up (e.g. after a factory reset) revokes its device token, so the
    old setup — or a copy of it — stops working."""
    if router.state == "retired":
        raise ValueError("This router is retired.")
    key = secrets.token_urlsafe(18).replace("-", "x").replace("_", "y")
    router.setup_key_hash = _hash(key)
    router.setup_key_issued_at = timezone.now()
    router.device_token_hash = ""
    router.setup_completed_at = None
    if router.state == "active":
        router.state = "assigned"
    router.save()
    if router.state == "assigned":
        ensure_setup_login(router)
    audit("cpe.setup_key_issued", category="network", target=router, actor=by)
    return key, bootstrap_script(router, key)


def bootstrap_script(router, key):
    pw = _setup_password(_hash(key))
    url = f"{_base_url()}/api/v1/network/cpe/setup/"
    data = f"serial={router.serial_number}&key={key}&mac="
    return "\n".join([
        f"# NetPilot zero-touch setup for router {router.serial_number}. Paste ONCE into this router's terminal (Winbox",
        "# → New Terminal) in the store. At the customer's home, plug ether1 into the NetPilot network: the router",
        "# then sets itself up. It only works for the customer it's assigned to, after they've paid. Keep it private.",
        "/interface pppoe-client remove [find name=np-wan]",
        f"/interface pppoe-client add name=np-wan interface=ether1 user={_q(_setup_username(router))} password={_q(pw)} "
        "add-default-route=yes use-peer-dns=yes disabled=no comment=\"NetPilot\"",
        "/system script remove [find name=np-setup]",
        "/system script add name=np-setup policy=read,write,test,policy,reboot source={",
        "  :local mac [/interface ethernet get [find default-name=ether1] mac-address]",
        f"  :do {{ /tool fetch url={_q(url)} http-method=post http-data=({_q(data)} . $mac) "
        "dst-path=\"np-setup.rsc\" check-certificate=yes } on-error={ :log warning \"NetPilot: setup not ready yet\"; :error \"wait\" }",
        "  :delay 2s",
        "  /import file-name=np-setup.rsc",
        "  /file remove [find name=\"np-setup.rsc\"]",
        "}",
        "/system scheduler remove [find name=np-setup]",
        "/system scheduler add name=np-setup interval=2m start-time=startup on-event=\"/system script run np-setup\"",
        "",
    ])


# ------------------------------------------------------------------------------------------------ assign
def can_assign(user, customer):
    """Network managers may assign any router; a technician only to a customer on their own open job."""
    from apps.support.models import WorkOrder

    if user.has_code("network.manage"):
        return True, None
    wo = (WorkOrder.objects.filter(technician=user, customer=customer,
                                   work_type__in=("installation", "equipment_replacement", "repair", "relocation"))
          .exclude(status__in=("completed", "cancelled")).order_by("-created_at").first())
    return wo is not None, wo


def assign(router, customer, by, work_order=None):
    if router.state == "retired":
        raise ValueError("This router is retired.")
    if router.customer_id and router.customer_id != customer.pk and router.state == "active":
        raise ValueError("This router is working at another customer's home. Retire or re-issue it first.")
    sub = _internet_plan(customer)
    if sub is None:
        raise ValueError("This customer has no home internet plan to connect.")
    router.customer, router.subscription, router.work_order = customer, sub, work_order
    router.assigned_by, router.assigned_at = by, timezone.now()
    if router.state != "active":
        router.state = "assigned"
    router.save()
    from apps.customers.models import CustomerEquipment

    CustomerEquipment.objects.update_or_create(
        serial_number=router.serial_number, customer=customer,
        defaults={"equipment_type": "router", "model": router.model, "mac_address": router.mac_address,
                  "installed_at": timezone.localdate(), "location": sub.location})
    audit("cpe.assigned", category="network", target=router,
          metadata={"customer": customer.account_number, "work_order": getattr(work_order, "number", "")}, actor=by)
    ensure_setup_login(router)
    return router


# ------------------------------------------------------------------------------------------------ setup login (walled garden)
def _site_router(router):
    from .provisioning import _pick_router

    return _pick_router(router.subscription) if router.subscription_id else None


def ensure_setup_login(router):
    """Create the temporary setup login — only for an assigned router with a paid plan and an unused setup key."""
    from . import mikrotik, radius

    if (router.state != "assigned" or not router.setup_key_hash or not router.admin_enabled
            or not plan_paid(router.subscription)):
        return False
    if router.setup_key_issued_at and timezone.now() - router.setup_key_issued_at > timedelta(days=30):
        return False  # a key lying around for a month is stale: issue a new one
    name, pw = _setup_username(router), _setup_password(router.setup_key_hash)
    until = timezone.now() + timedelta(hours=SETUP_LOGIN_HOURS)
    site = _site_router(router)
    try:
        if site is None or site.provisioning_method == "radius":
            if integration_mode("freeradius") in ("live", "sandbox"):
                radius._write_sql(name, pw, SETUP_PROFILE,
                                  {"Mikrotik-Group": SETUP_PROFILE, "Mikrotik-Rate-Limit": "2M/2M", "Session-Timeout": 3600},
                                  True, [("Simultaneous-Use", ":=", 1), ("Expiration", ":=", int(until.timestamp()))])
            radius.RadiusAccount.objects.update_or_create(
                username=name, defaults={"group": SETUP_PROFILE, "is_enabled": True, "service": "pppoe",
                                         "attributes": {"check:Expiration": int(until.timestamp())},
                                         "sync_status": "synced" if integration_mode("freeradius") in ("live", "sandbox") else "demo",
                                         "last_synced_at": timezone.now()})
        else:
            mikrotik.call(site, "upsert_ppp_secret", name, pw, SETUP_PROFILE, None, False, f"NetPilot setup {router.serial_number}")
    except Exception as exc:  # noqa: BLE001 — retried by the 2-minute check
        logger.warning("setup login for %s not created yet: %s", router.serial_number, exc)
        return False
    if router.setup_login != name:
        router.setup_login = name
        router.save(update_fields=["setup_login", "updated_at"])
    return True


def remove_setup_login(router):
    from . import mikrotik, radius

    if not router.setup_login:
        return
    site = _site_router(router)
    try:
        if site is None or site.provisioning_method == "radius":
            radius.delete_user(router.setup_login)
        else:
            mikrotik.call(site, "remove_ppp_secret", router.setup_login)
    except Exception as exc:  # noqa: BLE001 — the paid-access guard blocks it anyway (not a customer login)
        logger.warning("setup login %s not removed yet: %s", router.setup_login, exc)
        return
    router.setup_login = ""
    router.save(update_fields=["setup_login", "updated_at"])


# ------------------------------------------------------------------------------------------------ the router asks for settings
def setup(serial, mac, key, ip=None):
    """Checks everything and returns (router, RouterOS script with its settings). Raises Refused."""
    from .provisioning import _ensure_account, _pick_router

    serial = clean_serial(serial)
    router = CustomerRouter.objects.filter(serial_number__iexact=serial).select_related("subscription__package", "customer").first()
    if router is None:
        raise Refused("This router isn't registered with NetPilot.", alert=(
            "cpe.unknown_router", "Unknown router asked for settings",
            f"A router with serial '{serial}' (from {ip}) asked for internet settings but isn't registered. It got nothing."))
    if router.state == "retired":
        raise Refused("This router is retired.")
    if not router.setup_key_hash or not key or not hmac.compare_digest(router.setup_key_hash, _hash(key)):
        raise Refused("Setup key not valid (already used, replaced, or wrong).", alert=(
            "cpe.bad_setup_key", "Router used an invalid or already-used setup key",
            f"Router {router.serial_number} (from {ip}) tried to set up with a key that isn't valid. A copied or reused "
            "setup can look like this. If you factory-reset it, issue a new setup key."))
    got = norm_mac(mac)
    if router.mac_address and got and got != router.mac_address:
        raise Refused("This router's MAC address doesn't match its registration.", alert=(
            "cpe.mac_mismatch", "Router MAC address doesn't match",
            f"Setup for {router.serial_number} came from MAC {got}, but it's registered as {router.mac_address}. "
            "Another device may be pretending to be it. Nothing was handed out."))
    if not router.subscription_id:
        raise Refused("This router isn't assigned to a customer yet.", status=409)
    if not router.admin_enabled:
        raise Refused("This router has been switched off by NetPilot.")
    if router.work_order_id and router.work_order.status == "cancelled":
        raise Refused("The installation job for this router was cancelled.", status=409)
    sub = router.subscription
    if not plan_paid(sub):
        raise Refused("Waiting for the customer's payment.", status=402)

    token = secrets.token_urlsafe(24).replace("-", "x").replace("_", "y")
    with transaction.atomic():
        locked = CustomerRouter.objects.select_for_update().get(pk=router.pk)
        if locked.setup_key_hash != router.setup_key_hash:  # two requests racing with the same key
            raise Refused("Setup key already used.")
        acct = _ensure_account(sub, _pick_router(sub))
        locked.setup_key_hash = ""
        locked.device_token_hash = _hash(token)
        locked.setup_completed_at = timezone.now()
        locked.state = "active"
        if not locked.mac_address and got:
            locked.mac_address = got
        locked.last_ip = ip
        locked.save()
    router.refresh_from_db()
    remove_setup_login(router)
    audit("cpe.setup_completed", category="network", target=router,
          metadata={"customer": router.customer.account_number if router.customer_id else "", "ip": ip})
    return router, settings_script(router, acct.username, acct.password, token)


def settings_script(router, login, password, token):
    acct = router.customer.account_number if router.customer_id else router.serial_number
    return "\n".join([
        f"# NetPilot settings for {acct}",
        f"/interface pppoe-client set [find name=np-wan] user={_q(login)} password={_q(password)} disabled=no",
        f"/system identity set name={_q('NP-' + acct)}",
        "/system script remove [find name=np-checkin]",
        f"/system script add name=np-checkin policy=read,write,test,policy,reboot source={{{checkin_source(router, token)}}}",
        "/system scheduler remove [find name=np-checkin]",
        "/system scheduler add name=np-checkin interval=1m start-time=startup on-event=\"/system script run np-checkin\"",
        "/system scheduler remove [find name=np-setup]",
        "/system script remove [find name=np-setup]",
        ":log info \"NetPilot: set up\"",
        "",
    ])


def checkin_source(router, token):
    url = f"{_base_url()}/api/v1/network/cpe/checkin/"
    return "\n".join([
        "",
        "  :local r [/system resource get]",
        "  :local up ($r->\"uptime\"); :local cpu ($r->\"cpu-load\"); :local mem ($r->\"free-memory\")",
        "  :local ver ($r->\"version\"); :local board ($r->\"board-name\")",
        "  :local wan \"no\"; :do { :if ([/interface pppoe-client get [find name=np-wan] running]) do={ :set wan \"yes\" } } on-error={}",
        "  :local login \"\"; :do { :set login [/interface pppoe-client get [find name=np-wan] user] } on-error={}",
        "  :local clients 0",
        "  :do { :set clients ($clients + [:len [/interface wifi registration-table find]]) } on-error={}",
        "  :do { :set clients ($clients + [:len [/interface wireless registration-table find]]) } on-error={}",
        f"  :local d (\"serial={router.serial_number}&uptime=\" . $up . \"&cpu=\" . $cpu . \"&mem=\" . $mem . \"&ver=\" . $ver . "
        "\"&board=\" . $board . \"&wan=\" . $wan . \"&clients=\" . $clients . \"&login=\" . $login)",
        f"  :do {{ /tool fetch url={_q(url)} http-method=post http-header-field={_q('X-NetPilot-Device: ' + token)} "
        "http-data=$d dst-path=\"np-cmd.rsc\" check-certificate=yes } on-error={ :error \"offline\" }",
        "  :delay 1s",
        "  /import file-name=np-cmd.rsc",
        "  /file remove [find name=\"np-cmd.rsc\"]",
        "",
    ])


# ------------------------------------------------------------------------------------------------ check-ins
_UPTIME = re.compile(r"(?:(\d+)w)?(?:(\d+)d)?(?:(\d+):(\d+):(\d+))?")


def parse_uptime(text):
    m = _UPTIME.fullmatch(str(text or "").strip())
    if not m or not any(m.groups()):
        return None
    w, d, h, mi, s = (int(x or 0) for x in m.groups())
    return (((w * 7 + d) * 24 + h) * 60 + mi) * 60 + s


def _num(v, cast=float):
    try:
        return cast(v)
    except (TypeError, ValueError):
        return None


def checkin(token, data, ip=None):
    """A set-up router reports in. Returns the RouterOS commands it should run now (restart, Wi-Fi on/off)."""
    serial = clean_serial(data.get("serial"))
    router = CustomerRouter.objects.filter(serial_number__iexact=serial).select_related("subscription__pppoe").first()
    if router is None or not token or not router.device_token_hash or not hmac.compare_digest(router.device_token_hash, _hash(token)):
        if router is not None and token:
            _alert(f"cpe.bad_token.{router.pk}", "Router checked in with the wrong device key",
                   f"Something reported as router {router.serial_number} from {ip} with a key that isn't its own. "
                   "If it was re-set up, this is the old copy; otherwise it may be an impostor.", target=router)
        raise Refused("Not a NetPilot router.")
    now = timezone.now()
    router.last_seen_at, router.last_ip, router.offline_alerted_at = now, ip, None
    router.uptime_seconds = parse_uptime(data.get("uptime"))
    router.cpu_load = _num(data.get("cpu"))
    mem = _num(data.get("mem"))
    router.free_memory_mb = round(mem / 1048576, 1) if mem else None
    router.firmware = str(data.get("ver", ""))[:40]
    router.board = str(data.get("board", ""))[:60]
    router.internet_up = str(data.get("wan", "")).lower() == "yes"
    router.wifi_clients = _num(data.get("clients"), int)
    router.reported_login = str(data.get("login", ""))[:64]
    restart = router.pending_restart
    router.pending_restart = False
    router.save()
    expected = getattr(getattr(router.subscription, "pppoe", None), "username", "")
    if router.reported_login and expected and router.reported_login != expected:
        _alert(f"cpe.login_mismatch.{router.pk}", "Router is using another customer's login",
               f"Router {router.serial_number} (assigned to {router.customer}) is signing in as "
               f"'{router.reported_login}', not its own login '{expected}'. It may have been moved or tampered with.",
               target=router)
    lines = []
    wifi = "disabled=no" if router.admin_enabled else "disabled=yes"
    lines += [f":do {{ /interface wifi set [find] {wifi} }} on-error={{}}",
              f":do {{ /interface wireless set [find] {wifi} }} on-error={{}}"]
    if restart:
        lines += [":log warning \"NetPilot: restart requested\"", ":delay 2s", "/system reboot"]
    return router, "\n".join(lines) + "\n"


# ------------------------------------------------------------------------------------------------ admin controls
def switch(router, on, by, reason=""):
    """Admin on/off. Off blocks this customer's internet login at once (and keeps it blocked through renewals);
    on lets it back in if the plan is paid. The router's Wi-Fi follows at its next check-in."""
    from apps.subscriptions.services import _network

    if not on and not (reason or "").strip():
        raise ValueError("Say why you're switching this router off (it's recorded).")
    router.admin_enabled = bool(on)
    router.switched_by, router.switched_at, router.switch_reason = by, timezone.now(), (reason or "")[:200]
    router.save()
    audit("cpe.switched_on" if on else "cpe.switched_off", category="network", target=router,
          metadata={"reason": reason}, actor=by)
    sub = router.subscription
    if sub is not None and getattr(sub, "pppoe", None) is not None:
        if not on:
            _network(sub, "suspend")
        elif sub.status in ("active", "grace") and not switched_off(sub):
            _network(sub, "restore")
    if not on:
        remove_setup_login(router)
    return router


def request_restart(router, by):
    router.pending_restart = True
    router.save(update_fields=["pending_restart", "updated_at"])
    audit("cpe.restart_requested", category="network", target=router, actor=by)
    return router


def retire(router, by):
    remove_setup_login(router)
    router.state, router.setup_key_hash, router.device_token_hash = "retired", "", ""
    router.save()
    audit("cpe.retired", category="network", target=router, actor=by)
    return router


# ------------------------------------------------------------------------------------------------ every 2 minutes
def watch():
    """Create setup logins once plans are paid, drop expired ones, and flag paying customers' routers that went quiet."""
    out = {"setup_logins": 0, "removed": 0, "offline_flagged": 0}
    for r in CustomerRouter.objects.filter(state="assigned", setup_login="").exclude(setup_key_hash="").select_related("subscription"):
        out["setup_logins"] += int(ensure_setup_login(r))
    stale = timezone.now() - timedelta(hours=SETUP_LOGIN_HOURS)
    for r in CustomerRouter.objects.exclude(setup_login="").filter(state__in=("active", "retired")) | \
            CustomerRouter.objects.exclude(setup_login="").filter(setup_key_issued_at__lt=stale):
        remove_setup_login(r)
        out["removed"] += 1
    quiet = (CustomerRouter.objects.filter(state="active", admin_enabled=True, offline_alerted_at__isnull=True,
                                           last_seen_at__lt=timezone.now() - OFFLINE_ALERT_AFTER,
                                           subscription__status__in=("active", "grace"))
             .select_related("customer"))
    names = []
    for r in quiet[:200]:
        r.offline_alerted_at = timezone.now()
        r.save(update_fields=["offline_alerted_at", "updated_at"])
        names.append(f"{r.customer} ({r.serial_number})")
    still_down = (CustomerRouter.objects.filter(state="active", admin_enabled=True, offline_alerted_at__isnull=False,
                                                subscription__status__in=("active", "grace"))
                  .filter(last_seen_at__lt=timezone.now() - timedelta(seconds=CustomerRouter.ONLINE_WITHIN)).exists())
    if not names and not still_down:
        # All of them are back: close the alert so open alerts always mean "still wrong".
        from apps.core.models import SecurityAlert

        SecurityAlert.objects.filter(code="ops.customer_routers_offline", acknowledged_at__isnull=True).update(
            acknowledged_at=timezone.now())
    if names:
        out["offline_flagged"] = len(names)
        from apps.core.operations import _alert as raise_alert

        raise_alert("ops.customer_routers_offline", "warning", f"{len(names)} paying customer router(s) went offline",
                    "No check-in for 10+ minutes: " + "; ".join(names[:20]) + (" …" if len(names) > 20 else "")
                    + ". Restart them from Network → Customer routers or send a technician.")
    return out
