"""Prometheus exposition endpoint for operational gauges (scraped by the bundled Prometheus/Grafana).

Protected by a bearer token (METRICS_TOKEN). Values are read from the database; simulated network data is
reported with simulated="true" labels so dashboards never present demo metrics as real.
"""
import hmac

from django.conf import settings
from django.db.models import Count
from django.http import HttpResponse
from django.utils import timezone


def _line(name, value, labels=None):
    lab = "" if not labels else "{" + ",".join(f'{k}="{v}"' for k, v in labels.items()) + "}"
    return f"{name}{lab} {value}"


def metrics(request):
    token = getattr(settings, "METRICS_TOKEN", "")
    given = request.META.get("HTTP_AUTHORIZATION", "").removeprefix("Bearer ").strip()
    if not token or not hmac.compare_digest(token, given):
        return HttpResponse("unauthorized\n", status=401, content_type="text/plain")
    from apps.network.models import NetworkAlert, Router, StarlinkTerminal
    from apps.payments.models import Payment
    from apps.subscriptions.models import Subscription
    from apps.support.models import Ticket

    out = ["# HELP netpilot_subscriptions Subscriptions by status", "# TYPE netpilot_subscriptions gauge"]
    out += [_line("netpilot_subscriptions", r["n"], {"status": r["status"]}) for r in Subscription.objects.values("status").annotate(n=Count("id"))]
    out += ["# HELP netpilot_routers Routers by status", "# TYPE netpilot_routers gauge"]
    out += [_line("netpilot_routers", r["n"], {"status": r["status"]}) for r in Router.objects.values("status").annotate(n=Count("id"))]
    out += ["# HELP netpilot_open_alerts Unresolved network alerts", "# TYPE netpilot_open_alerts gauge"]
    out += [_line("netpilot_open_alerts", r["n"], {"severity": r["severity"]})
            for r in NetworkAlert.objects.filter(resolved_at__isnull=True).values("severity").annotate(n=Count("id"))]
    out += ["# HELP netpilot_starlink_latency_ms Latest Starlink latency", "# TYPE netpilot_starlink_latency_ms gauge"]
    for t in StarlinkTerminal.objects.all():
        m = t.latest_metrics or {}
        if m.get("latency_ms") is not None:
            out.append(_line("netpilot_starlink_latency_ms", m["latency_ms"], {"terminal": t.name, "simulated": str(bool(m.get("simulated"))).lower()}))
    since = timezone.now() - timezone.timedelta(hours=24)
    out += ["# HELP netpilot_payments_24h Payments in the last 24h by status", "# TYPE netpilot_payments_24h gauge"]
    out += [_line("netpilot_payments_24h", r["n"], {"status": r["status"]})
            for r in Payment.objects.filter(created_at__gte=since).values("status").annotate(n=Count("id"))]
    out += ["# HELP netpilot_open_tickets Open support tickets", "# TYPE netpilot_open_tickets gauge",
            _line("netpilot_open_tickets", Ticket.objects.exclude(status__in=["resolved", "closed"]).count())]
    return HttpResponse("\n".join(out) + "\n", content_type="text/plain; version=0.0.4")
