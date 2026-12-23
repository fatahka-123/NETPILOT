"""Data usage insights: heavy users (morning alert) and the busiest hours of the day. Read-only: nothing here changes
a customer's plan, speed or access — it only tells you."""
from datetime import timedelta

from django.db.models import Sum
from django.db.models.functions import ExtractHour
from django.utils import timezone

GB = 1_000_000_000


def _day_bounds(day):
    start = timezone.localtime().replace(year=day.year, month=day.month, day=day.day, hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1)


def heavy_users(day=None, min_gb=20, times=3):
    """Customers who used far more than usual on `day` (default yesterday): at least `min_gb` GB and at least `times`
    their normal daily use over the 14 days before. Wi-Fi codes are listed when a code used `min_gb` GB that day."""
    from apps.hotspot.models import HotspotSession
    from apps.network.models import UsageRecord

    day = day or (timezone.localtime() - timedelta(days=1)).date()
    start, end = _day_bounds(day)
    before = start - timedelta(days=14)
    rows = []
    used = {r["subscription"]: r for r in UsageRecord.objects.filter(period_start__gte=start, period_start__lt=end)
            .values("subscription", "subscription__customer_id", "subscription__pppoe__username", "subscription__customer__user__first_name",
                    "subscription__customer__user__last_name", "subscription__package__name")
            .annotate(d=Sum("bytes_in"), u=Sum("bytes_out"))}
    normal = {r["subscription"]: int((r["d"] or 0) + (r["u"] or 0)) / 14 for r in UsageRecord.objects.filter(
        subscription__in=list(used), period_start__gte=before, period_start__lt=start).values("subscription")
        .annotate(d=Sum("bytes_in"), u=Sum("bytes_out"))}
    for sid, r in used.items():
        total = int((r["d"] or 0) + (r["u"] or 0))
        usual = normal.get(sid, 0)
        if total >= min_gb * GB and (usual == 0 or total >= times * usual):
            rows.append({"kind": "plan", "customer_id": r["subscription__customer_id"], "user": r["subscription__pppoe__username"] or "",
                         "name": f"{r['subscription__customer__user__first_name'] or ''} {r['subscription__customer__user__last_name'] or ''}".strip(),
                         "plan": r["subscription__package__name"], "total": total, "usual": int(usual),
                         "times": round(total / usual, 1) if usual else None})
    codes = {}
    for x in HotspotSession.objects.filter(started_at__gte=start, started_at__lt=end, voucher__isnull=False).select_related("voucher__product"):
        c = codes.setdefault(x.voucher_id, {"kind": "wifi", "customer_id": None, "user": x.voucher.code, "name": x.phone or x.voucher.phone or "",
                                            "plan": x.voucher.product.name, "total": 0, "usual": 0, "times": None, "devices": set()})
        c["total"] += int(x.bytes_in + x.bytes_out)
        if x.mac_address:
            c["devices"].add(x.mac_address)
    for c in codes.values():
        c["devices"] = len(c["devices"])
        if c["total"] >= min_gb * GB:
            rows.append(c)
    rows.sort(key=lambda r: -r["total"])
    return {"day": day.isoformat(), "min_gb": min_gb, "times": times, "results": rows}


def alert_heavy_users(cfg=None, now=None):
    """Once each morning (after 7 a.m.): tell the office who used far more than usual yesterday."""
    from apps.core.alerts import notify_owner
    from apps.notifications.services import notify_staff

    from .extras import notify_settings, once

    cfg = cfg or notify_settings()
    now = timezone.localtime(now or timezone.now())
    if now.hour < 7:
        return "before 7 a.m."
    day = (now - timedelta(days=1)).date()
    if not once(f"heavy-users:{day.isoformat()}"):
        return "already sent"
    d = heavy_users(day, cfg["heavy_min_gb"], 3)
    if not d["results"]:
        return 0
    top = "; ".join(f"{r['name'] or r['user']} {r['total'] / GB:,.0f} GB" + (f" ({r['times']}× usual)" if r.get("times") else "")
                    for r in d["results"][:5])
    title = f"{len(d['results'])} heavy user{'s' if len(d['results']) > 1 else ''} yesterday"
    body = (f"Used far more than usual on {day:%a %d %b}: {top}. Could be sharing, a virus or reselling — see Data usage → "
            "Heavy users. Nothing was changed for them.")
    try:
        notify_staff("customers.manage", "generic", {"title": title, "body": body}, channels=("in_app",))
    except Exception:  # noqa: BLE001
        pass
    notify_owner(title, body, priority="default", tags="chart_with_upwards_trend")
    return len(d["results"])


def busy_hours(days=7):
    """For each hour of the day (Kenya time): average data used by home customers and average Wi-Fi devices online."""
    from apps.hotspot.models import HotspotSession
    from apps.network.models import UsageRecord

    days = max(1, min(int(days), 90))
    now = timezone.localtime()
    since = (now - timedelta(days=days)).replace(minute=0, second=0, microsecond=0)
    tz = timezone.get_current_timezone()
    data = {r["h"]: int((r["d"] or 0) + (r["u"] or 0)) for r in UsageRecord.objects.filter(period_start__gte=since)
            .annotate(h=ExtractHour("period_start", tzinfo=tz)).values("h").annotate(d=Sum("bytes_in"), u=Sum("bytes_out"))}
    online = [0] * 24
    for s in HotspotSession.objects.filter(started_at__lt=now).exclude(ended_at__lt=since).only("started_at", "ended_at", "expires_at", "status")[:20000]:
        a = max(timezone.localtime(s.started_at), since)
        b = timezone.localtime(s.ended_at) if s.ended_at else min(now, timezone.localtime(s.expires_at) if s.expires_at else now)
        t = a.replace(minute=0, second=0, microsecond=0)
        steps = 0
        while t < b and steps < 24 * 90:
            online[t.hour] += 1
            t += timedelta(hours=1)
            steps += 1
    hours = [{"hour": h, "label": f"{h:02d}:00", "avg_bytes": int(data.get(h, 0) / days), "avg_wifi_online": round(online[h] / days, 1)}
             for h in range(24)]
    peak = max(hours, key=lambda x: (x["avg_bytes"], x["avg_wifi_online"]))
    quiet = min((x for x in hours if 6 <= x["hour"] <= 22), key=lambda x: (x["avg_bytes"], x["avg_wifi_online"]))
    has = any(x["avg_bytes"] or x["avg_wifi_online"] for x in hours)
    return {"days": days, "hours": hours, "peak": peak["label"] if has else None, "quiet": quiet["label"] if has else None}
