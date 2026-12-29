"""Voucher insights for the owner: the daily voucher sales report and codes that look shared.

Daily report — for one day (Kenya time): codes first used per package and where they came from (printed, agent,
M-Pesa), money in (Wi-Fi M-Pesa payments and agents' float paid in), each agent's codes taken and used, and the
stock still sellable per package (working now, waiting for release). Sent once a day to the owner.

Shared codes — a code is meant for the number of devices its plan allows. NetPilot already refuses or signs off extra
devices; when that keeps happening, or the code is used at more than one venue, someone is probably passing it
around. Those codes are listed so the owner can cut them off, and an alert goes out when one crosses the line.
"""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.db.models import Count, Q, Sum
from django.utils import timezone

SHARE_EVENTS = ("hotspot.device_limit_kick", "hotspot.device_limit_refused")
ALERT_AFTER = 3  # extra-device attempts within 24 hours before the owner is told


def _day_bounds(day):
    start = timezone.make_aware(timezone.datetime.combine(day, timezone.datetime.min.time()))
    return start, start + timedelta(days=1)


def daily_report(day=None):
    from apps.payments.income import money_in, show_samples
    from apps.ops.models import AgentFloatEntry, VoucherAgent

    from .models import Voucher, VoucherBatch

    day = day or (timezone.localtime() - timedelta(days=1)).date()
    start, end = _day_bounds(day)
    now = timezone.now()
    keep = show_samples()  # sample codes and test payments stop counting once only real money counts

    def real(qs):
        return qs if keep else qs.filter(is_demo=False)

    used = real(Voucher.objects).filter(first_used_at__gte=start, first_used_at__lt=end).select_related("product", "batch")
    per_pkg = defaultdict(lambda: {"printed": 0, "agent": 0, "mpesa": 0, "free": 0, "value": Decimal(0)})
    for v in used:
        p = per_pkg[v.product.name]
        src = ("agent" if v.batch and v.batch.agent_id else "printed") if v.batch_id else ("mpesa" if v.phone else "free")
        p[src] += 1
        if src != "free":
            p["value"] += v.product.price or 0
    paid = money_in(keep).filter(purpose="hotspot", got_at__gte=start, got_at__lt=end)
    mpesa_in = paid.aggregate(s=Sum("net"))["s"] or Decimal(0)
    floats = real(AgentFloatEntry.objects).filter(kind="topup", created_at__gte=start, created_at__lt=end)
    float_in = floats.aggregate(s=Sum("amount"))["s"] or Decimal(0)
    agents = []
    for a in real(VoucherAgent.objects.all()).order_by("name"):
        taken = Voucher.objects.filter(batch__agent=a, created_at__gte=start, created_at__lt=end).count()
        a_used = used.filter(batch__agent=a).count()
        topup = floats.filter(agent=a).aggregate(s=Sum("amount"))["s"] or Decimal(0)
        if taken or a_used or topup:
            agents.append({"agent": a.name, "codes_taken": taken, "codes_used": a_used, "float_paid_in": topup,
                           "float_balance": a.float_balance})
    unused = real(Voucher.objects).filter(batch__isnull=False, batch__agent__isnull=True, first_used_at__isnull=True,
                                    status__in=("available", "sold")).filter(Q(valid_until__isnull=True) | Q(valid_until__gt=now))
    stock = []
    for r in (unused.values("product__name").annotate(ready=Count("id", filter=Q(batch__approved_at__isnull=False)),
                                                     waiting=Count("id", filter=Q(batch__approved_at__isnull=True)))
              .order_by("product__name")):
        stock.append({"package": r["product__name"], "working": r["ready"], "waiting_release": r["waiting"]})
    packages = [{"package": k, **{x: v[x] for x in ("printed", "agent", "mpesa", "free")},
                 "total": v["printed"] + v["agent"] + v["mpesa"] + v["free"], "value": v["value"]}
                for k, v in sorted(per_pkg.items(), key=lambda kv: -(kv[1]["value"]))]
    waiting_batches = VoucherBatch.objects.filter(approved_at__isnull=True, agent__isnull=True).count()
    return {"date": day.isoformat(), "codes_used": sum(p["total"] for p in packages),
            "value_used": sum((p["value"] for p in packages), Decimal(0)), "mpesa_in": mpesa_in, "mpesa_sales": paid.count(),
            "agent_float_in": float_in, "money_in": mpesa_in + float_in, "packages": packages, "agents": agents,
            "stock": stock, "batches_waiting_release": waiting_batches}


def without_money(r):
    """The same report for staff who may not see company income: codes, agents and stock only."""
    hide = ("money_in", "mpesa_in", "agent_float_in", "value_used")
    return {**{k: v for k, v in r.items() if k not in hide},
            "packages": [{k: v for k, v in p.items() if k != "value"} for p in r["packages"]],
            "agents": [{k: v for k, v in a.items() if k != "float_paid_in"} for a in r["agents"]]}


def report_text(r):
    day = timezone.datetime.fromisoformat(r["date"]).strftime("%a %d %b")
    lines = [f"Wi-Fi vouchers — {day}",
             f"Money in: KES {r['money_in']:,.0f} (M-Pesa Wi-Fi sales {r['mpesa_sales']}: KES {r['mpesa_in']:,.0f}; "
             f"agents' float paid in: KES {r['agent_float_in']:,.0f}).",
             f"Codes used: {r['codes_used']} worth KES {r['value_used']:,.0f}."]
    for p in r["packages"][:8]:
        parts = [f"{p[k]} {lbl}" for k, lbl in (("printed", "printed"), ("agent", "agent"), ("mpesa", "M-Pesa"), ("free", "free")) if p[k]]
        lines.append(f"• {p['package']}: {p['total']} ({', '.join(parts)})")
    for a in r["agents"][:8]:
        lines.append(f"• Agent {a['agent']}: took {a['codes_taken']}, used {a['codes_used']}, float left KES {a['float_balance']:,.0f}")
    low = [s for s in r["stock"] if s["working"] < 10]
    lines.append("Stock that works now: " + (", ".join(f"{s['package']} {s['working']}" for s in r["stock"][:8]) or "none") + ".")
    if low:
        lines.append("Running low: " + ", ".join(s["package"] for s in low) + ".")
    if r["batches_waiting_release"]:
        lines.append(f"{r['batches_waiting_release']} batch(es) waiting for release — those codes don't work yet.")
    return "\n".join(lines)


SETTING = "vouchers.daily_report"
DEFAULT_SETTINGS = {"enabled": True, "channels": ["in_app", "email"]}
CHANNELS = ("in_app", "email", "sms", "whatsapp", "telegram")


def settings_get():
    from apps.core.models import SystemSetting

    v = SystemSetting.get(SETTING) or {}
    out = {**DEFAULT_SETTINGS, **(v if isinstance(v, dict) else {})}
    out["channels"] = [c for c in out.get("channels") or [] if c in CHANNELS] or ["in_app"]
    return out


def settings_set(data, by):
    from apps.core.audit import audit
    from apps.core.models import SystemSetting

    cur = settings_get()
    if "enabled" in data:
        cur["enabled"] = bool(data["enabled"])
    if "channels" in data:
        cur["channels"] = [c for c in (data.get("channels") or []) if c in CHANNELS] or ["in_app"]
    SystemSetting.objects.update_or_create(key=SETTING, defaults={"value": cur, "category": "general"})
    audit("hotspot.voucher_report_settings", actor=by, metadata=cur)
    return cur


def send_daily(force=False, day=None, to=None):
    """Once a day after 7 a.m.: yesterday's voucher report to the owner (or to `to` when sent by hand)."""
    from apps.core.models import SystemSetting
    from apps.notifications.services import notify, notify_staff

    conf = settings_get()
    local = timezone.localtime()
    day = day or (local - timedelta(days=1)).date()
    if not force and (not conf["enabled"] or local.hour < 7 or SystemSetting.get(f"{SETTING}_for") == day.isoformat()):
        return None
    r = daily_report(day)
    body = report_text(r)
    ctx = {"date": f"Wi-Fi vouchers {day:%a %d %b}", "body": body}
    if to is not None:
        notify(to, "daily_report", ctx, conf["channels"])
        return r
    SystemSetting.objects.update_or_create(key=f"{SETTING}_for", defaults={"value": day.isoformat(), "category": "general"})
    notify_staff("permissions.manage", "daily_report", ctx, channels=conf["channels"])
    return r


# ------------------------------------------------------------------------------------------------ shared codes
def note_extra_device(voucher, mac="", where="", how="refused"):
    """Record one more device trying a code that's already in use on as many devices as it allows."""
    from apps.core.audit import audit

    audit(f"hotspot.device_limit_{'kick' if how == 'kick' else 'refused'}", category="hotspot", target=voucher,
          metadata={"mac": mac, "where": where})
    since = timezone.now() - timedelta(hours=24)
    from apps.core.models import AuditLog

    n = AuditLog.objects.filter(action__in=SHARE_EVENTS, target_type=voucher._meta.label, target_id=str(voucher.pk),
                                created_at__gte=since).count()
    if n >= ALERT_AFTER and cache.add(f"np:shared-code-alert:{voucher.pk}", 1, 24 * 3600):
        from apps.notifications.services import notify_staff

        notify_staff("hotspot.manage", "generic", {
            "title": f"Wi-Fi code {voucher.code} looks shared",
            "body": f"{n} extra devices tried code {voucher.code} ({voucher.product.name}) in the last 24 hours. "
                    "Check it in Hotspot vouchers → Shared codes and cut it off if it's being passed around."},
            channels=("in_app",))


def shared_codes(days=7):
    from apps.core.models import AuditLog

    from .models import HotspotSession, Voucher

    since = timezone.now() - timedelta(days=max(1, min(int(days or 7), 90)))
    ev = defaultdict(lambda: {"refused": 0, "kicked": 0, "last": None, "macs": set()})
    for a in AuditLog.objects.filter(action__in=SHARE_EVENTS, target_type=Voucher._meta.label, created_at__gte=since).values(
            "target_id", "action", "created_at", "metadata"):
        if not str(a["target_id"]).isdigit():
            continue
        e = ev[int(a["target_id"])]
        e["kicked" if a["action"].endswith("kick") else "refused"] += 1
        e["last"] = max(e["last"] or a["created_at"], a["created_at"])
        if (a["metadata"] or {}).get("mac"):
            e["macs"].add(a["metadata"]["mac"].upper())
    # codes used at more than one venue
    multi = {r["voucher"]: r["n"] for r in HotspotSession.objects.filter(started_at__gte=since, voucher__isnull=False)
             .values("voucher").annotate(n=Count("location", distinct=True)).filter(n__gt=1)}
    ids = set(ev) | set(multi)
    out = []
    for v in Voucher.objects.filter(pk__in=ids).select_related("product", "batch__agent", "location"):
        e = ev.get(v.pk) or {"refused": 0, "kicked": 0, "last": None, "macs": set()}
        devices = set(m.upper() for m in HotspotSession.objects.filter(voucher=v).exclude(mac_address="")
                      .values_list("mac_address", flat=True)) | e["macs"]
        pkg = getattr(v.product, "internet", None)
        allowed = (pkg.max_devices if pkg and pkg.max_devices else getattr(v.location, "max_devices_per_voucher", 1)) or 1
        places = multi.get(v.pk, 1)
        score = e["refused"] + e["kicked"] + (places - 1) * 3
        out.append({"id": v.pk, "code": v.code, "plan": v.product.name, "status": v.status, "phone": v.phone,
                    "source": f"Agent: {v.batch.agent.name}" if v.batch and v.batch.agent_id else "Printed" if v.batch_id
                    else "M-Pesa sale" if v.phone else "Free time",
                    "devices_allowed": allowed, "devices_seen": len(devices), "places": places,
                    "refused": e["refused"], "kicked": e["kicked"], "last_at": e["last"], "expires_at": v.expires_at,
                    "score": score, "suspicious": score >= ALERT_AFTER})
    out.sort(key=lambda r: (-r["score"], str(r["last_at"] or "")))
    return out
