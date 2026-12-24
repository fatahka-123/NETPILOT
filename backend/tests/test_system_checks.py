"""System-wide checks from the end-to-end review: roles reach what their menus show, RADIUS silence is noticed,
duplicate router names are refused."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.core.models import SecurityAlert
from apps.network import radius_server
from apps.network.models import Router

from .conftest import login

pytestmark = pytest.mark.django_db


def test_menu_pages_reachable_for_finance(seeded):
    fin = login("finance@demo.netpilot.co.ke")
    r = fin.get("/api/v1/network/router-choices/")
    assert r.status_code == 200 and r.json()["results"] and set(r.json()["results"][0]) == {"id", "name", "role", "status", "sample"}
    assert fin.get("/api/v1/network/routers/").status_code == 403  # full router details stay with network staff
    assert fin.get("/api/v1/coverage/inventory/").status_code == 200
    assert fin.post("/api/v1/coverage/inventory/", {"sku": "ONU-1", "name": "ONU", "category": "onu"}, format="json").status_code in (201, 400)
    assert fin.get("/api/v1/ops/routers/0/app-bundles/").status_code == 200
    for who in ("support", "tech", "noc", "ops"):
        assert login(f"{who}@demo.netpilot.co.ke").get("/api/v1/network/router-choices/").status_code == 200
    assert login("customer@demo.netpilot.co.ke").get("/api/v1/network/router-choices/").status_code == 403


def test_duplicate_router_name_refused(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    r = Router.objects.first()
    other = Router.objects.exclude(pk=r.pk).first()
    res = owner.patch(f"/api/v1/network/routers/{other.pk}/", {"name": r.name.lower()}, format="json")
    assert res.status_code == 400 and "already called" in str(res.json())
    assert owner.patch(f"/api/v1/network/routers/{r.pk}/", {"name": r.name}, format="json").status_code == 200  # own name is fine


def test_radius_silence_raises_and_clears_alert(seeded):
    from apps.core.operations import watch

    row = radius_server.config_row(create=True)
    row.config = {"public_ip": "203.0.113.7", "heartbeat_at": (timezone.now() - timedelta(minutes=30)).isoformat()}
    row.save()
    watch()
    a = SecurityAlert.objects.get(code="ops.radius_silent", acknowledged_at__isnull=True)
    assert "203.0.113.7" in a.title
    row.config = {**row.config, "heartbeat_at": timezone.now().isoformat(), "health": {"freeradius": False, "postgres": True, "wireguard": True}}
    row.save()
    watch()
    a.refresh_from_db()
    assert a.acknowledged_at is not None  # back online: closed automatically
    assert SecurityAlert.objects.filter(code="ops.radius_unhealthy", acknowledged_at__isnull=True).exists()
