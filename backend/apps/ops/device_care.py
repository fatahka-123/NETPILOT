"""Device care: phone alert when a site agent stops, the weekly fibre signal check, the uptime report and the spare
parts list. The checks run every 5 minutes from the scheduler ("device-care"); none of them changes a device or a
customer — they only read, record and tell the owner.
"""
import logging
from collections import defaultdict
from datetime import timedelta

from django.utils import timezone

from apps.core.audit import audit

logger = logging.getLogger(__name__)

DEFAULTS = {"agent_alert": True, "agent_minutes": 10, "fibre_check": True, "fibre_report": True,
            "weak_dbm": -27.0, "drop_db": 3.0, "outage_hold_minutes": 5, "planned_warn": True, "weekly_summary": True}
SETTING = "ops.device_care"


def settings_get():
    from apps.core.models import SystemSetting

    s = SystemSetting.get(SETTING, {}) or {}
    return {**DEFAULTS, **{k: s[k] for k in DEFAULTS if k in s}}


def settings_save(data, by):
    from apps.core.models import SystemSetting

    cur = settings_get()
    for k in ("agent_alert", "fibre_check", "fibre_report", "planned_warn", "weekly_summary"):
        if k in data:
            cur[k] = bool(data[k])
    if "agent_minutes" in data:
        cur["agent_minutes"] = max(5, min(120, int(data["agent_minutes"] or 10)))
    if "outage_hold_minutes" in data:
        cur["outage_hold_minutes"] = max(0, min(60, int(data["outage_hold_minutes"] or 0)))
    if "weak_dbm" in data:
        cur["weak_dbm"] = max(-35.0, min(-20.0, float(data["weak_dbm"] or -27)))
    if "drop_db" in data:
        cur["drop_db"] = max(1.0, min(10.0, float(data["drop_db"] or 3)))
    SystemSetting.objects.update_or_create(key=SETTING, defaults={"value": cur, "category": "network"})
    audit("ops.device_care_saved", category="network", actor=by, metadata=cur)
    return cur


def _tell(title, body, priority="high", tags="warning"):
    """The owner's phone (NetPilot alerts app) and, in NetPilot, everyone who looks after the network."""
    from apps.core.alerts import notify_owner
    from apps.notifications.services import notify_staff

    try:
        notify_staff("network.manage", "generic", {"title": title, "body": body}, channels=("in_app",))
    except Exception:  # noqa: BLE001
        logger.exception("device care: in-app note failed")
    notify_owner(title, body, priority=priority, tags=tags)


# ------------------------------------------------------------------------------------------------ 1. site agent stopped
def agent_watch(now=None, cfg=None):
    """A site agent that has worked before and goes quiet for N minutes: tell the owner once, and again when it's back.
    Agents that never reported are not alerted (they're shown on the Devices page instead)."""
    from apps.core.models import SystemSetting
    from apps.network.models import AgentToken, Router

    now, cfg = now or timezone.now(), cfg or settings_get()
    if not cfg["agent_alert"]:
        return {"down": 0, "back": 0}
    state = dict(SystemSetting.get("ops.agent_down", {}) or {})
    limit = now - timedelta(minutes=cfg["agent_minutes"])
    out = {"down": 0, "back": 0}
    for tok in AgentToken.objects.filter(is_active=True, last_used_at__isnull=False, is_demo=False).select_related("node"):
        key = str(tok.pk)
        routers = list(Router.objects.filter(management="agent", is_managed=True, is_demo=False,
                                             **({"node": tok.node} if tok.node_id else {})).values_list("name", flat=True)[:6])
        where = f" ({tok.node.name})" if tok.node_id else ""
        if tok.last_used_at < limit and key not in state:
            mins = int((now - tok.last_used_at).total_seconds() // 60)
            _tell(f"Site agent stopped: {tok.name}{where}",
                  f"No report for {mins} min (last {timezone.localtime(tok.last_used_at):%H:%M}). "
                  + (f"Routers it looks after: {', '.join(routers)}. " if routers else "")
                  + "NetPilot can't see or control those routers until it's back. Check the site's power, the Starlink "
                    "connection and the agent device.", priority="high", tags="rotating_light")
            state[key] = tok.last_used_at.isoformat()
            out["down"] += 1
            audit("ops.agent_down_alert", category="network", target=tok, metadata={"minutes": mins})
        elif tok.last_used_at >= limit and key in state:
            since = timezone.datetime.fromisoformat(state.pop(key))
            mins = int((tok.last_used_at - since).total_seconds() // 60)
            _tell(f"Site agent back: {tok.name}{where}", f"Reporting again after about {mins} min.", priority="default",
                  tags="white_check_mark")
            out["back"] += 1
    for key in [k for k in state if not AgentToken.objects.filter(pk=k, is_active=True).exists()]:
        state.pop(key)  # agent removed or switched off: forget it
    SystemSetting.objects.update_or_create(key="ops.agent_down", defaults={"value": state, "category": "network"})
    return out


# ------------------------------------------------------------------------------------------------ 3. fibre signal check
PER_ROUND = 20  # boxes read per hourly round, so a big network is spread over the week


def fibre_round(now=None, cfg=None, force=False):
    """Once an hour: read the light level of up to 20 fibre boxes that haven't been read for a week.
    ``force``: someone pressed "Check now" — run straight away."""
    from . import onu_jobs
    from .extras import once
    from .models import OnuSignalReading, OpticalUnit

    now, cfg = now or timezone.now(), cfg or settings_get()
    if not force and (not cfg["fibre_check"] or not once(f"fibre_round:{timezone.localtime(now):%Y%m%d%H}")):
        return 0
    week = now - timedelta(days=7)
    recent = set(OnuSignalReading.objects.filter(at__gte=week).values_list("onu_id", flat=True))
    asked = 0
    from django.db.models import Q

    from .models import OLT

    readable = Q(olt__isnull=False) | Q(olt_name__in=list(OLT.objects.values_list("name", flat=True)))  # boxes with no OLT can't be read
    for onu in (OpticalUnit.objects.filter(readable, status="online", is_demo=False).exclude(pk__in=recent)
                .order_by("id")[:PER_ROUND * 3]):
        if asked >= PER_ROUND:
            break
        if onu.job_state == "waiting" and onu.job_at and onu.job_at > now - timedelta(hours=1):
            continue  # a read for it is already on its way
        try:
            onu_jobs.start(onu, "signal")
            asked += 1
        except Exception as exc:  # noqa: BLE001 — one box with no OLT set mustn't stop the rest
            logger.info("fibre check: %s skipped: %s", onu.serial, exc)
    return asked


def fibre_status(cfg=None):
    """Every fibre box with its latest light level and how it has changed. Weakest first."""
    from .models import OnuSignalReading, OpticalUnit

    cfg = cfg or settings_get()
    now = timezone.now()
    rows = []
    hist = defaultdict(list)
    for r in OnuSignalReading.objects.filter(at__gte=now - timedelta(days=90)).values("onu_id", "rx_power", "at").order_by("at"):
        hist[r["onu_id"]].append(r)
    for o in OpticalUnit.objects.exclude(status="waiting").select_related("customer__user"):
        h = hist.get(o.pk, [])
        latest = h[-1] if h else None
        rx = latest["rx_power"] if latest else o.rx_power
        old = [x["rx_power"] for x in h if x["at"] < now - timedelta(days=14)]
        base = max(old) if old else None  # its best level 2+ weeks ago
        drop = round(base - rx, 1) if base is not None and rx is not None else None
        state = ("unknown" if rx is None else "weak" if rx <= cfg["weak_dbm"]
                 else "weakening" if drop is not None and drop >= cfg["drop_db"] else "warning" if rx <= -25 else "good")
        rows.append({"id": o.pk, "serial": o.serial, "customer": o.customer.display_name if o.customer_id else "",
                     "account": o.customer.account_number if o.customer_id else "", "olt": o.olt_name, "port": o.port,
                     "status": o.status, "rx_power": rx, "was": base, "drop": drop, "state": state,
                     "read_at": latest["at"] if latest else None, "readings": len(h), "sample": o.is_demo,
                     "trend": [round(x["rx_power"], 1) for x in h[-8:]]})
    order = {"weak": 0, "weakening": 1, "warning": 2, "unknown": 3, "good": 4}
    rows.sort(key=lambda r: (order[r["state"]], r["rx_power"] if r["rx_power"] is not None else 0))
    real = [r for r in rows if not r["sample"]]
    week = now - timedelta(days=7)
    return {"rows": rows, "weak": sum(r["state"] == "weak" for r in real), "weakening": sum(r["state"] == "weakening" for r in real),
            "checked_this_week": sum(1 for r in real if r["read_at"] and r["read_at"] >= week),
            "online": sum(1 for r in real if r["status"] == "online"), "settings": {k: cfg[k] for k in ("weak_dbm", "drop_db")}}


def fibre_report(now=None, cfg=None, force=False):
    """Monday morning: tell the owner which lines are weak or getting weaker (once a week)."""
    from .extras import once

    now, cfg = now or timezone.now(), cfg or settings_get()
    local = timezone.localtime(now)
    if not force and (not cfg["fibre_report"] or local.weekday() != 0 or local.hour < 8
                      or not once(f"fibre_report:{local:%G-W%V}")):
        return None
    st = fibre_status(cfg)
    bad = [r for r in st["rows"] if not r["sample"] and r["state"] in ("weak", "weakening")]
    if not bad and not force:
        return st
    lines = [f"{r['account'] or r['serial']} {r['customer']}: {r['rx_power']} dBm" + (f" (was {r['was']})" if r["state"] == "weakening" else "")
             for r in bad[:8]]
    _tell(f"Fibre check: {st['weak']} weak, {st['weakening']} getting weaker",
          ("; ".join(lines) + ("…" if len(bad) > 8 else "") + ". Clean or re-splice these before the customers lose service.")
          if bad else "All fibre lines read this week look fine.", priority="default", tags="mag")
    return st


# ------------------------------------------------------------------------------------------------ 4. uptime report
UP = ("online", "degraded")
DOWN = ("offline", "unreachable", "down")


def uptime(days=7, now=None):
    """Uptime % of each router and Starlink dish over the last ``days``, from their recorded status changes."""
    from apps.network.models import DeviceStatusChange, Router, StarlinkTerminal

    now = now or timezone.now()
    start = now - timedelta(days=days)
    devices = [("router", r.pk, r.name, r.status, r.is_demo, r.node.name if r.node_id else "") for r in Router.objects.select_related("node")]
    devices += [("starlink", t.pk, t.name, t.status, t.is_demo, t.node.name if t.node_id else "") for t in StarlinkTerminal.objects.select_related("node")]
    # Devices with no history yet start being tracked now, from the status they have.
    have = set(DeviceStatusChange.objects.values_list("kind", "object_id").distinct())
    DeviceStatusChange.objects.bulk_create([DeviceStatusChange(kind=k, object_id=i, name=n[:100], status=s, is_demo=d, at=now)
                                            for k, i, n, s, d, _ in devices if (k, i) not in have])
    changes = defaultdict(list)
    for c in DeviceStatusChange.objects.filter(at__lte=now).filter(at__gte=start - timedelta(days=400)).values("kind", "object_id", "status", "at"):
        changes[(c["kind"], c["object_id"])].append(c)
    rows = []
    for kind, pk, name, status, demo, site in devices:
        ch = changes.get((kind, pk), [])
        before = [c for c in ch if c["at"] <= start]
        inside = [c for c in ch if c["at"] > start]
        if before:  # status known at the start of the period
            cur, t, seq = before[-1]["status"], start, inside
        elif inside:  # tracking began during the period
            cur, t, seq = inside[0]["status"], inside[0]["at"], inside[1:]
        else:
            cur, t, seq = status, now, []
        tracked_from = t
        up = down = longest = run = 0.0
        outages = 1 if cur in DOWN else 0
        for c in seq + [{"status": None, "at": now}]:
            span = max(0.0, (c["at"] - t).total_seconds())
            if cur in UP:
                up += span
            elif cur in DOWN:
                down += span
                run += span
                longest = max(longest, run)
            if c["status"] is None:
                break
            if c["status"] in DOWN and cur not in DOWN:
                outages, run = outages + 1, 0.0
            cur, t = c["status"], c["at"]
        measured = up + down
        rows.append({"kind": kind, "id": pk, "name": name, "site": site, "sample": demo,
                     "uptime": round(up / measured * 100, 2) if measured else None, "down_seconds": int(down),
                     "outages": outages, "longest_seconds": int(longest), "tracked_from": tracked_from,
                     "full_period": bool(before), "status": status})
    rows.sort(key=lambda r: (r["uptime"] is None, r["uptime"] if r["uptime"] is not None else 0))
    real = [r for r in rows if not r["sample"] and r["uptime"] is not None]
    return {"days": days, "rows": rows, "average": round(sum(r["uptime"] for r in real) / len(real), 2) if real else None,
            "tracking_since": DeviceStatusChange.objects.order_by("at").values_list("at", flat=True).first()}


# ------------------------------------------------------------------------------------------------ 5. spare parts
def _suggest(kind, n):
    if n <= 0:
        return 0
    per = {"router": 5, "starlink": 5, "olt": 5, "access_point": 10, "wireless_link": 6, "switch": 8, "ups": 8,
           "customer_router": 20, "tr069": 20, "onu": 20, "controller": 50}.get(kind, 10)
    return max(1, -(-n // per))  # 1 spare per `per` in use, at least one


def equipment():
    """Every real device with its model, serial number and site."""
    from apps.network.models import AccessPoint, CustomerRouter, Router, StarlinkTerminal

    from .models import OLT, ManagedDevice, OpticalUnit

    out = []
    src = [("router", "MikroTik router", Router.objects.select_related("node"), lambda o: o.model, "serial_number"),
           ("starlink", "Starlink dish", StarlinkTerminal.objects.select_related("node"), lambda o: "Starlink dish", "serial_number"),
           ("access_point", "Access point", AccessPoint.objects.select_related("node"), lambda o: o.make_model or (o.vendor or "").title(), "serial_number"),
           ("olt", "OLT", OLT.objects.select_related("node"), lambda o: o.model or o.get_brand_display(), "serial_number"),
           ("customer_router", "Customer router", CustomerRouter.objects.all(), lambda o: o.model or o.board, "serial_number"),
           ("tr069", "TR-069 router", ManagedDevice.objects.all(), lambda o: o.model, "serial"),
           ("onu", "Fibre box", OpticalUnit.objects.exclude(status="waiting"), lambda o: o.model, "serial")]
    for kind, label, qs, model, field in src:
        for o in qs:
            node = getattr(o, "node", None)
            out.append({"kind": kind, "type": label, "id": o.pk,
                        "name": getattr(o, "name", "") or getattr(o, "label", "") or getattr(o, "serial", "") or getattr(o, "serial_number", ""),
                        "model": (model(o) or "").strip() or "Unknown model", "serial": getattr(o, field, "") or "",
                        "serial_field": field, "site": node.name if node else (getattr(o, "olt_name", "") or ""),
                        "sample": o.is_demo, "added": o.created_at})
    return out


def spares():
    """Each equipment model in use, how many spares to keep, and how many are on the shelf."""
    from .models import SparePlan

    eq = [e for e in equipment() if not e["sample"]]
    use = defaultdict(lambda: {"in_use": 0, "sites": set()})
    for e in eq:
        if e["model"] == "Unknown model":
            continue  # can't plan spares for a model nobody wrote down (counted below)
        u = use[(e["kind"], e["model"])]
        u["in_use"] += 1
        if e["site"]:
            u["sites"].add(e["site"])
    plans = {(p.kind, p.model): p for p in SparePlan.objects.select_related("stock_item")}
    rows = []
    labels = {e["kind"]: e["type"] for e in equipment()}
    for key in set(use) | set(plans):
        kind, model = key
        u, p = use.get(key, {"in_use": 0, "sites": set()}), plans.get(key)
        linked = p and p.stock_item_id and p.stock_item.status == "in_stock"
        stock = (p.stock_item.quantity if linked else p.in_stock) if p else 0
        keep = p.keep if p else _suggest(kind, u["in_use"])
        rows.append({"kind": kind, "type": labels.get(kind, kind), "model": model, "in_use": u["in_use"],
                     "sites": sorted(u["sites"]), "suggested": _suggest(kind, u["in_use"]), "keep": keep, "in_stock": stock,
                     "short": max(0, keep - stock), "plan_id": p.pk if p else None, "planned": bool(p),
                     "stock_item": p.stock_item_id if p else None, "stock_item_name": p.stock_item.name if linked else "",
                     "notes": p.notes if p else ""})
    rows.sort(key=lambda r: (-r["short"], r["type"], r["model"]))
    return {"rows": rows, "short_models": sum(1 for r in rows if r["short"]), "short_units": sum(r["short"] for r in rows),
            "missing_serials": sum(1 for e in eq if not e["serial"]),
            "missing_models": sum(1 for e in eq if e["model"] == "Unknown model")}


SERIAL_MODELS = {"router": "network.Router", "starlink": "network.StarlinkTerminal", "access_point": "network.AccessPoint",
                 "olt": "ops.OLT", "customer_router": "network.CustomerRouter"}


def set_serial(kind, pk, serial, by):
    from django.apps import apps
    from rest_framework.exceptions import ValidationError

    if kind not in SERIAL_MODELS:
        raise ValidationError({"kind": "The serial number of this type comes from the device itself."})
    obj = apps.get_model(SERIAL_MODELS[kind]).objects.filter(pk=pk).first()
    if obj is None:
        raise ValidationError("Device not found.")
    old, obj.serial_number = obj.serial_number, str(serial or "").strip()[:80]
    obj.save(update_fields=["serial_number", "updated_at"])
    audit("ops.serial_set", category="network", target=obj, actor=by, metadata={"from": old, "to": obj.serial_number})
    return obj


def _weekly(now):
    from apps.network.care import weekly_summary

    return weekly_summary(now)


# ------------------------------------------------------------------------------------------------ scheduler entry
def _acs_sync():
    from .acs import auto_sync

    return auto_sync()


def _fibre_care():
    from .fibre_care import run as fibre_run

    return fibre_run()


def run(now=None):
    now = now or timezone.now()
    cfg = settings_get()
    out = {}
    for name, fn in (("agents", lambda: agent_watch(now, cfg)), ("fibre_round", lambda: fibre_round(now, cfg)),
                     ("fibre_report", lambda: bool(fibre_report(now, cfg))),
                     ("weekly_summary", lambda: bool(_weekly(now))), ("tr069_sync", _acs_sync),
                     ("fibre_care", _fibre_care)):
        try:
            out[name] = fn()
        except Exception as exc:  # noqa: BLE001 — one check failing mustn't stop the others
            logger.exception("device care %s failed", name)
            out[name] = f"error: {exc}"
    return out
