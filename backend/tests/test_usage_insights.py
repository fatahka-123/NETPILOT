"""Heavy-user alert and busiest hours: read-only insights."""
from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone

from apps.network.models import UsageRecord
from apps.ops import usage_insights as ui
from apps.subscriptions.models import Subscription

from .conftest import login

pytestmark = pytest.mark.django_db
GB = 1_000_000_000


def _yday(hour=20):
    return (timezone.localtime() - timedelta(days=1)).replace(hour=hour, minute=0, second=0, microsecond=0)


def test_heavy_user_found_and_morning_alert_once(seeded):
    s = Subscription.objects.filter(package__category="internet", status="active").exclude(pppoe=None).first()
    UsageRecord.objects.filter(subscription=s).delete()
    for d in range(1, 15):  # usual: 2 GB a day for the 14 days before
        t = _yday() - timedelta(days=d)
        UsageRecord.objects.create(subscription=s, period_start=t, period_end=t + timedelta(hours=1), bytes_in=2 * GB, bytes_out=0)
    t = _yday()
    UsageRecord.objects.create(subscription=s, period_start=t, period_end=t + timedelta(hours=1), bytes_in=45 * GB, bytes_out=5 * GB)
    exp, plan = s.expires_at, s.package_id
    d = ui.heavy_users(min_gb=20)
    row = next(r for r in d["results"] if r["customer_id"] == s.customer_id)
    assert row["total"] == 50 * GB and row["times"] == 25.0
    morning = timezone.localtime().replace(hour=8, minute=0)
    with mock.patch("apps.core.alerts.notify_owner") as phone:
        assert ui.alert_heavy_users(now=morning) >= 1
        assert ui.alert_heavy_users(now=morning) == "already sent"
        assert phone.called
    assert ui.alert_heavy_users(now=morning.replace(hour=5)) == "before 7 a.m."
    s.refresh_from_db()
    assert (s.expires_at, s.package_id) == (exp, plan)  # nothing changed for the customer
    api = login("owner@demo.netpilot.co.ke").get("/api/v1/ops/reports/heavy-users/", {"day": d["day"], "min_gb": 20}).json()
    assert any(r["customer_id"] == s.customer_id for r in api["results"])


def test_normal_use_is_not_flagged(seeded):
    s = Subscription.objects.filter(package__category="internet", status="active").exclude(pppoe=None).first()
    UsageRecord.objects.filter(subscription=s).delete()
    for d in range(1, 16):
        t = _yday() - timedelta(days=d - 1)
        UsageRecord.objects.create(subscription=s, period_start=t, period_end=t + timedelta(hours=1), bytes_in=25 * GB, bytes_out=0)
    assert not any(r["customer_id"] == s.customer_id for r in ui.heavy_users(min_gb=20)["results"])  # big but usual


def test_busy_hours(seeded):
    s = Subscription.objects.filter(package__category="internet").exclude(pppoe=None).first()
    UsageRecord.objects.all().delete()
    t = _yday(21)
    UsageRecord.objects.create(subscription=s, period_start=t, period_end=t + timedelta(minutes=5), bytes_in=7 * GB, bytes_out=0)
    d = login("owner@demo.netpilot.co.ke").get("/api/v1/ops/reports/busy-hours/", {"days": 7}).json()
    assert len(d["hours"]) == 24 and d["peak"] == "21:00" and d["hours"][21]["avg_bytes"] == 1 * GB
    assert login("tech@demo.netpilot.co.ke").get("/api/v1/ops/reports/busy-hours/").status_code == 200
    assert login("customer@demo.netpilot.co.ke").get("/api/v1/ops/reports/busy-hours/").status_code == 403
