"""Wi-Fi codes can't be reused, shared beyond their device limit, moved between venues or run past their time."""
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.hotspot import services
from apps.hotspot.models import HotspotLocation, HotspotSession, Voucher
from apps.network import mikrotik

from .conftest import login

pytestmark = pytest.mark.django_db


def _venue(slug="kitengela-mall"):
    loc = HotspotLocation.objects.select_related("router").get(slug=slug)
    if not loc.router:
        pytest.skip("demo venue has no router")
    loc.router.provisioning_method = "api"  # the demo router simulator stands in for a real MikroTik
    loc.router.save(update_fields=["provisioning_method"])
    return loc


def _sold(loc, minutes=None, **kw):
    v = Voucher.objects.create(code=Voucher.new_code(), password="abc123", product=loc.packages.order_by("price").first(),
                               location=loc, status="sold", phone="254711000999",
                               valid_until=timezone.now() + timedelta(days=7), **kw)
    services.provision_voucher(v, loc)
    return v


def test_code_typed_straight_into_the_router_still_starts_the_clock(seeded):
    loc = _venue()
    v = _sold(loc)
    mikrotik.call(loc.router, "simulate_hotspot_login", v.code, "AA:00:00:00:00:01")
    services.sync_usage()
    v.refresh_from_db()
    assert v.first_used_at and v.expires_at and v.status == "active"
    assert v.expires_at - v.first_used_at == timedelta(minutes=v.product.service_minutes)
    assert HotspotSession.objects.filter(voucher=v, status="active", mac_address="AA:00:00:00:00:01").exists()


def test_extra_devices_on_one_code_are_signed_out(seeded):
    loc = _venue()
    v = _sold(loc)
    pkg = v.product.internet
    pkg.max_devices = 1
    pkg.save(update_fields=["max_devices"])
    for mac in ("AA:00:00:00:00:01", "AA:00:00:00:00:02", "AA:00:00:00:00:03"):
        mikrotik.call(loc.router, "simulate_hotspot_login", v.code, mac)
    services.sync_usage()
    online = [a["mac"] for a in mikrotik.call(loc.router, "active_hotspot") if a["user"] == v.code]
    assert online == ["AA:00:00:00:00:01"]
    assert HotspotSession.objects.filter(voucher=v, status="active").count() == 1


def test_device_limit_also_applies_through_the_netpilot_page(seeded):
    loc = _venue()
    v = _sold(loc)
    c = APIClient()
    assert c.post("/api/v1/hotspot/portal/login/", {"location": loc.slug, "code": v.code, "mac": "AA:00:00:00:00:01"}, format="json").status_code == 200
    r = c.post("/api/v1/hotspot/portal/login/", {"location": loc.slug, "code": v.code, "mac": "AA:00:00:00:00:02"}, format="json")
    assert r.status_code == 400 and "Device limit" in str(r.json())


def test_time_does_not_restart_on_reconnect(seeded):
    loc = _venue()
    v = _sold(loc)
    c = APIClient()
    first = c.post("/api/v1/hotspot/portal/login/", {"location": loc.slug, "code": v.code, "mac": "AA:00:00:00:00:01"}, format="json").json()
    Voucher.objects.filter(pk=v.pk).update(first_used_at=timezone.now() - timedelta(minutes=50),
                                           expires_at=timezone.now() + timedelta(minutes=10))
    again = c.post("/api/v1/hotspot/portal/login/", {"location": loc.slug, "code": v.code, "mac": "AA:00:00:00:00:01"}, format="json").json()
    assert again["remaining_seconds"] <= 600 < first["remaining_seconds"]


def test_used_up_code_still_on_the_router_is_removed(seeded):
    loc = _venue()
    v = _sold(loc)
    Voucher.objects.filter(pk=v.pk).update(status="active", first_used_at=timezone.now() - timedelta(hours=2),
                                           expires_at=timezone.now() - timedelta(minutes=5))
    services.expire_sessions()
    v.refresh_from_db()
    assert v.status == "expired"
    assert v.code not in mikrotik.client_for(loc.router)._state()["hotspot_users"]


def test_never_used_code_past_its_date_is_removed(seeded):
    loc = _venue()
    v = _sold(loc)
    Voucher.objects.filter(pk=v.pk).update(valid_until=timezone.now() - timedelta(minutes=1))
    services.expire_sessions()
    v.refresh_from_db()
    assert v.status == "expired"
    assert v.code not in mikrotik.client_for(loc.router)._state()["hotspot_users"]


def test_expired_code_signed_in_on_router_is_kicked(seeded):
    loc = _venue()
    v = _sold(loc)
    Voucher.objects.filter(pk=v.pk).update(status="expired", first_used_at=timezone.now() - timedelta(hours=2),
                                           expires_at=timezone.now() - timedelta(hours=1))
    mikrotik.call(loc.router, "simulate_hotspot_login", v.code, "AA:00:00:00:00:09")
    services.sync_usage()
    assert not [a for a in mikrotik.call(loc.router, "active_hotspot") if a["user"] == v.code]


def test_code_from_another_venue_is_refused(seeded):
    loc = _venue()
    other = HotspotLocation.objects.exclude(pk=loc.pk).exclude(router=None).exclude(router=loc.router).first()
    if not other:
        pytest.skip("only one venue router in demo data")
    v = _sold(other)
    r = APIClient().post("/api/v1/hotspot/portal/login/", {"location": loc.slug, "code": v.code}, format="json")
    assert r.status_code == 400


def test_data_bundle_used_up_ends_the_code_for_every_device(seeded):
    loc = _venue()
    v = _sold(loc)
    now = timezone.now()
    s1 = HotspotSession.objects.create(voucher=v, location=loc, mac_address="AA:1", started_at=now, expires_at=now + timedelta(hours=1))
    HotspotSession.objects.create(voucher=v, location=loc, mac_address="AA:2", started_at=now, expires_at=now + timedelta(hours=1))
    services.end_session(s1, "data_cap")
    v.refresh_from_db()
    assert v.status == "expired" and not v.sessions.filter(status="active").exists()


def test_radius_logins_carry_device_limit_and_venue_lock(seeded, settings):
    from apps.network import radius

    acct = radius.upsert_user("TESTCODE", "pw", "hs-1h", "2M/2M", service="hotspot", simultaneous_use=2,
                              nas_identifier="netpilot-kitengela-mall")
    assert acct.attributes["check:Simultaneous-Use"] == 2
    assert acct.attributes["check:NAS-Identifier"] == "netpilot-kitengela-mall"
    home = radius.upsert_user("pppoe-user", "pw", "home-10", "10M/10M")
    assert home.attributes["check:Simultaneous-Use"] == 1  # a home account can't be shared from several places


def test_router_script_gives_no_free_browsing(seeded):
    loc = HotspotLocation.objects.get(slug="kitengela-mall")
    text = login("owner@demo.netpilot.co.ke").get(f"/api/v1/hotspot/admin/locations/{loc.id}/router-script/").content.decode()
    garden = [line for line in text.splitlines() if "walled-garden" in line]
    assert garden and not any("*." in line for line in garden)
    assert "mac-cookie" not in text


def test_customer_wifi_codes_page_works(seeded):
    assert login("customer@demo.netpilot.co.ke").get("/api/v1/hotspot/me/").status_code == 200


def test_device_locked_code_cant_be_handed_to_another_phone_later(seeded):
    """Phone A uses the code, goes offline; phone B types the same code into the router's own sign-in page."""
    loc = _venue()
    v = _sold(loc)
    pkg = v.product.internet
    pkg.max_devices = 1
    pkg.save(update_fields=["max_devices"])
    mikrotik.call(loc.router, "simulate_hotspot_login", v.code, "AA:00:00:00:00:01")
    services.sync_usage()
    mikrotik.call(loc.router, "kick_hotspot_device", "AA:00:00:00:00:01")  # phone A leaves the Wi-Fi
    mikrotik.call(loc.router, "simulate_hotspot_login", v.code, "AA:00:00:00:00:02")
    services.sync_usage()
    online = [a["mac"] for a in mikrotik.call(loc.router, "active_hotspot") if a["user"] == v.code]
    assert online == []  # phone B was signed out: the code belongs to phone A until it ends
    assert set(HotspotSession.objects.filter(voucher=v, status="active").values_list("mac_address", flat=True)) == {"AA:00:00:00:00:01"}
