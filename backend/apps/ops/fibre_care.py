"""Fibre & TR-069 care: boxes filling up, routers whose fibre signal is getting weaker, customers changing their own
Wi-Fi, new routers set up from the customer's account, and the fibre cut finder.

None of this ever changes a customer's plan, price or balance.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from django.db.models import Avg, Count, Q
from django.utils import timezone

from apps.core.audit import audit

logger = logging.getLogger(__name__)
SETTING = "ops.fibre_care"
DEFAULTS = {
    "box_alert": True, "box_free_ports": 2,          # 1. tell me when a box has this many free ports or fewer
    "weak_alert": True, "weak_drop_db": 2.0,         # 2. weekly list of routers whose signal dropped this much
    "self_wifi": True,                               # 3. customers may change their own Wi-Fi name/password
    "welcome_link": True, "welcome_setup": False,    # 5. link new routers to customers; put the PPPoE login on them
    "cut_finder": True, "cut_min_boxes": 2,          # 6. this many dark boxes behind one cable = likely cut
}
SELF_WIFI_PER_DAY = 5


# ------------------------------------------------------------------------------------------------ settings
def settings_get():
    from apps.core.models import SystemSetting

    s = SystemSetting.get(SETTING, {}) or {}
    return {**DEFAULTS, **{k: s[k] for k in DEFAULTS if k in s}}


def settings_save(data, by):
    from apps.core.models import SystemSetting

    cur = settings_get()
    for k in ("box_alert", "weak_alert", "self_wifi", "welcome_link", "welcome_setup", "cut_finder"):
        if k in data:
            cur[k] = bool(data[k])
    if "box_free_ports" in data:
        cur["box_free_ports"] = max(0, min(16, int(data["box_free_ports"] or 0)))
    if "weak_drop_db" in data:
        cur["weak_drop_db"] = max(1.0, min(10.0, float(data["weak_drop_db"] or 2)))
    if "cut_min_boxes" in data:
        cur["cut_min_boxes"] = max(1, min(50, int(data["cut_min_boxes"] or 2)))
    SystemSetting.objects.update_or_create(key=SETTING, defaults={"value": cur, "category": "network"})
    audit("ops.fibre_care_saved", category="network", actor=by, metadata=cur)
    return cur


def _state(key):
    from apps.core.models import SystemSetting

    return dict(SystemSetting.get(key, {}) or {})


def _save_state(key, value):
    from apps.core.models import SystemSetting

    SystemSetting.objects.update_or_create(key=key, defaults={"value": value, "category": "network"})


def _tell(title, body, **kw):
    from .device_care import _tell as tell

    tell(title, body, **kw)


# ------------------------------------------------------------------------------------------------ 1. boxes filling up
def box_usage():
    """Every point with ports: how many are used (the bigger of what was typed and the boxes linked to it)."""
    from .models import FiberNode

    rows, limit = [], settings_get()["box_free_ports"]
    for n in FiberNode.objects.filter(ports__isnull=False, ports__gt=0).annotate(linked=Count("onus")).order_by("name"):
        used = max(n.ports_used or 0, n.linked)
        free = max(0, n.ports - used)
        rows.append({"id": n.id, "name": n.name, "kind": n.kind, "ports": n.ports, "used": used, "free": free,
                     "linked": n.linked, "state": "full" if free == 0 else "low" if free <= limit else "ok"})
    return rows


def box_alerts(cfg=None):
    """Tell the owner once when a box gets down to the free-port limit (and again if it fills completely)."""
    cfg = cfg or settings_get()
    if not cfg["box_alert"]:
        return 0
    state, sent = _state("ops.fibre_box_state"), 0
    for b in box_usage():
        key, was = str(b["id"]), _state_of(state, str(b["id"]))
        if b["state"] == "ok":
            state.pop(key, None)
            continue
        if was == b["state"] or (was == "full" and b["state"] == "low"):
            continue
        if b["state"] == "full":
            _tell(f"Fibre box full: {b['name']}", f"All {b['ports']} ports are in use. New customers there can't be connected "
                  "until you add a splitter or a new box.", priority="high", tags="warning")
        else:
            _tell(f"Fibre box nearly full: {b['name']}", f"Only {b['free']} of {b['ports']} ports left. Plan a bigger splitter "
                  "or a second box before you sell more there.", priority="default", tags="package")
        state[key] = b["state"]
        sent += 1
    _save_state("ops.fibre_box_state", state)
    return sent


def _state_of(state, key):
    return state.get(key)


# ------------------------------------------------------------------------------------------------ 2. weak TR-069 signal
def record_signal(device, rx, now=None):
    """Keep one reading an hour (or sooner if it moved by half a dB or more)."""
    from .models import AcsSignalReading

    now = now or timezone.now()
    last = AcsSignalReading.objects.filter(device=device).first()
    if last and now - last.at < timedelta(hours=1) and abs(last.rx_power - rx) < 0.5:
        return None
    return AcsSignalReading.objects.create(device=device, rx_power=rx, at=now)


def weak_routers(now=None, cfg=None):
    """Routers whose fibre signal this week is weaker than the week before by the set amount, or already weak."""
    from .device_care import settings_get as dc_settings
    from .models import AcsSignalReading, ManagedDevice

    now, cfg = now or timezone.now(), cfg or settings_get()
    weak_dbm = float(dc_settings()["weak_dbm"])
    week, prev = now - timedelta(days=7), now - timedelta(days=14)
    rows = []
    stats = {r["device"]: r for r in AcsSignalReading.objects.filter(at__gte=prev).values("device").annotate(
        this=Avg("rx_power", filter=Q(at__gte=week)), before=Avg("rx_power", filter=Q(at__lt=week)))}
    for d in ManagedDevice.objects.filter(Q(id__in=stats.keys()) | Q(rx_power__lt=weak_dbm)).select_related("customer"):
        s = stats.get(d.id, {})
        this, before = s.get("this"), s.get("before")
        drop = round(before - this, 1) if this is not None and before is not None else None
        why = []
        if drop is not None and drop >= cfg["weak_drop_db"]:
            why.append(f"down {drop} dB in a week")
        current = d.rx_power if d.rx_power is not None else this
        if current is not None and current < weak_dbm:
            why.append(f"weak ({current:.1f} dBm)")
        if why:
            rows.append({"id": d.id, "serial": d.serial, "customer": str(d.customer or ""), "rx_power": current,
                         "this_week": round(this, 1) if this is not None else None,
                         "last_week": round(before, 1) if before is not None else None, "drop": drop,
                         "why": " and ".join(why), "sample": d.is_demo})
    rows.sort(key=lambda r: (-(r["drop"] or 0), r["rx_power"] if r["rx_power"] is not None else 0))
    return rows


def weak_weekly(now=None, cfg=None):
    """Monday 8 am or later, once a week: the list above to the owner's phone (only when there's something on it)."""
    from .extras import once

    now, cfg = now or timezone.now(), cfg or settings_get()
    local = timezone.localtime(now)
    if not cfg["weak_alert"] or local.weekday() != 0 or local.hour < 8:
        return None
    rows = [r for r in weak_routers(now, cfg) if not r["sample"]]
    if not rows or not once(f"acs-weak:{local:%G-%V}"):
        return None
    lines = [f"• {r['customer'] or r['serial']}: {r['why']}" for r in rows[:8]]
    _tell(f"{len(rows)} fibre customer{'s' if len(rows) != 1 else ''} with a weakening signal",
          "Fix these before they complain (dirty connector, bent drop cable):\n" + "\n".join(lines)
          + ("\n…and more in TR-069 → Weak signal." if len(rows) > 8 else ""), priority="default", tags="chart_with_downwards_trend")
    return len(rows)


# ------------------------------------------------------------------------------------------------ 3. customer changes own Wi-Fi
def my_routers(customer):
    from .models import ManagedDevice

    return list(ManagedDevice.objects.filter(customer=customer).order_by("-last_inform_at"))


def my_wifi_change(user, device_id, data):
    from . import acs
    from .models import ManagedDevice

    if not settings_get()["self_wifi"]:
        raise acs.AcsError("Changing Wi-Fi from here is switched off — please contact support.")
    customer = getattr(user, "customer", None)
    d = ManagedDevice.objects.filter(pk=device_id, customer=customer).first() if customer else None
    if not d:
        raise acs.AcsError("That router isn't linked to your account.")
    since = timezone.now() - timedelta(hours=24)
    recent = [p for p in (d.pending or []) if p.get("by") == f"customer:{user.pk}" and str(p.get("at", "")) >= since.isoformat()]
    if len(recent) >= SELF_WIFI_PER_DAY:
        raise acs.AcsError("You've changed your Wi-Fi several times today — please try again tomorrow.")
    values = acs.check_command("wifi", data)
    entry = {"kind": "wifi", **{k: ("••••" if "password" in k else v) for k, v in values.items()},
             "at": timezone.now().isoformat(), "by": f"customer:{user.pk}", "who": "Customer (self-service)"}
    if d.is_demo:
        state = "sample"
    else:
        try:
            state = acs.send(d, "wifi", values)
        except acs.AcsError:
            entry["state"] = "failed"
            d.pending = ((d.pending or []) + [entry])[-20:]
            d.save(update_fields=["pending", "updated_at"])
            raise acs.AcsError("We couldn't reach your router right now. Please try again in a few minutes, or contact support.")
    entry["state"] = state
    d.pending = ((d.pending or []) + [entry])[-20:]
    if values.get("ssid"):
        d.ssid = values["ssid"]
    d.save()
    audit("ops.acs_self_wifi", category="network", actor=user, target=d, metadata={"state": state, "ssid": values.get("ssid", "")})
    return d, state


# ------------------------------------------------------------------------------------------------ 5. new router setup
def _serials(serial):
    """A Huawei/ZTE router can report its serial as hex (48575443A1B2C3D4) while the OLT shows HWTCA1B2C3D4."""
    s = (serial or "").strip().upper()
    out = {s}
    if len(s) == 16:
        try:
            prefix = bytes.fromhex(s[:8]).decode("ascii")
            if prefix.isalnum():
                out.add(prefix + s[8:])
        except ValueError:
            pass
    elif len(s) == 12 and s[:4].isalpha():
        out.add(s[:4].encode().hex().upper() + s[4:])
    return out


def match_customer(device):
    from apps.customers.models import CustomerEquipment

    from .models import OpticalUnit

    names = _serials(device.serial)
    q = Q()
    for n in names:
        q |= Q(serial__iexact=n)
    onu = OpticalUnit.objects.filter(q, customer__isnull=False).select_related("customer").first()
    if onu:
        return onu.customer, f"same serial as fibre box {onu.serial}"
    q = Q()
    for n in names:
        q |= Q(serial_number__iexact=n)
    eq = CustomerEquipment.objects.filter(q).select_related("customer").first()
    if eq:
        return eq.customer, "serial in the customer's equipment"
    return None, ""


def pppoe_for(customer):
    from apps.network.models import PPPoEAccount

    accs = PPPoEAccount.objects.filter(subscription__customer=customer).order_by("-id")
    return accs.filter(subscription__status="active").first() or accs.first()


def welcome(device, force=False, by=None):
    """A router seen for the first time: link it to its customer (by serial) and, if switched on, put the customer's
    PPPoE login on it so their internet works straight away. It never touches plans, prices or balances."""
    from . import acs

    cfg = settings_get()
    notes = []
    if not device.customer_id and (cfg["welcome_link"] or force):
        cust, how = match_customer(device)
        if cust:
            device.customer = cust
            notes.append(f"linked to {cust} ({how})")
    result = "checked"
    if device.customer_id and (cfg["welcome_setup"] or force) and not device.is_demo:
        acc = pppoe_for(device.customer)
        if not acc:
            notes.append("customer has no PPPoE account yet")
            result = "no_pppoe"
        elif device.pppoe_username == acc.username and not force:
            notes.append("PPPoE login already on the router")
        else:
            try:
                state = acs.send(device, "pppoe", {"username": acc.username, "password": acc.password})
                device.pppoe_username = acc.username
                device.pending = ((device.pending or []) + [{"kind": "pppoe", "username": acc.username, "password": "••••",
                                                             "at": timezone.now().isoformat(), "by": str(by or "NetPilot (new router)"),
                                                             "state": state}])[-20:]
                notes.append("PPPoE login sent" + (" — router will take it at its next check-in" if state == "queued" else ""))
                result = state
            except acs.AcsError as exc:
                notes.append(f"couldn't send the PPPoE login: {exc}")
                result = "failed"
    elif device.customer_id and device.is_demo and force:
        notes.append("sample router — nothing sent")
        result = "sample"
    if not device.customer_id:
        notes.append("no customer found with this serial — link it by hand")
        result = "no_customer"
    device.welcomed_at = timezone.now()
    device.welcome_note = "; ".join(notes)[:200]
    device.save()
    audit("ops.acs_welcome", category="network", actor=by, target=device, metadata={"result": result, "note": device.welcome_note})
    return {"result": result, "detail": device.welcome_note}


# ------------------------------------------------------------------------------------------------ 6. fibre cut finder
def _upstream():
    """For each point: the cable that feeds it and the point that cable comes from."""
    from .models import FiberRoute

    feed = {}
    for r in FiberRoute.objects.filter(from_node__isnull=False, to_node__isnull=False).order_by("id"):
        feed.setdefault(r.to_node_id, r)
    return feed


def _path(node_id, feed):
    out, seen = [], set()
    while node_id in feed and node_id not in seen:
        seen.add(node_id)
        r = feed[node_id]
        out.append(r)
        node_id = r.from_node_id
    return out


def find_cuts(cfg=None):
    """Points whose every fibre box has lost light ("dark"); the cable they all share, nearest to them, is the likely
    cut. Dark points with nothing in common each get their own feeding cable. Sample boxes are ignored."""
    from .models import OpticalUnit

    cfg = cfg or settings_get()
    boxes = list(OpticalUnit.objects.filter(fiber_node__isnull=False, is_demo=False, status__in=["online", "offline", "los"])
                 .values("fiber_node_id", "status", "serial", "customer_id"))
    by_node = {}
    for b in boxes:
        by_node.setdefault(b["fiber_node_id"], []).append(b)
    dark = {n: bs for n, bs in by_node.items() if bs and all(b["status"] == "los" for b in bs)}
    lost = sum(len(bs) for bs in dark.values())
    if lost < cfg["cut_min_boxes"]:
        return []
    feed = _upstream()
    paths = {n: _path(n, feed) for n in dark}
    common = None
    for p in paths.values():
        ids = [r.id for r in p]
        common = ids if common is None else [i for i in common if i in ids]
    cuts = {}
    if common:
        first = next(r for r in next(iter(paths.values())) if r.id == common[0])
        cuts[first.id] = (first, list(dark))
    else:
        for n, p in paths.items():
            if p and len(dark[n]) >= cfg["cut_min_boxes"]:
                cuts.setdefault(p[0].id, (p[0], []))[1].append(n)
    out = []
    for route, nodes in cuts.values():
        bs = [b for n in nodes for b in dark[n]]
        out.append({"route": route, "nodes": nodes, "boxes": [b["serial"] for b in bs],
                    "customers": sorted({b["customer_id"] for b in bs if b["customer_id"]})})
    return out


def cut_round(now=None, cfg=None):
    """Mark likely cuts on the map, open an incident and tell the owner; clear them when the light comes back.
    Customers are NOT messaged automatically (staff can from the incident once they've checked)."""
    from apps.customers.models import Customer
    from apps.network.models import NetworkIncident
    from apps.network.monitoring import next_incident_reference

    from .models import FiberNode, FiberRoute

    now, cfg = now or timezone.now(), cfg or settings_get()
    found = find_cuts(cfg) if cfg["cut_finder"] else []
    ids = {c["route"].id for c in found}
    opened = cleared = 0
    for c in found:
        r = c["route"]
        if r.cut_suspected_at:
            continue
        names = list(FiberNode.objects.filter(id__in=c["nodes"]).values_list("name", flat=True))
        people = [str(x) for x in Customer.objects.filter(id__in=c["customers"])[:20]]
        inc = NetworkIncident.objects.create(
            reference=next_incident_reference(), title=f"Likely fibre cut: {r.name}", severity="major" if len(c["boxes"]) > 10 else "minor",
            started_at=now, is_public=False, affected_customer_count=len(c["customers"]),
            description=(f"Fibre cut finder: every box behind {', '.join(names)} lost light at about {timezone.localtime(now):%H:%M}. "
                         f"The cable they share is {r.name}"
                         + (f" ({r.length_m:,} m)" if r.length_m else "") + f". Boxes: {', '.join(c['boxes'][:30])}. "
                         + (f"Customers: {', '.join(people)}." if people else "")
                         + " Customers have NOT been messaged — check first, then use “Message customers”."))
        r.cut_suspected_at, r.cut_incident = now, inc
        r.save(update_fields=["cut_suspected_at", "cut_incident", "updated_at"])
        _tell(f"Likely fibre cut: {r.name}", f"{len(c['boxes'])} fibre box{'es' if len(c['boxes']) != 1 else ''} behind "
              f"{', '.join(names)} lost light ({len(c['customers'])} customer{'s' if len(c['customers']) != 1 else ''}). "
              f"See it in red on Fibre map. Incident {inc.reference}; customers not messaged yet.", priority="high", tags="rotating_light")
        audit("ops.fibre_cut_found", category="network", target=r, metadata={"boxes": len(c["boxes"]), "incident": inc.reference})
        opened += 1
    for r in FiberRoute.objects.filter(cut_suspected_at__isnull=False).exclude(id__in=ids).select_related("cut_incident"):
        inc = r.cut_incident
        if inc and inc.status not in ("resolved", "closed"):
            inc.status, inc.resolved_at = "resolved", now
            inc.root_cause = inc.root_cause or "Light came back on the boxes behind this cable."
            inc.save(update_fields=["status", "resolved_at", "root_cause", "updated_at"])
        mins = int((now - r.cut_suspected_at).total_seconds() // 60)
        _tell(f"Fibre back: {r.name}", f"The boxes behind it have light again after about {mins} min.", priority="default",
              tags="white_check_mark")
        r.cut_suspected_at, r.cut_incident = None, None
        r.save(update_fields=["cut_suspected_at", "cut_incident", "updated_at"])
        cleared += 1
    return {"open": opened, "cleared": cleared, "now": len(ids)}


def cuts_now():
    from .models import FiberRoute

    return [{"id": r.id, "name": r.name, "since": r.cut_suspected_at, "incident": r.cut_incident.reference if r.cut_incident else "",
             "incident_id": r.cut_incident_id, "length_m": r.length_m}
            for r in FiberRoute.objects.filter(cut_suspected_at__isnull=False).select_related("cut_incident")]


# ------------------------------------------------------------------------------------------------ scheduler
def run(now=None):
    now, cfg = now or timezone.now(), settings_get()
    out = {}
    for name, fn in (("boxes", lambda: box_alerts(cfg)), ("weak", lambda: weak_weekly(now, cfg)), ("cuts", lambda: cut_round(now, cfg))):
        try:
            out[name] = fn()
        except Exception as exc:
            logger.exception("fibre care %s failed", name)
            out[name] = f"error: {exc}"
    return out
