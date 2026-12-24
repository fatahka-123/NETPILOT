from datetime import timedelta

from django.db.models import Sum
from django.utils import timezone

from .models import UsageRecord


def customer_usage_summary(customer, days=30):
    since = timezone.now() - timedelta(days=days)
    qs = UsageRecord.objects.filter(subscription__customer=customer, period_start__gte=since)
    agg = qs.aggregate(down=Sum("bytes_in"), up=Sum("bytes_out"), secs=Sum("session_seconds"))
    daily = {}
    for r in qs.order_by("period_start"):
        d = r.period_start.date().isoformat()
        daily.setdefault(d, {"date": d, "download_gb": 0.0, "upload_gb": 0.0})
        daily[d]["download_gb"] += r.bytes_in / 1e9
        daily[d]["upload_gb"] += r.bytes_out / 1e9
    return {"days": days, "download_gb": round((agg["down"] or 0) / 1e9, 2), "upload_gb": round((agg["up"] or 0) / 1e9, 2),
            "online_hours": round((agg["secs"] or 0) / 3600, 1),
            "daily": [{**v, "download_gb": round(v["download_gb"], 2), "upload_gb": round(v["upload_gb"], 2)} for v in daily.values()],
            "simulated": qs.filter(is_simulated=True).exists(), "has_data": qs.exists()}


def topology():
    """Graph for the interactive network map: upstream → nodes → routers → APs."""
    from .freshness import live_status
    from .models import AccessPoint, DistributionNode, Router, StarlinkTerminal

    nodes, edges = [], []
    for t in StarlinkTerminal.objects.all():
        nodes.append({"id": f"sl-{t.id}", "type": "starlink", "label": t.name, "status": live_status("starlink", t.status, t.last_seen_at)})
        if t.node_id:
            edges.append({"from": f"sl-{t.id}", "to": f"node-{t.node_id}"})
    for n in DistributionNode.objects.all():
        nodes.append({"id": f"node-{n.id}", "type": n.node_type, "label": n.name, "status": n.status,
                      "lat": n.latitude, "lng": n.longitude})
        if n.parent_id:
            edges.append({"from": f"node-{n.parent_id}", "to": f"node-{n.id}"})
    for r in Router.objects.all():
        nodes.append({"id": f"r-{r.id}", "type": "router", "label": r.name, "role": r.role,
                      "status": live_status("router", r.status, r.agent_reported_at if r.management == "agent" else r.last_seen_at),
                      "lat": r.latitude, "lng": r.longitude, "sessions": r.active_sessions})
        if r.parent_id:
            edges.append({"from": f"r-{r.parent_id}", "to": f"r-{r.id}"})
        elif r.node_id:
            edges.append({"from": f"node-{r.node_id}", "to": f"r-{r.id}"})
        if r.uplink_terminal_id:
            edges.append({"from": f"sl-{r.uplink_terminal_id}", "to": f"r-{r.id}"})
    for ap in AccessPoint.objects.all():
        nodes.append({"id": f"ap-{ap.id}", "type": "access_point", "label": ap.name, "status": live_status("access_point", ap.status, ap.last_seen_at or ap.last_checked_at),
                      "lat": ap.latitude, "lng": ap.longitude, "clients": ap.connected_clients})
        if ap.router_id:
            edges.append({"from": f"r-{ap.router_id}", "to": f"ap-{ap.id}"})
        elif ap.node_id:
            edges.append({"from": f"node-{ap.node_id}", "to": f"ap-{ap.id}"})
    return {"nodes": nodes, "edges": edges}
