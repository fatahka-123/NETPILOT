"""
Predictive analytics using transparent statistical methods (no black boxes):

* Bandwidth forecast — ordinary least squares trend on daily peak throughput + hour-of-day profile.
* Peak periods — mean throughput by hour of day.
* Capacity — forecast peak vs. configured upstream capacity.
* Churn risk — additive score from account-behaviour signals only (payments, expiry, tickets, usage).
  No demographic or location-based profiling is used (spec §23.13).
"""
from collections import defaultdict
from datetime import timedelta

from django.db.models import Avg, Count, Max, Q
from django.utils import timezone

from apps.network.models import MetricSample, NetworkAlert, Router

from .models import Forecast


def _ols(xs, ys):
    n = len(xs)
    if n < 2:
        return 0.0, (ys[0] if ys else 0.0)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs) or 1
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    return slope, my - slope * mx


def bandwidth_forecast(days=30, history_days=60, upstream_capacity_mbps=None):
    since = timezone.now() - timedelta(days=history_days)
    qs = MetricSample.objects.filter(source_type="router", metric="rx_bps", recorded_at__gte=since)
    by_day, by_hour = defaultdict(float), defaultdict(list)
    simulated = qs.filter(is_simulated=True).exists()
    for s in qs.only("value", "recorded_at"):
        local = timezone.localtime(s.recorded_at)
        d = local.date()
        by_day[d] = max(by_day[d], s.value)
        by_hour[local.hour].append(s.value)
    if len(by_day) < 3:
        return {"status": "insufficient_data", "message": "At least 3 days of router throughput history are needed.",
                "days_available": len(by_day)}
    days_sorted = sorted(by_day)
    xs = [(d - days_sorted[0]).days for d in days_sorted]
    ys = [by_day[d] / 1e6 for d in days_sorted]
    slope, intercept = _ols(xs, ys)
    last_x = xs[-1]
    forecast = [{"date": (days_sorted[-1] + timedelta(days=i)).isoformat(),
                 "peak_mbps": round(max(0.0, intercept + slope * (last_x + i)), 1)} for i in range(1, days + 1)]
    hourly = {h: round(sum(v) / len(v) / 1e6, 1) for h, v in sorted(by_hour.items())}
    peaks = sorted(hourly, key=hourly.get, reverse=True)[:3]
    if upstream_capacity_mbps is None:
        from apps.core.models import SystemSetting

        upstream_capacity_mbps = SystemSetting.get("network.upstream_capacity_mbps", None)
    capacity = None
    if upstream_capacity_mbps:
        crossing = next((f for f in forecast if f["peak_mbps"] >= 0.8 * float(upstream_capacity_mbps)), None)
        capacity = {"upstream_capacity_mbps": upstream_capacity_mbps,
                    "utilisation_now_percent": round(100 * ys[-1] / float(upstream_capacity_mbps), 1),
                    "reaches_80_percent_on": crossing["date"] if crossing else None,
                    "recommendation": "Plan additional upstream capacity (e.g. a second Starlink terminal) before this date."
                    if crossing else "Current upstream capacity is sufficient for the forecast horizon."}
    result = {"method": "OLS linear trend on daily peak throughput; hour-of-day mean profile",
              "trend_mbps_per_day": round(slope, 2), "history": [{"date": d.isoformat(), "peak_mbps": round(by_day[d] / 1e6, 1)} for d in days_sorted],
              "forecast": forecast, "hourly_profile_mbps": hourly, "peak_hours": peaks, "capacity": capacity,
              "is_based_on_simulated_data": simulated}
    Forecast.objects.create(kind="bandwidth", horizon_days=days, method=result["method"], result=result,
                            data_points_used=qs.count(), is_based_on_simulated_data=simulated)
    return result


def network_anomalies():
    now = timezone.now()
    day = now - timedelta(days=1)
    week = now - timedelta(days=7)
    out = {"abnormal_routers": [], "congestion": [], "repeated_disconnections": [], "unusual_bandwidth": []}
    for r in Router.objects.all():
        stats_day = MetricSample.objects.filter(source_type="router", source_id=r.pk, recorded_at__gte=day)
        stats_week = MetricSample.objects.filter(source_type="router", source_id=r.pk, recorded_at__gte=week, recorded_at__lt=day)
        cpu_day = stats_day.filter(metric="cpu").aggregate(a=Avg("value"), m=Max("value"))
        cpu_week = stats_week.filter(metric="cpu").aggregate(a=Avg("value"))["a"]
        if cpu_day["a"] and cpu_week and cpu_day["a"] > cpu_week * 1.5 and cpu_day["a"] > 50:
            out["abnormal_routers"].append({"router": r.name, "cpu_avg_today": round(cpu_day["a"], 1),
                                            "cpu_avg_last_week": round(cpu_week, 1)})
        rx_day = stats_day.filter(metric="rx_bps").aggregate(a=Avg("value"))["a"]
        rx_week = stats_week.filter(metric="rx_bps").aggregate(a=Avg("value"))["a"]
        if rx_day and rx_week and rx_day > rx_week * 2:
            out["unusual_bandwidth"].append({"router": r.name, "avg_mbps_today": round(rx_day / 1e6, 1),
                                             "avg_mbps_last_week": round(rx_week / 1e6, 1)})
        if (cpu_day["m"] or 0) > 90:
            out["congestion"].append({"router": r.name, "peak_cpu": cpu_day["m"]})
    from apps.network.models import ConnectionEvent

    flappers = (ConnectionEvent.objects.filter(event="disconnected", occurred_at__gte=day).values("subscription__customer__account_number")
                .annotate(n=Count("id")).filter(n__gte=5).order_by("-n")[:20])
    out["repeated_disconnections"] = [{"account": f["subscription__customer__account_number"], "disconnects_24h": f["n"]} for f in flappers]
    out["open_critical_alerts"] = NetworkAlert.objects.filter(resolved_at__isnull=True, severity="critical").count()
    out["is_based_on_simulated_data"] = MetricSample.objects.filter(is_simulated=True, recorded_at__gte=week).exists()
    out["recommendations"] = []
    if out["abnormal_routers"]:
        out["recommendations"].append("Inspect routers with CPU well above their weekly baseline (firewall rules, queues, attacks).")
    if out["repeated_disconnections"]:
        out["recommendations"].append("Schedule link checks for subscribers with repeated disconnections (alignment, power, cabling).")
    if out["congestion"]:
        out["recommendations"].append("Consider load-balancing or upgrading congested routers.")
    return out


def churn_risk(limit=50, save=True):
    """Explainable churn score 0–100 from account behaviour."""
    from apps.customers.models import Customer
    from apps.support.models import Ticket

    now = timezone.now()
    results = []
    customers = Customer.objects.filter(status__in=["active", "expired", "suspended"]).select_related("user")
    for c in customers:
        signals, score = [], 0
        last_sub = c.subscriptions.order_by("-expires_at").first()
        if last_sub and last_sub.expires_at and last_sub.expires_at < now:
            days = (now - last_sub.expires_at).days
            score += min(40, 10 + days * 2)
            signals.append(f"Expired {days} day(s) ago without renewal")
        failed = c.payments.filter(status__in=["failed", "cancelled", "timeout"], created_at__gte=now - timedelta(days=30)).count()
        if failed:
            score += min(15, failed * 5)
            signals.append(f"{failed} failed payment attempt(s) in 30 days")
        tickets = Ticket.objects.filter(customer=c, created_at__gte=now - timedelta(days=30))
        tcount = tickets.count()
        if tcount >= 2:
            score += min(20, tcount * 5)
            signals.append(f"{tcount} support tickets in 30 days")
        low_csat = tickets.filter(satisfaction_rating__lte=2).count()
        if low_csat:
            score += 15
            signals.append("Gave a low satisfaction rating")
        if c.subscriptions.filter(cancellations__status="pending").exists():
            score += 30
            signals.append("Pending cancellation request")
        score = min(100, score)
        if save and c.churn_risk != score:
            Customer.objects.filter(pk=c.pk).update(churn_risk=score)
        if score:
            results.append({"customer_id": c.id, "account": c.account_number, "name": c.display_name, "score": score,
                            "signals": signals, "suggested_action": _retention_action(score, signals)})
    results.sort(key=lambda r: r["score"], reverse=True)
    return {"method": "Additive behavioural score (expiry, failed payments, tickets, CSAT, cancellation requests). "
                      "No demographic attributes are used.", "customers": results[:limit]}


def _retention_action(score, signals):
    if score >= 60:
        return "Personal call from support + loyalty offer (e.g. bonus days or one-tier upgrade for a month)."
    if any("ticket" in s for s in signals):
        return "Follow up on recent support issues; confirm they are resolved."
    if any("Expired" in s for s in signals):
        return "Send renewal reminder with a small renewal incentive."
    return "Monitor."


def growth_areas():
    from apps.coverage.models import CoverageZone, ServiceDemandRequest

    rows = []
    for z in CoverageZone.objects.all():
        demand = ServiceDemandRequest.objects.filter(Q(zone=z) | Q(nearest_zone=z)).count()
        subs = z.customer_set.filter(status="active").count() if hasattr(z, "customer_set") else 0
        rows.append({"zone": z.name, "demand_requests": demand, "active_customers": subs, "status": z.status})
    rows.sort(key=lambda r: r["demand_requests"], reverse=True)
    return {"areas": rows[:20]}
