"""Automatic watch over the running business: finds problems, fixes what it safely can, and tells the owner.

- audit_router_sessions: compares who is actually online on each router with who has paid. Anyone online without a
  running paid plan or a valid Wi-Fi code is signed out (and an unknown router login switched off), and the owner is
  alerted. This catches logins added directly on a router, stale sessions and anything the other checks missed.
- watch: every 5 minutes, raises grouped alerts for things that need a person (payments not confirmed, payments held
  for review, activations that keep failing, routers offline, customers whose cut-off or reconnection is stuck,
  anything still simulated on a live system).
- daily_report: once a day, the owner gets yesterday's money, customers, network and accountability figures.
"""
import logging
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.utils import timezone

from . import security_alerts
from .audit import audit
from .models import SystemSetting

logger = logging.getLogger("netpilot.operations")


def heartbeat():
    SystemSetting.objects.update_or_create(key="scheduler.heartbeat", defaults={"value": timezone.now().isoformat(),
                                                                               "category": "general"})


def _alert(code, severity, title, detail, target=""):
    return security_alerts.record(code=code, severity=severity, kind="operations", title=title, detail=detail,
                                  actor_label="NetPilot automatic check", target_repr=str(target)[:255])


# ------------------------------------------------------------------------------------------------ router audit
def audit_router_sessions():
    """Sign out anyone online on a router without paying. Returns counts."""
    from apps.hotspot.models import Voucher
    from apps.network import mikrotik
    from apps.network.models import PPPoEAccount, Router

    from apps.ops.renewals import mark_presence_checked, record_presence

    now = timezone.now()
    kicked = unknown = 0
    audited = set(Router.objects.filter(is_managed=True).filter(Q(management="agent") | ~Q(provisioning_method="radius"))
                  .values_list("pk", flat=True))
    for router in Router.objects.filter(is_managed=True):
        try:
            ppp = mikrotik.call(router, "active_ppp")
        except Exception as exc:  # noqa: BLE001 — offline routers are reported by watch()
            logger.info("session audit skipped for %s: %s", router, exc)
            continue
        names = [r.get("name") for r in ppp if r.get("name")]
        try:
            record_presence(router, names)  # "Online" / "Offline since" in the customer list
        except Exception:  # noqa: BLE001
            logger.exception("presence update failed for %s", router)
        try:
            from apps.network.care import record_sessions

            record_sessions(router, ppp)  # reconnects, for Network → PPP → Reconnecting customers
        except Exception:  # noqa: BLE001
            logger.exception("reconnect tracking failed for %s", router)
        if router.pk not in audited:
            continue  # RADIUS-run routers enforce payment themselves: only who's online is noted
        accts = {a.username: a for a in PPPoEAccount.objects.filter(username__in=names).select_related("subscription")}
        for name in names:
            acct = accts.get(name)
            if acct and acct.subscription.status in ("active", "grace"):
                continue
            try:
                mikrotik.call(router, "kick_active_session", name)
                if acct is None:
                    # A login NetPilot never created (e.g. typed in on the router): switch it off.
                    mikrotik.call(router, "set_ppp_secret_disabled", name, True)
                    unknown += 1
                kicked += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("couldn't sign out %s on %s: %s", name, router, exc)
                continue
            if acct is None:
                _alert("ops.unknown_router_login", "critical", "Unknown login used internet on a router",
                       f"Login '{name}' on router {router.name} isn't a NetPilot customer. It was signed out and switched "
                       "off. If it's legitimate, create the customer in NetPilot instead.", target=router)
            else:
                audit("network.unpaid_session_kicked", category="network", target=acct.subscription,
                      metadata={"router": router.pk, "status": acct.subscription.status})
                _alert("ops.unpaid_session", "warning", "Customer online without a running plan",
                       f"{acct.subscription.customer} was online on {router.name} with a {acct.subscription.status} plan. "
                       "They were signed out and their login blocked again.", target=acct.subscription)
                acct.is_enabled = True  # make enforce_cutoffs re-apply the block
                acct.save(update_fields=["is_enabled"])
    mark_presence_checked()
    wifi = audit_hotspot_routers()
    try:
        audit_hotspot_setup()
    except Exception:  # noqa: BLE001 — never let this stop the session audit
        logger.exception("hotspot setup check failed")
    kicked += wifi["kicked"]
    unknown += wifi["unknown"]
    return {"kicked": kicked, "unknown": unknown, "at": now.isoformat()}


def _macs(text):
    import re

    return {m.upper().replace("-", ":") for m in re.findall(r"[0-9A-Fa-f]{2}(?:[:-][0-9A-Fa-f]{2}){5}", text or "")}


def audit_hotspot_routers():
    """Every venue router (router API or RADIUS): no Wi-Fi without a NetPilot code.

    - devices signed in with a login that isn't a NetPilot code are signed out and the login removed;
    - logins made on the router by hand (not by NetPilot) are removed even before anyone uses them;
    - devices set to "bypassed" (free internet without signing in) are flagged unless the owner listed them as the
      venue's own equipment. They aren't removed automatically: an access point or till may need it."""
    from apps.hotspot.models import HotspotLocation, Voucher
    from apps.network import mikrotik
    from apps.network.models import Router

    kicked = unknown = 0
    flagged = []
    for router in Router.objects.filter(is_managed=True, hotspotlocation__isnull=False).distinct():
        locs = list(HotspotLocation.objects.filter(router=router))
        allowed = set().union(*(_macs(l.allowed_free_devices) for l in locs)) if locs else set()
        from apps.ops.services import allowed_binding_macs

        allowed |= allowed_binding_macs(router)  # paid TV / device passes
        try:
            hs = mikrotik.call(router, "active_hotspot")
        except Exception:  # noqa: BLE001 — router offline / no API: RADIUS still refuses unknown logins
            hs = None
        if hs is not None:
            users = {r.get("user") for r in hs if r.get("user")}
            known = set(Voucher.objects.filter(code__in=users).values_list("code", flat=True))
            for r in hs:
                u, mac = r.get("user"), str(r.get("mac") or "").upper()
                if not u or u in known or not mac or mac in allowed:
                    continue
                try:
                    mikrotik.call(router, "kick_hotspot_device", mac)
                    mikrotik.call(router, "remove_hotspot_user", u)
                    kicked += 1
                    unknown += 1
                    _alert("ops.unknown_wifi_login", "critical", "Unknown Wi-Fi login used on a venue router",
                           f"Wi-Fi login '{u}' on {router.name} isn't a NetPilot code. The device was signed out and the "
                           "login removed.", target=router)
                except Exception:  # noqa: BLE001
                    pass
        try:
            free = mikrotik.call(router, "hotspot_free_access") or {}
        except Exception:  # noqa: BLE001
            continue
        for name in free.get("local_users") or []:
            if Voucher.objects.filter(code=name).exists():
                continue
            try:
                mikrotik.call(router, "remove_hotspot_user", name)
                unknown += 1
                _alert("ops.unknown_wifi_login", "critical", "Wi-Fi login made by hand on a venue router",
                       f"Login '{name}' was created directly on {router.name}, not by NetPilot. It was removed. Sell "
                       "Wi-Fi through NetPilot codes so every shilling is recorded.", target=router)
            except Exception:  # noqa: BLE001
                pass
        for b in free.get("bypassed") or []:
            if b.get("mac") and b["mac"] in allowed:
                continue
            if b.get("mac") and str(b.get("comment") or "").startswith("NetPilot device pass"):
                # NetPilot made this pass itself and it is no longer paid for: take it off at once.
                try:
                    mikrotik.call(router, "remove_ip_binding", b["mac"])
                    kicked += 1
                    continue
                except Exception:  # noqa: BLE001 — flagged below, retried next run
                    pass
            flagged.append(f"{router.name}: {b.get('mac') or b.get('address') or '?'}"
                           + (f" ({b['comment']})" if b.get("comment") else ""))
    from .models import SecurityAlert

    if flagged:
        _alert("ops.wifi_bypassed", "critical", f"{len(flagged)} device(s) get free Wi-Fi on venue routers",
               "Set to 'bypassed' on the router, so they use the internet without paying: " + "; ".join(flagged[:20])
               + (" …" if len(flagged) > 20 else "") + ". If one is the venue's own till, camera or access point, add its "
               "MAC under Hotspot → Locations → Free devices allowed; otherwise remove it on the router (IP → Hotspot → "
               "IP Bindings).")
    else:
        SecurityAlert.objects.filter(code="ops.wifi_bypassed", acknowledged_at__isnull=True).update(acknowledged_at=timezone.now())
    return {"kicked": kicked, "unknown": unknown, "bypassed": len(flagged)}


# ------------------------------------------------------------------------------------------------ hotspot setup guard
def _lines(text):
    return {ln.strip().lower() for ln in str(text or "").replace(",", "\n").splitlines() if ln.strip()}


def audit_hotspot_setup():
    """Every 5 minutes, on every venue router: no free-internet holes in the hotspot setup itself.

    1. Free websites: anything on the router's "reachable before paying" list (walled garden) other than NetPilot,
       M-Pesa and the sites the owner listed is removed, and reported.
    2. Sign-in page switched off: switched back on (unless the owner paused it in NetPilot), and reported.
    3. Side door: an address (DHCP) server handing out addresses outside the hotspot — devices there get internet
       without paying. Reported only (never switched off by NetPilot: it may be a link to another router); ports
       the owner lists under "Trusted links" are never reported.
    4. Reset: the hotspot setup is gone (or the router's name is back to "MikroTik"). Reported.
    """
    from apps.hotspot.admin_api import SAFARICOM_HOSTS, _hosts
    from apps.hotspot.models import HotspotLocation
    from apps.network import mikrotik
    from apps.network.models import Router
    from apps.ops.models import HotspotPause

    site, api = _hosts()
    report = {"free_sites_removed": 0, "switched_on": 0, "side_doors": 0, "reset": 0}
    for router in Router.objects.filter(is_managed=True, hotspotlocation__isnull=False).distinct():
        locs = list(HotspotLocation.objects.filter(router=router))
        try:
            st = mikrotik.call(router, "hotspot_guard_state")
        except Exception as exc:  # noqa: BLE001 — offline routers are reported elsewhere
            logger.info("hotspot setup check skipped for %s: %s", router, exc)
            continue
        if not isinstance(st, dict) or st.get("servers") is None:
            continue  # nothing readable (old site agent, or the API user can't read the hotspot)
        servers = st["servers"]
        # 4. reset / hotspot deleted
        ident = str(st.get("identity") or "")
        if not servers or (ident == "MikroTik" and (router.identity or "MikroTik") != "MikroTik"):
            report["reset"] += 1
            _alert("ops.hotspot_reset", "critical", f"Hotspot setup missing on {router.name}",
                   f"{router.name} has {'no Wi-Fi sign-in page set up' if not servers else 'lost its name (it is called MikroTik again)'}"
                   " — it looks like it was reset or the hotspot was deleted. Guests may get free internet or no internet. "
                   "Run NetPilot's setup script again (Hotspot → Locations → Router script) before opening the Wi-Fi.",
                   target=router)
            continue
        _resolve("ops.hotspot_reset", router)
        # 2. sign-in page switched off
        paused = HotspotPause.objects.filter(router=router, until__gt=timezone.now()).exists()
        off = [s_["name"] or s_["interface"] for s_ in servers if s_.get("disabled")]
        if off and not paused:
            try:
                mikrotik.call(router, "set_hotspot_enabled", True)
                fixed = "NetPilot switched it back on."
                report["switched_on"] += 1
            except Exception as exc:  # noqa: BLE001
                fixed = f"NetPilot couldn't switch it back on ({exc}). Switch it on in the router: IP → Hotspot."
            _alert("ops.hotspot_off", "critical", f"Wi-Fi sign-in page was switched off on {router.name}",
                   f"The sign-in page ({', '.join(off)}) was switched off on the router, so guests could use the internet "
                   f"without paying. {fixed} To switch it off on purpose, use Pause in NetPilot (owner only, recorded).",
                   target=router)
            audit("network.hotspot_forced_on", category="network", target=router, metadata={"servers": off})
        # 1. free websites
        allowed = {site.lower(), api.lower(), *(h.lower() for h in SAFARICOM_HOSTS)}
        for loc in locs:
            allowed |= _lines(loc.allowed_free_sites)
        found = {w["host"] for w in (st.get("walled") or []) if not _site_allowed(str(w.get("host", "")), allowed, (site, api))}
        ips = sorted(h for h in found if _is_ip(h))  # an address could be the sign-in page's own: report, don't remove
        extra = sorted(found - set(ips))
        if ips:
            _alert("ops.hotspot_free_addresses", "warning", f"Free internet addresses listed on {router.name}",
                   f"The router lets guests reach {', '.join(ips[:15])} before paying. If these aren't NetPilot or M-Pesa, "
                   "remove them on the router (IP → Hotspot → Walled Garden → IP List).", target=router)
        else:
            _resolve("ops.hotspot_free_addresses", router)
        if extra:
            try:
                mikrotik.call(router, "remove_walled_garden", extra)
                fixed = "NetPilot removed them."
                report["free_sites_removed"] += len(extra)
            except Exception as exc:  # noqa: BLE001
                fixed = f"NetPilot couldn't remove them ({exc}). Remove them on the router: IP → Hotspot → Walled Garden."
            _alert("ops.hotspot_free_sites", "critical", f"Free websites added on {router.name}",
                   f"These were on the router's 'reachable before paying' list, so guests could use them free: "
                   f"{', '.join(extra[:15])}{' …' if len(extra) > 15 else ''}. {fixed} To allow a site on purpose, add it "
                   "under Hotspot → Locations → Extra free websites.", target=router)
            audit("network.walled_garden_cleaned", category="network", target=router, metadata={"removed": extra[:50]})
        # 3. side door
        hs_ifaces = {str(s_.get("interface") or "").lower() for s_ in servers}
        trusted = set()
        for loc in locs:
            trusted |= _lines(loc.trusted_links)
        doors = sorted({d["interface"] for d in (st.get("dhcp") or []) if not d.get("disabled") and d.get("interface")
                        and d["interface"].lower() not in hs_ifaces and d["interface"].lower() not in trusted})
        if doors:
            report["side_doors"] += len(doors)
            _alert("ops.hotspot_side_door", "warning", f"Internet outside the sign-in page on {router.name}",
                   f"{router.name} hands out addresses on {', '.join(doors)}, which doesn't go through the Wi-Fi sign-in "
                   "page. A Wi-Fi box or device plugged in there gets internet without paying. If it is a link to another of "
                   "your routers or your own staff network, add it under Hotspot → Locations → Trusted links. Otherwise "
                   "plug the access point into the hotspot ports, or switch that address server off on the router.",
                   target=router)
        else:
            _resolve("ops.hotspot_side_door", router)
    return report


def _is_ip(h):
    import ipaddress

    try:
        ipaddress.ip_network(str(h).strip(), strict=False)
        return True
    except ValueError:
        return False


def _site_allowed(host, allowed, netpilot):
    """Allowed: NetPilot's own sites (also as a wildcard such as *.onrender.com, which the sign-in page needs),
    M-Pesa, and the owner's extra free websites."""
    import fnmatch

    h = host.strip().lower()
    if not h or h in allowed:
        return True
    pattern = h if "*" in h else None
    for own in netpilot:
        own = own.lower()
        if pattern and fnmatch.fnmatch(own, pattern):
            return True
        if h.startswith(".") and own.endswith(h):
            return True
        if own.endswith("." + h):  # the parent domain of the NetPilot site
            return True
    return any(fnmatch.fnmatch(h, a) for a in allowed if "*" in a)


def _resolve(code, router):
    """The problem is gone: close its open alert so the list shows only what still needs doing."""
    from .models import SecurityAlert

    SecurityAlert.objects.filter(code=code, target_repr=str(router)[:255], acknowledged_at__isnull=True)\
        .update(acknowledged_at=timezone.now())


# ------------------------------------------------------------------------------------------------ paid-access guard
PAID_EVENTS = ("activated", "extended")
FREE_BUT_ALLOWED = ("auto_renewed_from_credit", "outage_credit")


def _paid_for(sub):
    """Is there a record of how this running plan was paid for (or who authorised it)?"""
    from apps.subscriptions.models import SubscriptionEvent

    events = SubscriptionEvent.objects.filter(subscription=sub)
    if events.filter(event__in=FREE_BUT_ALLOWED).exists():
        return True
    for e in events.filter(event__in=PAID_EVENTS).only("detail", "actor_id"):
        if e.actor_id or (e.detail or {}).get("payment"):
            return True
    return sub.payments.filter(status="completed").exists()


def audit_paid_access():
    """No internet without payment, checked from NetPilot's own records and from the RADIUS database:

    1. A running home plan with no payment, credit or authorised staff activation behind it is stopped and flagged.
    2. RADIUS logins NetPilot never created (typed in by hand) are blocked and flagged.
    3. RADIUS logins NetPilot has switched off, but which were switched back on outside NetPilot, are blocked again.
    4. Wi-Fi codes that are used up, expired or revoked but still allowed in RADIUS are blocked."""
    from django.conf import settings

    from apps.hotspot.models import Voucher
    from apps.network import radius
    from apps.network.models import PPPoEAccount
    from apps.subscriptions.models import Subscription
    from apps.subscriptions.services import suspend_subscription

    out = {"unpaid_stopped": 0, "unknown_blocked": 0, "reenabled_blocked": 0, "dead_codes_blocked": 0}
    for sub in (Subscription.objects.filter(status__in=("active", "grace"), is_demo=False, package__category="internet")
                .exclude(customer__user__is_demo=True).select_related("customer", "package")[:2000]):
        if _paid_for(sub):
            continue
        suspend_subscription(sub, reason="No payment found for this plan (stopped automatically)")
        audit("subscription.unpaid_access_stopped", category="payment", target=sub)
        _alert(f"money.unpaid_access.{sub.pk}", "critical", "Internet running without payment was stopped",
               f"{sub.customer} had a running {sub.package.name} plan with no payment, credit or authorised staff "
               "activation behind it. It was suspended. If it should run, renew it with a payment or use "
               "'Activate without payment' (needs a reason, and is recorded).", target=sub)
        out["unpaid_stopped"] += 1

    from .integrations import integration_mode

    if not settings.RADIUS.get("DATABASE_URL") or integration_mode("freeradius") not in ("live", "sandbox"):
        return out
    try:
        allowed = radius.logins()
    except Exception as exc:  # noqa: BLE001 — RADIUS down is reported by watch(); try again next run
        logger.info("paid-access RADIUS check skipped: %s", exc)
        return out
    names = list(allowed)
    accts = {a.username: a for a in PPPoEAccount.objects.filter(username__in=names).select_related("subscription")}
    codes = {v.code: v for v in Voucher.objects.filter(code__in=names).only("code", "status", "expires_at")}
    from apps.network.cpe import plan_paid
    from apps.network.models import CustomerRouter

    setup_ok = {r.setup_login for r in CustomerRouter.objects.filter(state="assigned", admin_enabled=True,
                                                                       setup_login__in=names).select_related("subscription")
                if plan_paid(r.subscription)}
    for name, on in allowed.items():
        if not on:
            continue
        acct, code = accts.get(name), codes.get(name)
        if acct is None and code is None and name in setup_ok:
            continue  # a customer router's temporary setup login (reaches only NetPilot, paid plan, 24 h)
        if acct is None and code is None:
            radius.set_enabled(name, False)
            out["unknown_blocked"] += 1
            _alert("ops.unknown_radius_login", "critical", "Unknown login found in RADIUS",
                   f"Login '{name}' was in the RADIUS database but NetPilot never created it. It was blocked. "
                   "If it's legitimate, create the customer in NetPilot instead.", target=name)
        elif acct is not None and acct.subscription.status not in ("active", "grace"):
            radius.set_enabled(name, False)
            out["reenabled_blocked"] += 1
            _alert("ops.radius_reenabled", "critical", "A blocked login was switched back on outside NetPilot",
                   f"{acct.subscription.customer}'s login '{name}' was allowed in RADIUS although the plan is "
                   f"{acct.subscription.status}. It was blocked again.", target=acct.subscription)
        elif code is not None and (code.status in ("expired", "revoked")
                                   or (code.expires_at and code.expires_at <= timezone.now())):
            radius.set_enabled(name, False)
            out["dead_codes_blocked"] += 1
    return out


# ------------------------------------------------------------------------------------------------ watch
def watch():
    """Raise alerts for anything stuck. Each problem is one grouped alert, not a flood."""
    from apps.hotspot.models import Voucher
    from apps.network.models import PPPoEAccount, Router
    from apps.payments.models import Payment
    from apps.subscriptions.models import Subscription

    from .live import live_mode, readiness

    now = timezone.now()
    found = []

    stuck = Payment.objects.filter(status="processing", created_at__lt=now - timedelta(minutes=20),
                                   created_at__gte=now - timedelta(days=2)).count()
    if stuck:
        found.append(("ops.payments_unconfirmed", "warning", f"{stuck} M-Pesa payment(s) not confirmed after 20 minutes",
                      "Safaricom hasn't confirmed them and the automatic status check couldn't either. Check them in "
                      "Admin → Payments; customers may have paid without receiving service."))
    # Safaricom's own "payment received" messages: if prompts went out but none came back, say so (payments still
    # complete because NetPilot asks Safaricom directly, but the confirmation address needs checking).
    from apps.payments.models import PaymentCallback

    sent = Payment.objects.filter(method="mpesa_stk", checkout_request_id__isnull=False, environment__in=("sandbox", "live"),
                                  created_at__gte=now - timedelta(hours=24), created_at__lt=now - timedelta(minutes=10)).count()
    heard = PaymentCallback.objects.filter(kind="stk", token_valid=True, received_at__gte=now - timedelta(hours=24)).count()
    if sent >= 2 and heard == 0:
        found.append(("ops.mpesa_confirmations_missing", "warning",
                      f"Safaricom's confirmations aren't arriving ({sent} prompt(s), 0 confirmations in 24 h)",
                      "Payments still complete because NetPilot asks Safaricom directly while the customer waits, but "
                      "Safaricom's messages aren't reaching the confirmation address. Check M-Pesa settings → "
                      "Where Safaricom sends confirmations."))
    review = Payment.objects.filter(status="review").count()
    if review:
        found.append(("ops.payments_review", "warning", f"{review} payment(s) waiting for a person to check",
                      "Wrong amount, unknown account or not a live payment. Approve or refund them in Admin → Payments."))
    failed_act = Payment.objects.filter(status="completed", provisioning_status="failed",
                                        verified_at__gte=now - timedelta(days=7)).count()
    if failed_act:
        found.append(("ops.activation_failed", "critical", f"{failed_act} paid customer(s) not activated",
                      "Payment received but the connection couldn't be switched on after several tries. Check the "
                      "router and use Retry activation in Admin → Payments."))
    offline = Router.objects.filter(is_managed=True, status__in=("offline", "degraded")).exclude(management="agent").filter(
                                    last_seen_at__lt=now - timedelta(minutes=10))
    for r in offline[:20]:
        found.append((f"ops.router_offline.{r.pk}", "critical", f"Router {r.name} is {r.status}",
                      f"Last seen {timezone.localtime(r.last_seen_at):%d %b %H:%M}. Customers on it may be offline, and "
                      "cut-offs/activations for it are waiting." if r.last_seen_at else "Never seen online."))
    waiting = Voucher.objects.filter(status__in=("sold", "active"), provisioned=False, location__router__isnull=False,
                                     created_at__lt=now - timedelta(minutes=15), created_at__gte=now - timedelta(days=2)).count()
    if waiting:
        found.append(("ops.codes_waiting", "warning", f"{waiting} paid Wi-Fi code(s) haven't reached their router",
                      "The venue router couldn't be reached for 15+ minutes. Codes are re-sent automatically."))
    cut_stuck = PPPoEAccount.objects.filter(is_enabled=True, subscription__status__in=("expired", "suspended", "cancelled"),
                                            subscription__updated_at__lt=now - timedelta(minutes=15)).count()
    if cut_stuck:
        found.append(("ops.cutoff_stuck", "critical", f"{cut_stuck} unpaid customer(s) still able to connect",
                      "Their plan ended 15+ minutes ago but the router hasn't blocked them yet (router unreachable?). "
                      "NetPilot keeps retrying every 2 minutes."))
    reconnect_stuck = (Subscription.objects.filter(status__in=("active", "grace"), pppoe__is_enabled=False,
                                                   updated_at__lt=now - timedelta(minutes=15))
                       .exclude(customer_routers__admin_enabled=False).count())  # switched off on purpose
    if reconnect_stuck:
        found.append(("ops.reconnect_stuck", "critical", f"{reconnect_stuck} paying customer(s) still disconnected",
                      "They have a running plan but the router hasn't switched them back on. NetPilot keeps retrying."))
    from apps.support.models import InstallationRequest

    waiting_install = (InstallationRequest.objects.filter(subscription__status="pending_installation",
                                                          created_at__lt=now - timedelta(days=2))
                       .exclude(status__in=("scheduled", "in_progress", "completed", "cancelled", "not_feasible")).count())
    if waiting_install:
        found.append(("ops.installs_unscheduled", "warning", f"{waiting_install} paid installation(s) not scheduled after 2 days",
                      "These customers have paid and are waiting. Schedule a technician in Support desk → Installations."))
    from apps.notifications.models import NotificationDelivery

    undelivered = NotificationDelivery.objects.filter(status="failed", created_at__gte=now - timedelta(hours=24)).count()
    stuck_msgs = NotificationDelivery.objects.filter(status="queued", created_at__lt=now - timedelta(minutes=10)).count()
    if undelivered or stuck_msgs:
        found.append(("ops.messages_undelivered", "warning",
                      f"{undelivered + stuck_msgs} message(s) to customers or staff didn't go out",
                      f"{undelivered} failed after 3 tries in the last day, {stuck_msgs} still waiting after 10 minutes "
                      "(SMS or email provider down, wrong number or address). See Admin → Communications."))
    try:
        from . import inbox

        overdue = [i for i in inbox.collect() if i["overdue"]]
    except Exception:  # noqa: BLE001 — never stop the watch
        logger.exception("inbox check failed")
        overdue = []
    if overdue:
        worst = max(overdue, key=lambda i: i["waiting_minutes"])
        unseen = sum(i["unseen"] for i in overdue)
        found.append(("ops.unanswered", "critical" if unseen else "warning",
                      f"{len(overdue)} customer message(s) or enquiries waiting too long"
                      + (f" — {unseen} not seen by any staff member" if unseen else ""),
                      f"Longest: {worst['kind_label']} '{worst['title']}' waiting {worst['waiting_minutes']} min. "
                      "Open Admin → Communications to reply or assign it."))
    found += _silence(now)
    from .live import real_money_required, real_network

    if real_money_required() and not live_mode() and real_network():
        from apps.payments.mpesa_config import active_environment

        if active_environment() != "live":
            found.append(("ops.mpesa_not_live", "critical", "Customers can't pay: M-Pesa is still on test keys",
                          "Real routers are registered, so test (sandbox/demo) payments are switched off to make sure no "
                          "one gets internet without real money. Add the live M-Pesa keys in Admin → M-Pesa settings."))
    if live_mode():
        for item in readiness()["items"]:
            if item["blocking"]:
                found.append((f"ops.not_live.{item['key']}", "critical", f"Live system problem: {item['label']} — no",
                              item["detail"]))
    for code, sev, title, detail in found:
        _alert(code, sev, title, detail)
    # Problems that cleared up on their own are closed automatically, so open alerts always mean "still wrong".
    from .models import SecurityAlert

    still = {f[0] for f in found}
    newest = {}
    for a in SecurityAlert.objects.filter(kind="operations", acknowledged_at__isnull=True,
                                          actor_label="NetPilot automatic check").order_by("-last_seen_at", "-id"):
        if a.code in still and a.code not in newest:
            newest[a.code] = a.pk
            continue
        if a.code in still:  # an older copy of a problem that's already on the list once
            a.acknowledged_at = now
            a.detail = (a.detail + " — Merged into the newer alert.")[:2000]
            a.save(update_fields=["acknowledged_at", "detail"])
        elif a.code.startswith(WATCH_PREFIXES):
            a.acknowledged_at = now
            a.detail = (a.detail + " — Resolved automatically.")[:2000]
            a.save(update_fields=["acknowledged_at", "detail"])
    return len(found)


WATCH_PREFIXES = ("ops.payments_", "ops.mpesa_", "ops.activation_failed", "ops.router_offline", "ops.codes_waiting", "ops.cutoff_stuck",
                  "ops.reconnect_stuck", "ops.not_live", "ops.scheduler", "ops.starlink_silent", "ops.agent_silent",
                  "ops.radius_", "ops.commands_", "ops.installs_", "ops.messages_", "ops.unanswered")


def _silence(now):
    """Sites, routers and dishes that stop reporting are problems too: a site with no power or no internet can't
    send an alarm itself, so NetPilot notices the silence."""
    from apps.core.integrations import integration_mode
    from apps.network.models import AgentToken, Router, RouterCommand, StarlinkTerminal

    found = []
    quiet = now - timedelta(minutes=5)
    for r in Router.objects.filter(management="agent", is_managed=True).filter(
            Q(agent_reported_at__lt=quiet) | Q(agent_reported_at__isnull=True)):
        if r.status != "offline":
            r.status = "offline"
            r.save(update_fields=["status"])
        seen = f"since {timezone.localtime(r.agent_reported_at):%d %b %H:%M}" if r.agent_reported_at else "— never reported"
        found.append((f"ops.router_offline.{r.pk}", "critical", f"Router {r.name} is silent {seen}",
                      "Its site agent hasn't reported it for 5+ minutes (site power, Starlink, the router or the agent "
                      "itself). Cut-offs and activations for it wait until it's back."))
    if integration_mode("starlink") != "demo":
        for t in StarlinkTerminal.objects.filter(Q(last_seen_at__lt=quiet) | Q(last_seen_at__isnull=True)):
            if t.status != "offline":
                t.status = "offline"
                t.save(update_fields=["status"])
            found.append((f"ops.starlink_silent.{t.pk}", "critical", f"Starlink {t.name} is silent",
                          f"No report from this dish since "
                          f"{timezone.localtime(t.last_seen_at):%d %b %H:%M}." if t.last_seen_at else "This dish has never reported."))
    for tok in AgentToken.objects.filter(is_active=True, last_used_at__isnull=False, last_used_at__lt=quiet):
        found.append((f"ops.agent_silent.{tok.pk}", "critical", f"Site agent '{tok.name}' is silent",
                      f"Last report {timezone.localtime(tok.last_used_at):%d %b %H:%M}. The whole site may be without power "
                      "or internet, or the agent device has stopped."))
    # The RADIUS server (e.g. the DigitalOcean droplet) reports every minute; silence means logins may be failing.
    from apps.network import radius_server

    rad = radius_server.config_row()
    cfg = (rad.config if rad else {}) or {}
    if cfg.get("public_ip"):
        hb = cfg.get("heartbeat_at")
        last = timezone.datetime.fromisoformat(hb) if hb else None
        live = integration_mode("freeradius") == "live"
        if not last or last < quiet:
            found.append(("ops.radius_silent", "critical" if live else "warning",
                          f"RADIUS server {cfg['public_ip']} is silent" + (" — customers may not be able to sign in" if live else ""),
                          (f"No report since {timezone.localtime(last):%d %b %H:%M}. " if last else "It has never reported. ")
                          + "Check the droplet in DigitalOcean (is it on?) and Devices → RADIUS server."))
        else:
            h = cfg.get("health") or {}
            down = [n for n, k in (("FreeRADIUS", "freeradius"), ("its database", "postgres"), ("the router tunnel", "wireguard"))
                    if h.get(k) is False]
            if down:
                found.append(("ops.radius_unhealthy", "critical" if live else "warning",
                              f"RADIUS server: {', '.join(down)} not running",
                              "The server is reachable but part of it has stopped. Restart the droplet from DigitalOcean, or "
                              "open its console and run: systemctl restart freeradius postgresql wg-quick@wg0"))
            if h.get("disk_free_mb") is not None and h["disk_free_mb"] < 2048:
                found.append(("ops.radius_disk", "warning", "RADIUS server is running out of disk space",
                              f"{h['disk_free_mb']} MB free. Resize the droplet in DigitalOcean (Droplet → Resize)."))
    stuck = RouterCommand.objects.filter(status__in=("queued", "sent"), created_at__lt=now - timedelta(minutes=10)).count()
    if stuck:
        found.append(("ops.commands_waiting", "warning", f"{stuck} router instruction(s) waiting 10+ minutes",
                      "Blocks, reconnections or speed changes haven't reached a router behind Starlink yet."))
    failed = RouterCommand.objects.filter(status="failed", updated_at__gte=now - timedelta(days=1)).count()
    if failed:
        found.append(("ops.commands_failed", "critical", f"{failed} router instruction(s) failed",
                      "A site agent couldn't apply them to the router. See NOC → Network health for details."))
    return found


# ------------------------------------------------------------------------------------------------ daily report
def daily_report(force=False):
    """Once a day (after 7 a.m. Nairobi): yesterday's figures to everyone who manages permissions (the owner).
    Sample customers, sample routers and test payments are left out once only real money counts."""
    from apps.accounts.models import User
    from apps.customers.models import Customer
    from apps.network.models import Router
    from apps.notifications.services import notify_staff
    from apps.payments.income import PAID, TEST_MONEY, TEST_REFUND, show_samples
    from apps.payments.models import Payment, Refund
    from apps.subscriptions.models import Subscription, SubscriptionEvent

    from .models import AuditLog, SecurityAlert

    keep = show_samples()

    def real(qs, sample):
        return qs if keep else qs.exclude(sample)

    local = timezone.localtime()
    day = (local - timedelta(days=1)).date()
    if not force and (local.hour < 7 or SystemSetting.get("operations.daily_report_for") == day.isoformat()):
        return None
    start = timezone.make_aware(timezone.datetime.combine(day, timezone.datetime.min.time()))
    end = start + timedelta(days=1)
    pays = real(Payment.objects.all(), TEST_MONEY)
    # Refunded payments stay in "money in": the refund has its own line below.
    paid = pays.filter(status__in=PAID, verified_at__gte=start, verified_at__lt=end).exclude(method="wallet")
    refunds = real(Refund.objects.all(), TEST_REFUND)
    people = real(Customer.objects.all(), Q(is_demo=True))
    plans = real(Subscription.objects.all(), Q(customer__is_demo=True))
    routers = real(Router.objects.filter(is_managed=True), Q(is_demo=True))
    by = {r["purpose"]: r for r in paid.values("purpose").annotate(n=Count("id"), s=Sum("amount"))}
    total = paid.aggregate(s=Sum("amount"))["s"] or Decimal(0)
    ev = real(SubscriptionEvent.objects.filter(created_at__gte=start, created_at__lt=end), Q(subscription__customer__is_demo=True))
    audits = AuditLog.objects.filter(created_at__gte=start, created_at__lt=end)
    lines = [
        f"Money in: KES {total:,.0f} from {paid.count()} payments "
        f"(home {by.get('renewal', {}).get('n', 0) + by.get('subscription', {}).get('n', 0)}, "
        f"Wi-Fi {by.get('hotspot', {}).get('n', 0)}).",
        f"Refunds: KES {refunds.filter(status='completed', processed_at__gte=start, processed_at__lt=end).aggregate(s=Sum('amount'))['s'] or 0:,.0f}.",
        f"Failed or cancelled payments: {pays.filter(created_at__gte=start, created_at__lt=end, status__in=('failed', 'cancelled', 'timeout')).count()}; "
        f"waiting for review: {pays.filter(status='review').count()}.",
        f"New customers: {people.filter(created_at__gte=start, created_at__lt=end).count()}. "
        f"Plans activated/renewed: {ev.filter(event__in=('activated', 'renewed', 'auto_renewed_from_credit', 'renewed_from_account_balance')).count()}; "
        f"expired and cut off: {ev.filter(event='expired').count()}.",
        f"Running home plans: {plans.filter(status__in=('active', 'grace'), package__category='internet').count()}.",
        f"Accountability — free time or money given by staff: "
        f"{audits.filter(action__in=('subscription.manual_activate', 'wallet.credit', 'payment.manual_recorded', 'hotspot.voucher_batch')).count()} action(s); "
        f"payments simulated or blocked: {audits.filter(action='payment.demo_blocked').count()}; "
        f"people online without paying who were signed out: {audits.filter(action='network.unpaid_session_kicked').count()}.",
        f"Routers offline now: {routers.filter(status='offline').count()} of {routers.count()}.",
        f"Alerts still open: {SecurityAlert.objects.filter(acknowledged_at__isnull=True).count()} "
        f"({SecurityAlert.objects.filter(acknowledged_at__isnull=True, severity='critical').count()} need action now).",
    ]
    body = "\n".join(lines)
    # Mark the day as reported before sending, so a hiccup afterwards can't send the same report again every hour.
    SystemSetting.objects.update_or_create(key="operations.daily_report_for", defaults={"value": day.isoformat(),
                                                                                       "category": "general"})
    notify_staff("permissions.manage", "daily_report", {"date": day.strftime("%a %d %b"), "body": body},
                 channels=("in_app", "email"))
    SystemSetting.objects.update_or_create(key="operations.last_daily_report", defaults={"value": {"date": day.isoformat(), "lines": lines},
                                                                                        "category": "general"})
    return lines
