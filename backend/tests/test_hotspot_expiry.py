"""Hotspot customers are disconnected when their time is up — on router-API and RADIUS venues, with retries."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.hotspot import services
from apps.hotspot.models import HotspotLocation, HotspotSession, Voucher
from apps.network import mikrotik, radius

pytestmark = pytest.mark.django_db


@pytest.fixture
def router_calls(monkeypatch):
    calls = []
    state = {"fail": False}

    def fake(router, method, *args, **kwargs):
        if state["fail"] and method == "remove_hotspot_user":
            raise ConnectionError("router offline")
        calls.append((method, args))
        return {}

    monkeypatch.setattr(mikrotik, "call", fake)
    return calls, state


def _online_customer(minutes_ago=61, method="api"):
    loc = HotspotLocation.objects.get(slug="kitengela-mall")
    loc.router.provisioning_method = method
    loc.router.save(update_fields=["provisioning_method"])
    product = loc.packages.get(code="wifi-1hr")
    v = Voucher.objects.create(code=Voucher.new_code(), password="abc123", product=product, location=loc, status="sold")
    services.voucher_login(v.code, loc, mac="AA:BB:CC:00:00:01")
    v.refresh_from_db()
    past = timezone.now() - timedelta(minutes=minutes_ago)
    Voucher.objects.filter(pk=v.pk).update(first_used_at=past, expires_at=past + timedelta(minutes=60))
    HotspotSession.objects.filter(voucher=v).update(expires_at=past + timedelta(minutes=60))
    return v, loc


def test_time_up_disconnects_on_router(seeded, router_calls):
    calls, _ = router_calls
    v, _ = _online_customer()
    assert ("upsert_hotspot_user", (v.code, "abc123", v.product.internet.profile_name, "01:00:00", f"NetPilot voucher {v.code}")) in calls
    services.expire_sessions()
    assert ("remove_hotspot_user", (v.code,)) in calls
    v.refresh_from_db()
    assert v.status == "expired" and not HotspotSession.objects.filter(voucher=v, status="active").exists()


def test_customer_still_in_time_is_not_disconnected(seeded, router_calls):
    calls, _ = router_calls
    v, _ = _online_customer(minutes_ago=30)
    services.expire_sessions()
    assert ("remove_hotspot_user", (v.code,)) not in calls
    assert HotspotSession.objects.filter(voucher=v, status="active").exists()


def test_offline_router_is_retried_until_disconnected(seeded, router_calls):
    calls, state = router_calls
    v, _ = _online_customer()
    state["fail"] = True
    services.expire_sessions()
    assert HotspotSession.objects.filter(voucher=v, status="active").exists()  # kept open so it's retried
    state["fail"] = False
    services.expire_sessions()
    assert ("remove_hotspot_user", (v.code,)) in calls
    assert not HotspotSession.objects.filter(voucher=v, status="active").exists()


def test_radius_venue_deletes_the_login(seeded, router_calls, monkeypatch):
    deleted = []
    monkeypatch.setattr(radius, "upsert_user", lambda *a, **k: None)
    monkeypatch.setattr(radius, "delete_user", lambda u: deleted.append(u))
    v, _ = _online_customer(method="radius")
    services.expire_sessions()
    assert deleted == [v.code]  # can't sign in again after the time is up
    v.refresh_from_db()
    assert v.status == "expired"


def test_radius_reconnect_gets_only_the_time_left(seeded, router_calls, monkeypatch):
    timeouts = []
    monkeypatch.setattr(radius, "upsert_user", lambda *a, **k: timeouts.append(k["session_timeout"]))
    v, loc = _online_customer(minutes_ago=50, method="radius")  # first login 50 minutes ago on a 1-hour voucher
    services.voucher_login(v.code, loc, mac="AA:BB:CC:00:00:01")  # reconnects
    assert 540 <= timeouts[-1] <= 600  # about 10 minutes left, not a fresh hour
