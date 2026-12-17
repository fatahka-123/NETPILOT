"""Hotspot sign-in page tabs: speeds never shown, Reconnect, Move my plan here, My TVs and Loyalty (phone confirmed by SMS)."""
import pytest
from rest_framework.test import APIClient

from apps.hotspot.models import HotspotSession

from .conftest import guest_token
from .test_hotspot_reuse import _sold, _venue

pytestmark = pytest.mark.django_db
PHONE = "254711000999"


def test_portal_never_sends_download_or_upload_speeds(seeded):
    loc = _venue()
    r = APIClient().get(f"/api/v1/hotspot/portal/{loc.slug}/")
    assert r.status_code == 200
    body = r.content.decode().lower()
    assert "mbps" not in body and "download" not in body and "upload" not in body
    assert r.json()["packages"] and "internet" not in r.json()["packages"][0]
    assert "enabled" in r.json()["loyalty"]


def test_me_needs_a_confirmed_phone_and_lists_only_its_plans(seeded):
    loc = _venue()
    v = _sold(loc)
    c = APIClient()
    assert c.post("/api/v1/hotspot/portal/me/", {"location": loc.slug}, format="json").status_code == 403
    r = c.post("/api/v1/hotspot/portal/me/", {"location": loc.slug, "guest_token": guest_token(PHONE)}, format="json")
    assert r.status_code == 200 and [p["id"] for p in r.json()["plans"]] == [v.id]
    other = c.post("/api/v1/hotspot/portal/me/", {"location": loc.slug, "guest_token": guest_token("0722000333")}, format="json")
    assert other.json()["plans"] == []
    assert "code" not in str(r.json()["plans"][0].keys())  # the code itself is never listed


def test_reconnect_signs_this_device_in_with_the_paid_plan(seeded):
    loc = _venue()
    v = _sold(loc)
    r = APIClient().post("/api/v1/hotspot/portal/use-plan/", {"location": loc.slug, "guest_token": guest_token(PHONE),
                                                               "mac": "AA:00:00:00:00:11"}, format="json")
    assert r.status_code == 200, r.content
    assert r.json()["username"] == v.code
    assert HotspotSession.objects.filter(voucher=v, mac_address="AA:00:00:00:00:11", status="active").exists()


def test_reconnect_without_a_plan_explains(seeded):
    loc = _venue()
    r = APIClient().post("/api/v1/hotspot/portal/use-plan/", {"location": loc.slug, "guest_token": guest_token("0733000444")},
                         format="json")
    assert r.status_code == 400 and "No active plan" in str(r.json())


def test_move_plan_signs_the_old_device_out_when_full(seeded):
    loc = _venue()
    v = _sold(loc)
    pkg = v.product.internet
    pkg.max_devices = 1
    pkg.save(update_fields=["max_devices"])
    c, tok = APIClient(), guest_token(PHONE)
    assert c.post("/api/v1/hotspot/portal/use-plan/", {"location": loc.slug, "guest_token": tok, "mac": "AA:00:00:00:00:21"},
                  format="json").status_code == 200
    # A second device without "move" is refused (device limit)
    assert c.post("/api/v1/hotspot/portal/use-plan/", {"location": loc.slug, "guest_token": tok, "mac": "AA:00:00:00:00:22"},
                  format="json").status_code == 400
    r = c.post("/api/v1/hotspot/portal/use-plan/", {"location": loc.slug, "guest_token": tok, "mac": "AA:00:00:00:00:22",
                                                     "move": True}, format="json")
    assert r.status_code == 200, r.content
    assert HotspotSession.objects.get(voucher=v, mac_address="AA:00:00:00:00:21").status == "terminated"
    assert HotspotSession.objects.filter(voucher=v, mac_address="AA:00:00:00:00:22", status="active").exists()


def test_move_plan_needs_the_device_on_the_wifi(seeded):
    loc = _venue()
    _sold(loc)
    r = APIClient().post("/api/v1/hotspot/portal/use-plan/", {"location": loc.slug, "guest_token": guest_token(PHONE),
                                                               "move": True}, format="json")
    assert r.status_code == 400 and "can't see this device" in str(r.json())


def test_mpesa_transaction_code_works_as_the_voucher(seeded):
    from apps.hotspot.models import HotspotPurchase
    from apps.payments.models import Payment

    loc = _venue()
    v = _sold(loc)
    p = HotspotPurchase.objects.create(location=loc, product=v.product, phone=PHONE, amount=v.product.price, status="paid",
                                       voucher=v)
    Payment.objects.create(amount=v.product.price, purpose="hotspot", phone=PHONE, status="completed",
                           mpesa_receipt="SLK4H7XQ2P", hotspot_purchase=p)
    c = APIClient()
    r = c.post("/api/v1/hotspot/portal/login/", {"location": loc.slug, "code": "slk4h7xq2p", "mac": "AA:00:00:00:00:31"},
               format="json")
    assert r.status_code == 200, r.content
    assert r.json()["username"] == v.code
    # A receipt that wasn't paid at this hotspot gets nothing
    assert c.post("/api/v1/hotspot/portal/login/", {"location": loc.slug, "code": "SXX0000000", "mac": "AA:00:00:00:00:32"},
                  format="json").status_code == 400
