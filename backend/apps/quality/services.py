"""Internet Health Score and performance transparency.

Score (0–100) is a weighted average of measurable indicators. Each component is 0–100:
  latency 20% · packet loss 20% · download vs plan 25% · upload vs plan 10% · uptime 15% · stability 10%
Missing components are excluded and weights renormalised; the response says which were missing.
"""
from datetime import timedelta
from statistics import pstdev

from django.utils import timezone

from .models import HealthScoreSnapshot, SpeedTest

WEIGHTS = {"latency": 20, "packet_loss": 20, "download": 25, "upload": 10, "uptime": 15, "stability": 10}


def _clamp(v):
    return max(0, min(100, round(v)))


def health_score(subscription, save=True):
    since = timezone.now() - timedelta(days=7)
    tests = list(SpeedTest.objects.filter(subscription=subscription, created_at__gte=since))
    pkg = getattr(subscription.package, "internet", None)
    comp, notes = {}, []
    if tests:
        lat = sum(t.latency_ms for t in tests) / len(tests)
        comp["latency"] = _clamp(100 - max(0, lat - 30) * 1.0)
        losses = [t.packet_loss_percent for t in tests if t.packet_loss_percent is not None]
        if losses:
            comp["packet_loss"] = _clamp(100 - (sum(losses) / len(losses)) * 20)
        if pkg:
            d = sum(t.download_mbps for t in tests) / len(tests)
            u = sum(t.upload_mbps for t in tests) / len(tests)
            comp["download"] = _clamp(100 * d / float(pkg.download_mbps))
            comp["upload"] = _clamp(100 * u / float(pkg.upload_mbps))
        if len(tests) >= 3:
            spread = pstdev([t.download_mbps for t in tests]) / (sum(t.download_mbps for t in tests) / len(tests) or 1)
            comp["stability"] = _clamp(100 - spread * 100)
    else:
        notes.append("No speed tests in the last 7 days — run a test for a more accurate score.")
    # Uptime from connection events (disconnections in the last 7 days)
    disconnects = subscription.connection_events.filter(event="disconnected", occurred_at__gte=since).count()
    if subscription.connection_events.exists():
        comp["uptime"] = _clamp(100 - disconnects * 5)
    else:
        diag = subscription.diagnostic_reports.order_by("-created_at").first()
        if diag:
            comp["uptime"] = 100 if diag.overall == "pass" else 70 if diag.overall == "warn" else 30
    if not comp:
        return {"score": None, "components": {}, "missing": list(WEIGHTS), "notes": notes + ["Not enough data yet."],
                "explanation": __doc__}
    total_w = sum(WEIGHTS[k] for k in comp)
    score = _clamp(sum(comp[k] * WEIGHTS[k] for k in comp) / total_w)
    missing = [k for k in WEIGHTS if k not in comp]
    if save:
        HealthScoreSnapshot.objects.create(subscription=subscription, score=score, components=comp,
                                           data_quality="partial" if missing else "measured")
    label = "Excellent" if score >= 85 else "Good" if score >= 70 else "Fair" if score >= 50 else "Poor"
    return {"score": score, "label": label, "components": comp, "weights": WEIGHTS, "missing": missing, "notes": notes,
            "explanation": "Weighted average of measured latency, packet loss, speed vs. your plan, upload, uptime and stability."}


def interpret_speed_test(test, pkg):
    """Distinguish ISP-side performance from home Wi-Fi/device limits; never treat one test as proof."""
    tips = []
    ratio = test.download_mbps / float(pkg.download_mbps) if pkg else None
    if test.connection_type == "wifi" and ratio is not None and ratio < 0.7:
        tips.append("You tested over Wi-Fi. Wi-Fi range, walls and interference often limit speed — test near the router or "
                    "with an Ethernet cable to separate Wi-Fi from network performance.")
    if test.latency_ms > 100:
        tips.append("High latency can come from Wi-Fi congestion or a busy device; it can also indicate network congestion.")
    if ratio is not None and ratio >= 0.85:
        verdict = "Your measured speed matches your plan."
    elif ratio is not None and ratio >= 0.5:
        verdict = "Speed is below your plan. Run a couple more tests at different times and on Ethernet if possible."
    elif ratio is not None:
        verdict = "Speed is well below your plan. If repeated wired tests agree, run diagnostics or contact support."
    else:
        verdict = "Result recorded."
    return {"verdict": verdict, "plan_ratio": round(ratio, 2) if ratio else None, "tips": tips,
            "disclaimer": "A single speed test reflects one moment and one path (including your Wi-Fi and device). "
                          "It is not a guarantee of end-to-end performance."}


def recommendations(subscription):
    recs = []
    tests = SpeedTest.objects.filter(subscription=subscription).order_by("-created_at")[:10]
    wifi_low = [t for t in tests if t.connection_type == "wifi" and t.package_download_mbps and t.download_mbps < 0.6 * t.package_download_mbps]
    wired_ok = [t for t in tests if t.connection_type == "ethernet" and t.package_download_mbps and t.download_mbps >= 0.8 * t.package_download_mbps]
    if wifi_low and wired_ok:
        recs.append({"type": "wifi_placement", "message": "Wired tests are good but Wi-Fi tests are slow — move the router to a "
                     "central, elevated spot or add a mesh node.", "product_hint": "mesh"})
    elif wifi_low:
        recs.append({"type": "local_wifi", "message": "Wi-Fi tests are slow. Try 5 GHz near the router, reduce interference, or test wired."})
    if tests and all(t.package_download_mbps and t.download_mbps >= 0.9 * t.package_download_mbps for t in tests[:3]):
        recs.append({"type": "package", "message": "You're consistently using your full plan speed — an upgrade may help at peak times."})
    from apps.customers.models import CustomerEquipment

    old = CustomerEquipment.objects.filter(customer=subscription.customer, equipment_type="router",
                                           installed_at__lte=timezone.now().date() - timedelta(days=4 * 365))
    if old.exists():
        recs.append({"type": "router_upgrade", "message": "Your router is over 4 years old; a Wi-Fi 6 router can improve coverage and speed."})
    return recs


def performance_history(subscription, days=30):
    since = timezone.now() - timedelta(days=days)
    tests = SpeedTest.objects.filter(subscription=subscription, created_at__gte=since).order_by("created_at")
    disconnects = subscription.connection_events.filter(event="disconnected", occurred_at__gte=since).order_by("occurred_at")
    daily = {}
    for t in tests:
        d = timezone.localtime(t.created_at).date().isoformat()
        daily.setdefault(d, []).append(t)
    return {
        "tests": [{"at": t.created_at, "down": t.download_mbps, "up": t.upload_mbps, "latency": t.latency_ms,
                   "jitter": t.jitter_ms, "loss": t.packet_loss_percent, "type": t.connection_type} for t in tests],
        "daily": [{"date": d, "avg_down": round(sum(x.download_mbps for x in v) / len(v), 1),
                   "avg_latency": round(sum(x.latency_ms for x in v) / len(v), 1)} for d, v in daily.items()],
        "interruptions": [{"at": e.occurred_at, "detail": e.detail} for e in disconnects],
        "health_history": list(subscription.health_scores.filter(recorded_at__gte=since).values("recorded_at", "score")),
    }
