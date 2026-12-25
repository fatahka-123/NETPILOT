"""Network monitoring: router/Starlink polling, alert evaluation, outage detection and communication."""
import logging
import math
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from apps.core.consumers import broadcast
from apps.core.exceptions import IntegrationError

from . import mikrotik
from .models import (AccessPoint, DistributionNode, MetricSample, NetworkAlert, NetworkIncident, NetworkInterface,
                     Router, StarlinkTerminal)

logger = logging.getLogger("netpilot.monitoring")

# Metrics the official Starlink interfaces may not expose to every account/terminal.
STARLINK_OPTIONAL_METRICS = ["obstruction_percent", "snr", "downlink_throughput_bps", "uplink_throughput_bps"]


def _sample(source_type, source_id, metric, value, simulated, at):
    if value is None:
        return
    MetricSample.objects.create(source_type=source_type, source_id=source_id, metric=metric, value=float(value),
                                is_simulated=simulated, recorded_at=at)


def _parse_uptime(s):
    if not s or not isinstance(s, str):
        return None
    total, num = 0, ""
    units = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}
    for ch in s:
        if ch.isdigit():
            num += ch
        elif ch in units and num:
            total += int(num) * units[ch]
            num = ""
    return total


def raise_alert(kind, message, severity="warning", value=None, **target):
    existing = NetworkAlert.objects.filter(kind=kind, resolved_at__isnull=True, **target).first()
    if existing:
        return existing
    alert = NetworkAlert.objects.create(kind=kind, message=message, severity=severity, value=value, **target)
    alert.is_new = True
    broadcast("noc", {"type": "alert", "id": alert.id, "kind": kind, "severity": severity, "message": message})
    if severity == "critical":
        from apps.notifications.services import notify_staff

        notify_staff("network.view", "network_alert", {"message": message, "severity": severity})
    return alert


# Owner alert rules (NOC → Alerts → Alert rules): metric → (sample source, sample metric names, unit)
RULE_METRICS = {"cpu": ("router", ("cpu",), "%"), "memory": ("router", ("memory",), "%"),
                "bandwidth": ("router", ("rx_bps", "tx_bps"), "Mbps"),
                "latency": ("starlink", ("latency_ms",), "ms"), "packet_loss": ("starlink", ("packet_loss_percent",), "%")}


def _rule_value(rule, source, source_id, now):
    """The metric over the rule's window: the average of the samples in the last `window_minutes` (bandwidth adds
    download and upload, in Mbps). None when there's nothing measured yet."""
    from django.db.models import Avg

    _, names, _ = RULE_METRICS[rule.metric]
    since = now - timedelta(minutes=max(1, rule.window_minutes or 1))
    total = None
    for n in names:
        avg = MetricSample.objects.filter(source_type=source, source_id=source_id, metric=n, recorded_at__gte=since)\
            .aggregate(a=Avg("value"))["a"]
        if avg is not None:
            total = (total or 0) + avg
    if total is not None and rule.metric == "bandwidth":
        total = total / 1e6
    return total


def apply_alert_rules(source, obj, name, now, builtin=None):
    """Check every active alert rule for this router / Starlink, together with the built-in limits.
    builtin: {metric: (breached, message, severity, value)} from the device's own settings (e.g. router CPU limit).
    One alert per metric; it closes itself once neither a rule nor the built-in limit is breached."""
    from apps.network.models import AlertRule

    builtin = dict(builtin or {})
    target = {"router": obj} if source == "router" else {"terminal": obj}
    breaches = {m: v for m, v in builtin.items() if v[0]}
    for rule in AlertRule.objects.filter(is_active=True, metric__in=[m for m, v in RULE_METRICS.items() if v[0] == source]):
        val = _rule_value(rule, source, obj.pk, now)
        if val is None or val < rule.threshold:
            continue
        unit = RULE_METRICS[rule.metric][2]
        msg = f"{name}: {rule.name} — {rule.metric.replace('_', ' ')} {val:.1f}{unit} over the last {rule.window_minutes} min (limit {rule.threshold:g}{unit})"
        rank = {"info": 0, "warning": 1, "critical": 2}
        cur = breaches.get(rule.metric)
        if cur is None or rank.get(rule.severity, 1) > rank.get(cur[2], 1):
            breaches[rule.metric] = (True, msg, rule.severity, round(val, 2), rule)
    for metric in set(builtin) | {m for m, v in RULE_METRICS.items() if v[0] == source}:
        b = breaches.get(metric)
        if not b:
            resolve_alerts(metric, **target)
            continue
        alert = raise_alert(metric, b[1], b[2], b[3], **target)
        rule = b[4] if len(b) > 4 else None
        if rule is not None and getattr(alert, "is_new", False) and rule.notify_roles:
            _notify_roles(rule.notify_roles, b[1], rule.severity)


def _notify_roles(roles, message, severity):
    """Tell the staff roles the rule names (e.g. ["noc_engineer", "isp_owner"])."""
    from apps.accounts.models import User
    from apps.notifications.services import notify

    roles = [str(r).strip() for r in (roles if isinstance(roles, list) else [roles]) if str(r).strip()]
    for u in User.objects.filter(is_active=True, role__in=roles):
        try:
            notify(u, "network_alert", {"message": message, "severity": severity}, ["in_app", "push"])
        except Exception:  # noqa: BLE001
            logger.exception("alert rule notification failed for %s", u.pk)


def resolve_alerts(kind, **target):
    NetworkAlert.objects.filter(kind=kind, resolved_at__isnull=True, **target).update(resolved_at=timezone.now())


def poll_router(router: Router):
    now = timezone.now()
    try:
        client = mikrotik.client_for(router)
        res = client.resources()
        ifaces = client.interfaces()
        sessions = client.active_ppp()
        if hasattr(client, "close"):
            client.close()
    except IntegrationError as exc:
        was_online = router.status == "online"
        router.status = "offline"
        router.last_poll_error = str(exc)[:255]
        router.save(update_fields=["status", "last_poll_error"])
        raise_alert("router_offline", f"Router {router.name} is unreachable", "critical", router=router)
        if was_online:
            detect_outage(router)
        return {"router": router.pk, "status": "offline", "error": str(exc)}

    simulated = bool(res.get("simulated"))
    prev_status = router.status
    router.status = "online"
    router.last_seen_at = now
    router.last_poll_error = ""
    router.cpu_load = res.get("cpu_load")
    router.memory_used_percent = res.get("memory_used_percent")
    router.uptime_seconds = _parse_uptime(res.get("uptime"))
    router.routeros_version = (res.get("version") or "")[:30]
    router.active_sessions = len(sessions)
    router.save()
    _sample("router", router.pk, "cpu", router.cpu_load, simulated, now)
    _sample("router", router.pk, "memory", router.memory_used_percent, simulated, now)
    _sample("router", router.pk, "sessions", router.active_sessions, simulated, now)

    total_rx_bps = total_tx_bps = 0
    for i in ifaces:
        obj, _ = NetworkInterface.objects.get_or_create(router=router, name=i["name"])
        elapsed = (now - obj.updated_at).total_seconds() if obj.rx_bytes else 0
        if elapsed > 0 and i["rx_bytes"] >= obj.rx_bytes:
            obj.rx_bps = int((i["rx_bytes"] - obj.rx_bytes) * 8 / elapsed)
            obj.tx_bps = int((i["tx_bytes"] - obj.tx_bytes) * 8 / elapsed)
            total_rx_bps += obj.rx_bps
            total_tx_bps += obj.tx_bps
        obj.interface_type, obj.mac_address = i.get("type", "")[:30], i.get("mac", "")[:17]
        obj.is_running, obj.is_disabled = i["running"], i["disabled"]
        obj.rx_bytes, obj.tx_bytes = i["rx_bytes"], i["tx_bytes"]
        obj.rx_errors, obj.tx_errors = i["rx_errors"], i["tx_errors"]
        obj.save()
    _sample("router", router.pk, "rx_bps", total_rx_bps, simulated, now)
    _sample("router", router.pk, "tx_bps", total_tx_bps, simulated, now)

    resolve_alerts("router_offline", router=router)
    cpu_hit = router.cpu_load is not None and router.cpu_load >= router.cpu_alert_percent
    mem_hit = router.memory_used_percent is not None and router.memory_used_percent >= router.memory_alert_percent
    apply_alert_rules("router", router, router.name, now, builtin={
        "cpu": (cpu_hit, f"{router.name} CPU at {router.cpu_load}%", "warning", router.cpu_load),
        "memory": (mem_hit, f"{router.name} memory at {router.memory_used_percent}%", "warning", router.memory_used_percent)})
    if prev_status == "offline":
        auto_resolve_incidents(router)
    broadcast("noc", {"type": "router", "id": router.pk, "status": router.status, "cpu": router.cpu_load,
                      "memory": router.memory_used_percent, "sessions": router.active_sessions, "simulated": simulated})
    return {"router": router.pk, "status": "online", "simulated": simulated}


def ingest_starlink(terminal: StarlinkTerminal, metrics: dict, simulated=False):
    """Store Starlink metrics pushed by an edge agent (starlink-grpc on the LAN) or the demo generator.

    Only metrics actually present are stored; missing ones are recorded as unavailable.
    """
    now = timezone.now()
    known = {"latency_ms", "packet_loss_percent", "downlink_throughput_bps", "uplink_throughput_bps",
             "obstruction_percent", "uptime_seconds", "snr", "state"}
    present = {k: v for k, v in metrics.items() if k in known and v is not None}
    terminal.latest_metrics = {**present, "simulated": simulated, "at": now.isoformat()}
    terminal.unavailable_metrics = sorted(m for m in known - {"state"} if m not in present)
    terminal.last_seen_at = now
    state = str(present.get("state", "CONNECTED")).upper()
    terminal.status = "online" if state in ("CONNECTED", "ONLINE") else "offline"
    latency, loss = present.get("latency_ms"), present.get("packet_loss_percent")
    if terminal.status == "online" and ((latency and latency > terminal.latency_alert_ms) or (loss and loss > terminal.loss_alert_percent)):
        terminal.status = "degraded"
    terminal.save()
    for k, v in present.items():
        if k != "state":
            _sample("starlink", terminal.pk, k, v, simulated, now)
    if terminal.status == "offline":
        raise_alert("upstream", f"Starlink uplink {terminal.name} is down", "critical", terminal=terminal)
    else:
        resolve_alerts("upstream", terminal=terminal)
        apply_alert_rules("starlink", terminal, f"Starlink {terminal.name}", now, builtin={
            "latency": (terminal.status == "degraded", f"Starlink {terminal.name} degraded: {latency} ms latency, {loss}% loss",
                        "warning", latency)})
    broadcast("noc", {"type": "starlink", "id": terminal.pk, "status": terminal.status, "metrics": terminal.latest_metrics})
    return terminal


def demo_starlink_metrics(terminal):
    import math
    import time

    t = time.time() / 300
    return {"latency_ms": round(42 + 12 * math.sin(t + terminal.pk), 1),
            "packet_loss_percent": round(max(0, 0.6 * math.sin(t * 1.7)), 2),
            "downlink_throughput_bps": int((180 + 60 * math.sin(t)) * 1e6),
            "uplink_throughput_bps": int((18 + 6 * math.sin(t)) * 1e6), "state": "CONNECTED"}


def affected_subscriptions(routers=None, nodes=None, zones=None):
    from apps.subscriptions.models import Subscription

    q = Q()
    if routers:
        q |= Q(pppoe__router__in=routers) | Q(router__in=routers)
        q |= Q(customer__locations__access_point__router__in=routers)
    if nodes:
        q |= Q(customer__locations__access_point__node__in=nodes)
    if zones:
        q |= Q(customer__locations__coverage_zone__in=zones) | Q(customer__coverage_zone__in=zones)
    if not q:
        return Subscription.objects.none()
    return Subscription.objects.filter(q, status__in=["active", "grace"]).distinct()


def _descendant_routers(router):
    out, stack = [router], [router]
    while stack:
        r = stack.pop()
        for child in r.children.all():
            out.append(child)
            stack.append(child)
    return out


def next_incident_reference():
    today = timezone.now().strftime("%y%m%d")
    n = NetworkIncident.objects.filter(reference__startswith=f"INC{today}").count() + 1
    return f"INC{today}{n:03d}"


def detect_outage(router):
    """Smart outage communication: find affected subscribers, open an incident, notify them."""
    routers = _descendant_routers(router)
    subs = affected_subscriptions(routers=routers)
    open_inc = NetworkIncident.objects.filter(affected_routers=router, status__in=["investigating", "identified"]).first()
    if open_inc:
        return open_inc
    inc = NetworkIncident.objects.create(
        reference=next_incident_reference(), title=f"Service interruption around {router.node or router.name}",
        description="Automatically detected: equipment stopped responding to monitoring.",
        severity="major" if subs.count() > 10 else "minor", started_at=timezone.now(),
        affected_customer_count=subs.count())
    inc.affected_routers.set(routers)
    if router.node:
        inc.affected_nodes.add(router.node)
        if router.node.coverage_zone:
            inc.affected_zones.add(router.node.coverage_zone)
    NetworkAlert.objects.filter(router__in=routers, resolved_at__isnull=True).update(incident=inc)
    from .care import schedule_outage_messages

    schedule_outage_messages(inc)  # customers are told only if it's still down after the hold time
    from apps.support.desk import on_outage

    on_outage(inc, True)
    return inc


def notify_incident(incident, template, extra=None):
    from apps.notifications.services import notify

    subs = affected_subscriptions(routers=list(incident.affected_routers.all()), nodes=list(incident.affected_nodes.all()),
                                  zones=list(incident.affected_zones.all()))
    seen = set()
    for sub in subs.select_related("customer__user"):
        if sub.customer_id in seen:
            continue
        seen.add(sub.customer_id)
        notify(sub.customer.user, template, {"reference": incident.reference, "title": incident.title,
                                             "eta": incident.expected_resolution_at, **(extra or {})},
               channels=["whatsapp", "in_app", "push"])  # WhatsApp: SMS to everyone on a site is costly
    field = {"service_interruption": "customers_notified_at", "network_restored": "restoration_notified_at",
             "maintenance_scheduled": "prewarned_at"}.get(template)
    if field:
        setattr(incident, field, timezone.now())
    incident.affected_customer_count = max(incident.affected_customer_count, len(seen))
    incident.save()
    return len(seen)


def auto_resolve_incidents(router):
    for inc in NetworkIncident.objects.filter(affected_routers=router, status__in=["investigating", "identified", "monitoring"]):
        if not inc.affected_routers.filter(status="offline").exists():
            inc.status = "resolved"
            inc.resolved_at = timezone.now()
            inc.save()
            if inc.customers_notified_at and not inc.messages_held:  # only tell "it's back" to people told it was down
                notify_incident(inc, "network_restored")
            from apps.subscriptions.services import apply_outage_credits

            apply_outage_credits(inc)
            from apps.support.desk import on_outage

            on_outage(inc, False)


def availability(source_type, source_id, days=30):
    """Uptime % from samples: proportion of polling intervals with a sample."""
    since = timezone.now() - timedelta(days=days)
    from apps.core.models import IntegrationLog  # noqa: F401

    if source_type == "router":
        # Share of 5-minute slots in which the router answered at least once, counted from its first reading if it is
        # newer than the window (a router added 8 days ago that was never down is 100%, not 8/30 = 27%). Slots, not
        # single readings, so a few missed polls while NetPilot itself restarts don't count as the router being down.
        readings = MetricSample.objects.filter(source_type="router", source_id=source_id, metric="cpu", is_simulated=False)
        slot_seconds = SLOT_SECONDS
        if not readings.exists():  # demo routers: their made-up history has one reading an hour, so count hours
            readings = MetricSample.objects.filter(source_type="router", source_id=source_id, metric="cpu")
            slot_seconds = 3600
        first = readings.order_by("recorded_at").values_list("recorded_at", flat=True).first()
        if first is None:
            return None
        start = max(since, first)
        slots = max(1, math.ceil((timezone.now() - start).total_seconds() / slot_seconds))
        up = len({int(t.timestamp() // slot_seconds) for t in readings.filter(recorded_at__gte=start).values_list("recorded_at", flat=True).iterator()})
        return round(min(100.0, 100.0 * up / slots), 2)
    return None


SLOT_SECONDS = 300  # availability is measured in 5-minute slots
SAMPLE_RETENTION_DAYS = 35  # graphs show up to 48 h, availability 30 days: older per-minute readings are deleted


def prune_samples(days=SAMPLE_RETENTION_DAYS, batch=5000):
    """Delete per-minute readings older than `days`, a few thousand at a time (short locks on the live database).
    Without this the table grows by ~1.3 million rows a month and would fill the database."""
    cutoff = timezone.now() - timedelta(days=days)
    removed = 0
    while True:
        ids = list(MetricSample.objects.filter(recorded_at__lt=cutoff).values_list("pk", flat=True)[:batch])
        if not ids:
            return removed
        removed += MetricSample.objects.filter(pk__in=ids).delete()[0]


def network_overview(hide_samples=False):
    """The Network overview numbers. ``hide_samples``: leave out the demo routers/dishes that came with setup."""
    from datetime import timedelta

    from django.utils import timezone

    from apps.hotspot.models import HotspotSession
    from apps.subscriptions.models import Subscription

    from .freshness import quiet_text

    now = timezone.now()
    routers = Router.objects.all()
    terminals = StarlinkTerminal.objects.all()
    samples = routers.filter(is_demo=True).count() + terminals.filter(is_demo=True).count()
    if hide_samples:
        routers, terminals = routers.filter(is_demo=False), terminals.filter(is_demo=False)
    seen = lambda r: r.agent_reported_at if r.management == "agent" else r.last_seen_at  # noqa: E731
    online = [r for r in routers if r.status == "online" and not quiet_text("router", seen(r), now)]
    # Throughput: each router's latest reading from the last 10 minutes (old readings don't count).
    rx = tx = 0
    for metric in ("rx_bps", "tx_bps"):
        latest = {}
        for smp in (MetricSample.objects.filter(source_type="router", metric=metric, source_id__in=[r.pk for r in routers],
                                                recorded_at__gte=now - timedelta(minutes=10))
                    .order_by("source_id", "-recorded_at").values("source_id", "value")):
            latest.setdefault(smp["source_id"], smp["value"])
        if metric == "rx_bps":
            rx = int(sum(latest.values()))
        else:
            tx = int(sum(latest.values()))
    pppoe = sum(r.active_sessions or 0 for r in online)  # only routers that are really reporting
    hotspot = HotspotSession.objects.filter(status="active").count()
    return {
        "routers_total": routers.count(),
        "routers_online": len(online),
        "routers_offline": routers.filter(status="offline").count(),
        "routers_quiet": sum(1 for r in routers if r.status == "online" and quiet_text("router", seen(r), now)),
        "access_points": AccessPoint.objects.filter(**({"is_demo": False} if hide_samples else {})).count(),
        "distribution_nodes": DistributionNode.objects.count(),
        "online_now": pppoe + hotspot,
        "paying_customers": Subscription.objects.filter(status="active").count(),
        "connected_subscribers": pppoe + hotspot,  # kept for older screens: people online now
        "active_pppoe_sessions": pppoe,
        "active_hotspot_sessions": hotspot,
        "network_throughput_bps": rx,
        "upload_bps": tx,
        "upstream": [{"id": t.id, "name": t.name, "status": t.status, "metrics": t.latest_metrics, "sample": t.is_demo,
                      "quiet": quiet_text("starlink", t.last_seen_at, now), "unavailable_metrics": t.unavailable_metrics} for t in terminals],
        "open_alerts": NetworkAlert.objects.filter(resolved_at__isnull=True).count(),
        "open_incidents": NetworkIncident.objects.exclude(status="resolved").count(),
        "simulated": MetricSample.objects.filter(is_simulated=True).exists() and not hide_samples,
        "samples": samples,
        "real": Router.objects.filter(is_demo=False).count() + StarlinkTerminal.objects.filter(is_demo=False).count(),
    }
