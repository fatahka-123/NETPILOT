"""Hotspot: no free Wi-Fi from staff, shared free time, overstaying, borrowed phone numbers or router tricks."""
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import SecurityAlert
from apps.core.operations import audit_hotspot_routers
from apps.hotspot import services
from apps.hotspot.models import HotspotLocation, Voucher, VoucherBatch
from apps.network import mikrotik

from .conftest import guest_token, login
from .test_hotspot_reuse import _sold, _venue

pytestmark = pytest.mark.django_db


def _batch(client, loc):
    product = loc.packages.order_by("price").first()
    r = client.post("/api/v1/hotspot/voucher-batches/", {"product": product.pk, "quantity": 3, "location": loc.pk}, format="json")
    assert r.status_code == 201, r.content
    return VoucherBatch.objects.get(pk=r.json()["id"])


def test_printed_codes_need_release_by_someone_else_before_they_work(seeded):
    loc = _venue()
    ops = login("ops@demo.netpilot.co.ke")
    batch = _batch(ops, loc)
    assert batch.approved_at is None
    code = batch.vouchers.first().code
    with pytest.raises(Exception) as e:
        services.voucher_login(code, loc, "AA:BB:CC:00:00:01")
    assert "released" in str(e.value)
    # The person who made them can't release them; support can't either
    assert ops.post(f"/api/v1/hotspot/voucher-batches/{batch.pk}/release/").status_code == 403
    assert login("support@demo.netpilot.co.ke").post(f"/api/v1/hotspot/voucher-batches/{batch.pk}/release/").status_code == 403
    fin = login("finance@demo.netpilot.co.ke")
    assert any(b["id"] == batch.pk and not b["released"] for b in fin.get("/api/v1/hotspot/voucher-batches/").json()["results"])
    assert fin.get(f"/api/v1/hotspot/voucher-batches/{batch.pk}/export/").status_code == 403  # finance never sees codes
    r = fin.post(f"/api/v1/hotspot/voucher-batches/{batch.pk}/release/")
    assert r.status_code == 200 and r.json()["released"]
    assert services.voucher_login(code, loc, "AA:BB:CC:00:00:01")["username"] == code


def test_owner_batches_work_at_once(seeded):
    loc = _venue()
    batch = _batch(login("owner@demo.netpilot.co.ke"), loc)
    assert batch.approved_at is not None


def test_free_guest_time_is_for_one_device_only(seeded):
    loc = _venue()
    loc.free_minutes = 15
    loc.save(update_fields=["free_minutes"])
    pkg = loc.packages.order_by("price").first().internet
    pkg.max_devices = 3  # the paid package may be shared; free time may not
    pkg.save(update_fields=["max_devices"])
    r = APIClient().post("/api/v1/hotspot/portal/free/", {"location": loc.slug, "guest_token": guest_token("0712000111"),
                                                          "mac": "AA:BB:CC:00:00:01"}, format="json")
    assert r.status_code == 200, r.content
    code = r.json()["username"]
    users = mikrotik.client_for(loc.router)._state()["hotspot_users"]
    assert users[code]["profile"].endswith("-1dev")
    with pytest.raises(Exception) as e:
        services.voucher_login(code, loc, "AA:BB:CC:00:00:02")  # a friend's phone with the same free code
    assert "Device limit" in str(e.value)


def test_radius_codes_can_never_outlive_their_time(seeded, monkeypatch):
    from apps.network import radius

    loc = _venue()
    loc.router.provisioning_method = "radius"
    loc.router.save(update_fields=["provisioning_method"])
    seen = []
    monkeypatch.setattr(radius, "upsert_user", lambda *a, **k: seen.append(k))
    v = _sold(loc)
    assert seen[-1]["access_until"] == v.valid_until + timedelta(minutes=v.product.service_minutes)  # not started yet
    services.voucher_login(v.code, loc, "AA:BB:CC:00:00:09")
    v.refresh_from_db()
    assert seen[-1]["access_until"] == v.expires_at  # started: RADIUS refuses and cuts off at the exact end


def test_codes_are_not_shown_for_a_phone_number_nobody_confirmed(seeded):
    from apps.accounts.models import User

    loc = _venue()
    v = _sold(loc)  # bought by 254711000999
    u = User.objects.get(email="customer@demo.netpilot.co.ke")
    u.phone, u.phone_verified = "254711000999", False
    u.save(update_fields=["phone", "phone_verified"])
    c = login("customer@demo.netpilot.co.ke")
    assert v.code not in [x["code"] for x in c.get("/api/v1/hotspot/me/").json()]
    u.phone_verified = True
    u.save(update_fields=["phone_verified"])
    assert v.code in [x["code"] for x in c.get("/api/v1/hotspot/me/").json()]


def test_router_tricks_are_caught(seeded):
    loc = _venue()
    client = mikrotik.client_for(loc.router)
    st = client._state()
    st["hotspot_bypassed"] = [{"mac": "11:22:33:44:55:66", "address": "10.5.50.9", "comment": "boss friend"}]
    st["hotspot_local_users"] = ["freebie"]
    client._save(st)
    client.upsert_hotspot_user("freebie", "x", "default")
    client.simulate_hotspot_login("freebie", "77:88:99:AA:BB:CC")
    out = audit_hotspot_routers()
    assert out["bypassed"] == 1 and out["kicked"] >= 1
    alert = SecurityAlert.objects.get(code="ops.wifi_bypassed", acknowledged_at__isnull=True)
    assert "11:22:33:44:55:66" in alert.detail
    assert "freebie" not in client._state()["hotspot_users"]
    assert not [a for a in client._state().get("hotspot_active", []) if a["user"] == "freebie"]
    # The venue's own till, once listed by the owner, is fine — and the alert closes itself
    loc.allowed_free_devices = "11-22-33-44-55-66  (till)"
    loc.save(update_fields=["allowed_free_devices"])
    st = client._state()
    st["hotspot_local_users"] = []
    client._save(st)
    assert audit_hotspot_routers()["bypassed"] == 0
    assert not SecurityAlert.objects.filter(code="ops.wifi_bypassed", acknowledged_at__isnull=True).exists()


def test_router_script_blocks_free_internet_tricks(seeded):
    loc = HotspotLocation.objects.get(slug="kitengela-mall")
    text = login("owner@demo.netpilot.co.ke").get(f"/api/v1/hotspot/admin/locations/{loc.id}/router-script/").content.decode()
    ip_garden = [line for line in text.splitlines() if "walled-garden ip add" in line]
    assert ip_garden and all("dst-port=80,443" in line for line in ip_garden)
    assert "np-unpaid" in text and "limit=20,40:packet" in text and "ipv6 firewall" in text


def test_expired_code_still_allowed_in_radius_is_blocked(seeded, settings, monkeypatch):
    from apps.core import operations
    from apps.network import radius

    loc = _venue()
    v = _sold(loc)
    Voucher.objects.filter(pk=v.pk).update(status="active", first_used_at=timezone.now() - timedelta(hours=3),
                                           expires_at=timezone.now() - timedelta(minutes=1))
    settings.RADIUS = {**settings.RADIUS, "DATABASE_URL": "postgres://x"}
    monkeypatch.setattr("apps.core.integrations.integration_mode", lambda kind: "live")
    monkeypatch.setattr(radius, "logins", lambda: {v.code: True})
    blocked = []
    monkeypatch.setattr(radius, "set_enabled", lambda name, on: blocked.append((name, on)))
    monkeypatch.setattr(operations, "_paid_for", lambda sub: True)
    assert operations.audit_paid_access()["dead_codes_blocked"] == 1 and blocked == [(v.code, False)]
