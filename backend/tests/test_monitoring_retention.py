"""Router availability counts from the router's first reading; old per-minute readings are cleaned up."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.network import monitoring
from apps.network.models import MetricSample, Router

pytestmark = pytest.mark.django_db


def _readings(router, minutes, start_ago_minutes=0):
    now = timezone.now()
    MetricSample.objects.bulk_create(
        [MetricSample(source_type="router", source_id=router.pk, metric="cpu", value=10,
                      recorded_at=now - timedelta(minutes=start_ago_minutes + i)) for i in range(minutes)])


def test_new_router_that_never_went_down_is_about_100_percent(seeded):
    router = Router.objects.first()
    MetricSample.objects.filter(source_type="router", source_id=router.pk).delete()
    _readings(router, 2 * 24 * 60)  # two days, one reading a minute
    assert monitoring.availability("router", router.pk) >= 99


def test_router_down_half_the_time_is_about_50_percent(seeded):
    router = Router.objects.first()
    MetricSample.objects.filter(source_type="router", source_id=router.pk).delete()
    now = timezone.now()
    MetricSample.objects.bulk_create(  # answered every other minute for a day
        [MetricSample(source_type="router", source_id=router.pk, metric="cpu", value=10, recorded_at=now - timedelta(minutes=i))
         for i in range(0, 24 * 60, 2)])
    assert 45 <= monitoring.availability("router", router.pk) <= 55


def test_no_readings_means_unknown(seeded):
    router = Router.objects.first()
    MetricSample.objects.filter(source_type="router", source_id=router.pk).delete()
    assert monitoring.availability("router", router.pk) is None


def test_readings_older_than_35_days_are_deleted(seeded):
    router = Router.objects.first()
    MetricSample.objects.all().delete()
    _readings(router, 30, start_ago_minutes=40 * 24 * 60)  # 40 days old
    _readings(router, 30)  # recent
    assert monitoring.prune_samples(batch=7) == 30
    assert MetricSample.objects.count() == 30


def test_integration_logs_older_than_30_days_are_deleted(seeded):
    from apps.core.integrations import prune_logs
    from apps.core.models import IntegrationLog

    IntegrationLog.objects.all().delete()
    old = [IntegrationLog.objects.create(kind="mikrotik", action="active_ppp") for _ in range(4)]
    IntegrationLog.objects.filter(pk__in=[o.pk for o in old]).update(created_at=timezone.now() - timedelta(days=31))
    IntegrationLog.objects.create(kind="mikrotik", action="active_ppp")
    assert prune_logs(batch=3) == 4 and IntegrationLog.objects.count() == 1


def test_hourly_job_runs_the_cleanups(seeded):
    from apps.core.tasks import ops_hourly

    out = ops_hourly()
    assert "old_readings_removed" in out and "old_integration_logs_removed" in out
