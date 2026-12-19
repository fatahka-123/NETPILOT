"""NOC alert rules are checked when routers and Starlink report."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.network.models import AlertRule, MetricSample, NetworkAlert, Router, StarlinkTerminal
from apps.network.monitoring import apply_alert_rules, ingest_starlink

from .conftest import login

pytestmark = pytest.mark.django_db


def _samples(source, pk, metric, values):
    now = timezone.now()
    for i, v in enumerate(values):
        MetricSample.objects.create(source_type=source, source_id=pk, metric=metric, value=v, recorded_at=now - timedelta(minutes=i))


def test_cpu_rule_uses_the_average_over_its_window(seeded):
    AlertRule.objects.all().delete()
    r = Router.objects.first()
    r.cpu_alert_percent = 100
    AlertRule.objects.create(name="Busy CPU", metric="cpu", threshold=70, window_minutes=5, severity="critical")
    MetricSample.objects.filter(source_type="router", source_id=r.pk).delete()
    _samples("router", r.pk, "cpu", [95, 20, 20, 20])  # one spike: average 38.75 → no alert
    apply_alert_rules("router", r, r.name, timezone.now(), builtin={"cpu": (False, "", "warning", 0)})
    assert not NetworkAlert.objects.filter(router=r, kind="cpu", resolved_at__isnull=True).exists()
    MetricSample.objects.filter(source_type="router", source_id=r.pk).delete()
    _samples("router", r.pk, "cpu", [90, 90, 60, 90])  # average 82.5 → alert
    apply_alert_rules("router", r, r.name, timezone.now(), builtin={"cpu": (False, "", "warning", 0)})
    a = NetworkAlert.objects.get(router=r, kind="cpu", resolved_at__isnull=True)
    assert a.severity == "critical" and "Busy CPU" in a.message


def test_alert_closes_when_back_under_and_roles_are_notified(seeded):
    from apps.accounts.models import User
    from apps.notifications.models import Notification

    AlertRule.objects.all().delete()
    t = StarlinkTerminal.objects.first()
    AlertRule.objects.create(name="Slow sky", metric="latency", threshold=100, window_minutes=5, notify_roles=["isp_owner"])
    MetricSample.objects.filter(source_type="starlink", source_id=t.pk).delete()
    t.latency_alert_ms = 1000
    t.save()
    ingest_starlink(t, {"latency_ms": 150, "packet_loss_percent": 0, "state": "CONNECTED"})
    assert NetworkAlert.objects.filter(terminal=t, kind="latency", resolved_at__isnull=True).exists()
    owner = User.objects.get(email="owner@demo.netpilot.co.ke")
    assert Notification.objects.filter(user=owner, code="network_alert").exists()
    MetricSample.objects.filter(source_type="starlink", source_id=t.pk).delete()
    ingest_starlink(t, {"latency_ms": 40, "packet_loss_percent": 0, "state": "CONNECTED"})
    assert not NetworkAlert.objects.filter(terminal=t, kind="latency", resolved_at__isnull=True).exists()


def test_rule_form_refuses_metrics_that_arent_checked(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    r = owner.post("/api/v1/network/alert-rules/", {"name": "x", "metric": "suspicious", "threshold": 1}, format="json")
    assert r.status_code == 400
    r = owner.post("/api/v1/network/alert-rules/", {"name": "x", "metric": "memory", "threshold": 90, "notify_roles": ["nobody"]}, format="json")
    assert r.status_code == 400
    r = owner.post("/api/v1/network/alert-rules/", {"name": "x", "metric": "memory", "threshold": 90, "notify_roles": ["isp_owner"]}, format="json")
    assert r.status_code == 201
