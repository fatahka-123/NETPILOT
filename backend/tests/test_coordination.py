"""Payments, Wi-Fi codes, routers/RADIUS, home plans and dashboards stay in step — including when a router is offline."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.exceptions import IntegrationError
from apps.hotspot import services as hs
from apps.hotspot.models import HotspotLocation, HotspotPurchase, Voucher
from apps.network import mikrotik, radius
from apps.network.models import Router
from apps.payments.models import Payment, Refund
from apps.payments.services import process_refund, simulate_demo_callback
from apps.subscriptions import services as subs
from apps.subscriptions.models import Subscription

from .conftest import guest_token, login

pytestmark = pytest.mark.django_db


def _venue(method="api"):
    loc = HotspotLocation.objects.select_related("router").get(slug="kitengela-mall")
    if not loc.router:
        pytest.skip("demo venue has no router")
    Router.objects.filter(pk=loc.router_id).update(provisioning_method=method)
    loc.router.refresh_from_db()
    return loc


def _buy(loc, phone="0711444001", pay=True):
    c = APIClient()
    r = c.post("/api/v1/hotspot/portal/purchase/", {"location": loc.slug, "package": loc.packages.order_by("price").first().id,
                                                     "phone": phone, "guest_token": guest_token(phone)}, format="json").json()
    p = Payment.objects.get(pk=r["payment_id"])
    if pay:
        simulate_demo_callback(p)
    return HotspotPurchase.objects.get(pk=r["purchase_id"]), Payment.objects.get(pk=p.pk), (c, r)


def _offline(monkeypatch):
    def down(*a, **k):
        raise IntegrationError("router unreachable", kind="mikrotik", retryable=True)
    monkeypatch.setattr(mikrotik, "call", down)
    monkeypatch.setattr(radius, "upsert_user", down)


# ------------------------------------------------------------------ payments ↔ Wi-Fi purchases
def test_cancelled_wifi_payment_closes_the_purchase(seeded):
    loc = _venue()
    p, pay, (c, r) = _buy(loc, pay=False)
    simulate_demo_callback(pay, success=False)
    p.refresh_from_db()
    assert p.status == "failed"
    st = c.get(f"/api/v1/hotspot/portal/purchase/{r['purchase_id']}/?token={r['token']}").json()
    assert st["status"] == "failed"


def test_timed_out_wifi_payment_is_closed_by_the_check(seeded):
    loc = _venue()
    p, pay, _ = _buy(loc, pay=False)
    Payment.objects.filter(pk=pay.pk).update(status="timeout")
    HotspotPurchase.objects.filter(pk=p.pk).update(created_at=timezone.now() - timedelta(minutes=10))
    hs.sync_usage()
    p.refresh_from_db()
    assert p.status == "failed"


# ------------------------------------------------------------------ Wi-Fi codes ↔ routers / RADIUS
def test_code_paid_while_router_offline_reaches_it_later(seeded, monkeypatch):
    loc = _venue()
    with monkeypatch.context() as m:
        _offline(m)
        p, pay, _ = _buy(loc)
    v = p.voucher
    assert p.status == "paid" and not v.provisioned                  # customer got the code, router didn't
    ov = login("owner@demo.netpilot.co.ke").get("/api/v1/hotspot/admin/overview/").json()
    assert ov["codes_waiting_for_router"] >= 1                         # admins can see it
    hs.sync_usage()                                                    # router back
    v.refresh_from_db()
    assert v.provisioned and v.code in mikrotik.client_for(loc.router)._state()["hotspot_users"]


def test_revoking_a_code_removes_the_radius_login(seeded):
    loc = _venue("radius")
    p, _, _ = _buy(loc)
    assert radius.RadiusAccount.objects.filter(username=p.voucher.code).exists()
    r = login("owner@demo.netpilot.co.ke").post(f"/api/v1/hotspot/vouchers/{p.voucher.id}/revoke/")
    assert r.status_code == 200
    assert not radius.RadiusAccount.objects.filter(username=p.voucher.code).exists()


def test_package_speed_edit_reaches_codes_already_sold(seeded):
    loc = _venue()
    p, _, _ = _buy(loc)
    pkg = p.product.internet
    pkg.download_mbps = Decimal(pkg.download_mbps) + 3
    pkg.save()
    hs.sync_usage()
    p.voucher.refresh_from_db()
    assert p.voucher.applied_rate == pkg.rate_limit()


def test_moving_a_venue_to_another_router_resends_its_codes(seeded):
    loc = _venue()
    p, _, _ = _buy(loc)
    new = Router.objects.create(name="Spare", host="10.9.9.9", role="hotspot", provisioning_method="api")
    loc.router = new
    loc.save()
    p.voucher.refresh_from_db()
    assert not p.voucher.provisioned
    hs.sync_usage()
    assert p.voucher.code in mikrotik.client_for(new)._state()["hotspot_users"]


def test_renamed_router_updates_the_venue_lock(seeded):
    loc = _venue("radius")
    p, _, _ = _buy(loc)
    router = loc.router
    router.identity = "netpilot-renamed"
    router.save()
    hs.sync_usage()
    acct = radius.RadiusAccount.objects.get(username=p.voucher.code)
    assert acct.attributes["check:NAS-Identifier"] == "netpilot-renamed"


# ------------------------------------------------------------------ refunds take back the service
def test_full_refund_takes_back_the_wifi_code(seeded):
    loc = _venue()
    p, pay, _ = _buy(loc)
    owner = login("owner@demo.netpilot.co.ke")
    before = Decimal(owner.get("/api/v1/hotspot/admin/overview/").json()["revenue_today"])
    process_refund(Refund.objects.create(payment=pay, amount=pay.amount, reason="test", method="manual"))
    p.refresh_from_db()
    p.voucher.refresh_from_db()
    assert p.status == "refunded" and p.voucher.status == "revoked"
    assert p.voucher.code not in mikrotik.client_for(loc.router)._state()["hotspot_users"]
    after = Decimal(owner.get("/api/v1/hotspot/admin/overview/").json()["revenue_today"])
    assert after == before - pay.amount


def test_full_refund_takes_back_home_time(seeded):
    sub = Subscription.objects.filter(customer__user__email="customer@demo.netpilot.co.ke", package__category="internet").first()
    Subscription.objects.filter(pk=sub.pk).update(status="active", expires_at=timezone.now() + timedelta(days=2))
    sub.refresh_from_db()
    pay = Payment.objects.create(customer=sub.customer, purpose="renewal", subscription=sub, product=sub.package,
                                 amount=sub.package.price, phone="254712345678", status="completed", verified_at=timezone.now())
    from apps.payments.services import fulfil_payment
    fulfil_payment(pay.pk)
    pay.refresh_from_db()
    sub.refresh_from_db()
    assert sub.expires_at > timezone.now() + timedelta(days=20)
    process_refund(Refund.objects.create(payment=pay, amount=pay.amount, reason="test", method="manual"))
    sub.refresh_from_db()
    assert sub.expires_at < timezone.now() + timedelta(days=3)
    assert sub.events.filter(event="refund_time_removed").exists()


# ------------------------------------------------------------------ home lines ↔ network
def test_paying_customer_left_offline_is_reconnected(seeded):
    sub = Subscription.objects.filter(status="active", pppoe__isnull=False).select_related("pppoe").first()
    type(sub.pppoe).objects.filter(pk=sub.pppoe.pk).update(is_enabled=False)  # restore failed while router was down
    subs.enforce_cutoffs()
    sub.pppoe.refresh_from_db()
    assert sub.pppoe.is_enabled
    assert sub.events.filter(event="network_reconnected_by_check").exists()


def test_home_package_speed_edit_reaches_every_line(seeded):
    sub = Subscription.objects.filter(status="active", pppoe__is_enabled=True).select_related("package__internet", "pppoe").first()
    pkg = sub.package.internet
    pkg.download_mbps = Decimal(pkg.download_mbps) + 5
    pkg.save()
    subs.enforce_cutoffs()
    sub.pppoe.refresh_from_db()
    assert sub.pppoe.applied_rate == pkg.rate_limit(fup=sub.fup_applied)
    assert subs.enforce_cutoffs() == 0 or not Subscription.objects.filter(pk=sub.pk, pppoe__applied_rate="").exists()


def test_speed_change_that_failed_is_sent_again(seeded, monkeypatch):
    sub = Subscription.objects.filter(status="active", pppoe__is_enabled=True).select_related("package__internet", "pppoe").first()
    pkg = sub.package.internet
    pkg.fup_download_mbps, pkg.fup_upload_mbps = Decimal(2), Decimal(1)
    pkg.save()
    with monkeypatch.context() as m:
        _offline(m)
        m.setattr(radius, "upsert_user", lambda *a, **k: (_ for _ in ()).throw(IntegrationError("down", kind="freeradius")))
        Subscription.objects.filter(pk=sub.pk).update(fup_applied=True)
        sub.refresh_from_db()
        subs._network(sub, "change_profile")
    sub.pppoe.refresh_from_db()
    assert sub.pppoe.applied_rate != sub.package.internet.rate_limit(fup=True)
    subs.enforce_cutoffs()
    sub.pppoe.refresh_from_db()
    assert sub.pppoe.applied_rate == sub.package.internet.rate_limit(fup=True)


# ------------------------------------------------------------------ dashboards agree
def test_hotspot_and_finance_agree_on_todays_wifi_money(seeded):
    loc = _venue()
    _buy(loc, "0711444002")
    _buy(loc, "0711444003")
    owner = login("owner@demo.netpilot.co.ke")
    hot = Decimal(owner.get("/api/v1/hotspot/admin/overview/").json()["revenue_today"])
    today = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    fin = sum(Payment.objects.filter(purpose="hotspot", status="completed", verified_at__gte=today).values_list("amount", flat=True))
    assert hot == fin
    summary = login("finance@demo.netpilot.co.ke").get("/api/v1/payments/summary/").json()
    assert Decimal(str(summary["daily_collections"])) >= fin
