"""/health/?full=1 is what the outside outage monitor checks: database, web front end and background jobs."""
from datetime import timedelta
from unittest import mock

import pytest
from django.test import Client
from django.utils import timezone

from apps.core.models import SystemSetting
from apps.core.operations import heartbeat

pytestmark = pytest.mark.django_db


def _web_up():
    return mock.patch("socket.create_connection", return_value=mock.MagicMock())


def test_all_working_is_200():
    heartbeat()
    with _web_up():
        r = Client().get("/health/?full=1")
    assert r.status_code == 200 and r.json()["background_jobs"] == "ok"


def test_background_jobs_stopped_is_503():
    SystemSetting.objects.update_or_create(key="scheduler.heartbeat", defaults={
        "value": (timezone.now() - timedelta(minutes=12)).isoformat(), "category": "general"})
    with _web_up():
        r = Client().get("/health/?full=1")
    assert r.status_code == 503 and r.json()["background_jobs"] == "stopped"


def test_never_started_is_503():
    SystemSetting.objects.filter(key="scheduler.heartbeat").delete()
    with _web_up():
        assert Client().get("/health/?full=1").status_code == 503


def test_web_front_end_down_is_503():
    heartbeat()
    with mock.patch("socket.create_connection", side_effect=OSError):
        r = Client().get("/health/?full=1")
    assert r.status_code == 503 and r.json()["web"] == "error"


def test_platform_check_unchanged_and_reveals_nothing_private():
    r = Client().get("/health/")
    assert r.status_code == 200 and set(r.json()) == {"status", "database"}


def test_watchdog_installer_is_served():
    r = Client().get("/api/v1/network/radius-server/watchdog.sh")
    body = r.content.decode()
    assert r.status_code == 200 and "netpilot-watchdog.timer" in body and "health/?full=1" in body
