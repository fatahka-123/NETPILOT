"""Whole-system fraud / free-internet audit (Dec 2026). Each test is a hole that was closed:
- customers could schedule a faster plan to start at once and get it free until renewal;
- staff could give account credit (which buys internet) up to KES 5,000 at a time, any number of times;
- points/referral rewards were earned on renewals paid with NetPilot credit (credit → points → credit);
- the retention offer gave 3-7 free days to anyone who asked to cancel, even a brand-new one-payment customer;
- staff could change plan prices / time / speed, make packages, promo codes and custom plans (cheap internet);
- the router setup left the router's admin open to customers (Winbox, MAC-Winbox, web, SSH).
"""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.catalog.models import Product, Promotion
from apps.customers.models import Customer
from apps.subscriptions.models import ScheduledChange, Subscription

from .conftest import login

pytestmark = pytest.mark.django_db
A = "/api/v1"
OWNER, OPS, FIN, NOC, JANE = ("owner@demo.netpilot.co.ke", "ops@demo.netpilot.co.ke", "finance@demo.netpilot.co.ke",
                              "noc@demo.netpilot.co.ke", "customer@demo.netpilot.co.ke")


def _jane_sub():
    return Subscription.objects.filter(customer__user__email=JANE, status="active", package__category="internet").select_related("package").first()


# ---------------------------------------------------------------------------------------------------- scheduled change
def test_customer_cant_schedule_a_faster_plan_to_start_now(seeded):
    s = _jane_sub()
    if not s:
        pytest.skip("demo customer has no running plan")
    faster = (Product.objects.filter(category="internet", is_active=True, self_purchase=True, price__gt=s.package.price,
                                     internet__service_type=s.package.internet.service_type).first())
    if not faster:
        pytest.skip("no pricier self-service plan in the seed")
    soon = (timezone.now() + timedelta(minutes=2)).isoformat()
    r = login(JANE).post(f"{A}/subscriptions/subscriptions/{s.pk}/schedule_change/", {"package": faster.pk, "effective_at": soon}, format="json")
    assert r.status_code == 201
    sc = ScheduledChange.objects.get(pk=r.json()["id"])
    assert abs((sc.effective_at - s.expires_at).total_seconds()) < 1  # moved to the renewal date, not "now"
    hidden = Product.objects.filter(category="internet", is_active=True, self_purchase=False).first()
    if hidden:
        assert login(JANE).post(f"{A}/subscriptions/subscriptions/{s.pk}/schedule_change/", {"package": hidden.pk}, format="json").status_code == 400


def test_scheduled_change_before_expiry_keeps_value(seeded):
    from apps.subscriptions.services import process_expirations

    s = _jane_sub()
    if not s:
        pytest.skip("demo customer has no running plan")
    faster = Product.objects.filter(category="internet", is_active=True, price__gte=s.package.price * 2,
                                    internet__service_type=s.package.internet.service_type).first()
    if not faster:
        pytest.skip("no plan at least twice the price")
    left_before = (s.expires_at - timezone.now()).total_seconds()
    ScheduledChange.objects.create(subscription=s, new_package=faster, effective_at=timezone.now() - timedelta(seconds=1))
    process_expirations()
    s.refresh_from_db()
    assert s.package_id == faster.pk
    assert (s.expires_at - timezone.now()).total_seconds() < left_before * 0.75  # pricier plan -> less time, not free speed


# ---------------------------------------------------------------------------------------------------- money & credit
def test_only_owner_gives_account_credit(seeded):
    c = Customer.objects.get(user__email=JANE)
    body = {"customer": c.pk, "amount": "100", "reason": "goodwill test"}
    assert login(FIN).post(f"{A}/payments/wallet/adjust/", body, format="json").status_code == 403
    assert login(OWNER).post(f"{A}/payments/wallet/adjust/", body, format="json").status_code == 201
    assert login(FIN).post(f"{A}/payments/wallet/adjust/", {**body, "amount": "-50"}, format="json").status_code == 201  # taking off is fine


def test_only_owner_activates_without_payment(seeded):
    s = _jane_sub() or Subscription.objects.filter(package__category="internet").first()
    r = login(OPS).post(f"{A}/subscriptions/subscriptions/{s.pk}/manual_activate/", {"reason": "friend", "days": 3}, format="json")
    assert r.status_code == 403


def test_no_points_or_referral_on_credit_payments(seeded):
    from apps.payments.models import Payment
    from apps.rewards.models import PointsTransaction, RewardRule
    from apps.rewards.services import award_for_renewal

    c = Customer.objects.get(user__email=JANE)
    RewardRule.objects.create(name="Points on renewals", event="renewal", reward_type="points", value=Decimal("10"))
    before = PointsTransaction.objects.filter(customer=c).count()
    credit = Payment.objects.create(customer=c, amount=Decimal("100"), method="wallet", purpose="renewal", status="completed", reference="WALTEST1")
    award_for_renewal(c, credit)
    assert PointsTransaction.objects.filter(customer=c).count() == before
    real = Payment.objects.create(customer=c, amount=Decimal("100"), method="mpesa_stk", purpose="renewal", status="completed", reference="MPTEST1")
    award_for_renewal(c, real)
    assert PointsTransaction.objects.filter(customer=c).count() > before  # real money still earns points


def test_retention_offer_only_for_real_paying_customers(seeded):
    from apps.payments.models import Payment
    from apps.rewards.services import retention_eligible, retention_offer_for

    s = _jane_sub()
    if not s:
        pytest.skip("demo customer has no running plan")
    c = s.customer
    Customer.objects.filter(pk=c.pk).update(created_at=timezone.now() - timedelta(days=5))
    s.refresh_from_db()
    assert retention_eligible(s) is False and retention_offer_for(s) == ""  # brand-new: no free days for asking to cancel
    Customer.objects.filter(pk=c.pk).update(created_at=timezone.now() - timedelta(days=90))
    Payment.objects.filter(customer=c).exclude(method="wallet").update(status="failed")
    for i in range(2):
        Payment.objects.create(customer=c, amount=Decimal("500"), method="mpesa_stk", purpose="renewal", status="completed", reference=f"RET{i}")
    s.refresh_from_db()
    assert retention_eligible(s) is True and retention_offer_for(s)


def test_retention_days_never_more_than_one_period(seeded):
    from apps.rewards.services import retention_minutes
    from apps.subscriptions.models import CancellationRequest

    s = _jane_sub() or Subscription.objects.filter(package__category="internet").first()
    Product.objects.filter(pk=s.package_id).update(duration_minutes=60)
    s.refresh_from_db()
    req = CancellationRequest(subscription=s, retention_offer="Loyal customer offer: 7 free days added to your plan if you stay.")
    assert retention_minutes(req) == 60


# ---------------------------------------------------------------------------------------------------- plans & prices
def test_staff_cant_change_what_a_plan_buys(seeded):
    p = Product.objects.filter(category="hotspot").select_related("internet").first() or Product.objects.filter(category="internet").first()
    for who in (OPS, NOC):
        c = login(who)
        r = c.patch(f"{A}/catalog/plans/{p.pk}/", {"price": "1"}, format="json")
        assert r.status_code in (403, 404), (who, r.status_code)
    if login(OPS).patch(f"{A}/catalog/plans/{p.pk}/", {"name": p.name + " x"}, format="json").status_code == 200:
        p.refresh_from_db()
        assert p.name.endswith(" x")  # renaming is still fine
    assert Product.objects.get(pk=p.pk).price == p.price
    assert login(OPS).post(f"{A}/catalog/plans/", {"kind": "hotspot", "name": "Cheap", "price": "1", "minutes": 60}, format="json").status_code == 403
    assert login(OPS).post(f"{A}/catalog/products/", {"code": "cheap1", "name": "Cheap", "category": "internet", "price": "1"},
                           format="json").status_code == 403
    assert login(OPS).patch(f"{A}/catalog/products/{p.pk}/", {"price": "1"}, format="json").status_code == 403


def test_bulk_price_promotions_and_custom_plans_owner_only(seeded):
    r = login(OPS).post(f"{A}/catalog/plans/bulk-price/", {"kind": "hotspot", "mode": "percent", "value": -90, "confirm": True}, format="json")
    assert r.status_code in (403, 404)
    assert login(OPS).post(f"{A}/catalog/promotions/", {"code": "FREE100", "name": "Free", "discount_type": "percent", "value": "100"},
                           format="json").status_code == 403
    assert not Promotion.objects.filter(code="FREE100").exists()
    c = Customer.objects.get(user__email=JANE)
    body = {"download_mbps": 100, "upload_mbps": 100, "price": 1, "days": 400}
    assert login(OPS).post(f"{A}/ops/customers/{c.pk}/custom-plan/", body, format="json").status_code == 403


# ---------------------------------------------------------------------------------------------------- routers
def test_router_lockdown_script(seeded):
    from apps.network.models import Router
    from apps.network.router_setup import core_router_script, lockdown_script

    r = Router.objects.create(name="Lock test", host="10.9.0.1", is_demo=True)
    text = lockdown_script(r)
    for must in ("/ip service set telnet disabled=yes", "/ip proxy set enabled=no", "/ip socks set enabled=no",
                 "hotspot=from-client", "in-interface-list=np-customers", "src-address-list=!np-admin", "8291",
                 "mac-winbox set allowed-interface-list=np-manage"):
        assert must in text, must
    assert "allowed-interface-list=np-manage" in text and ":if ([:len [/interface list member find list=np-manage]] > 0)" in text  # no lock-out
    assert "NetPilot lock" in core_router_script(r)
    from apps.network.models import AccessPoint

    AccessPoint.objects.create(name="Market AP", router=r, ip_address="10.9.0.21")
    assert "list=np-aps address=10.9.0.21" in lockdown_script(r) and "can't reach the access points" in lockdown_script(r)
    assert login(NOC).get(f"{A}/network/routers/{r.pk}/lockdown_script/").status_code == 200
    assert login("tech@demo.netpilot.co.ke").get(f"{A}/network/routers/{r.pk}/lockdown_script/").status_code == 403


def test_staff_can_still_save_the_plan_form_unchanged(seeded):
    from apps.catalog.plans_api import plan_row

    p = Product.objects.filter(category="hotspot").select_related("internet").first()
    if not p:
        pytest.skip("no hotspot plan")
    row = plan_row(p)
    body = {k: row[k] for k in ("price", "minutes", "download_mbps", "upload_mbps") if k in row}
    body["name"] = p.name + " (renamed)"
    r = login(OPS).patch(f"{A}/catalog/plans/{p.pk}/", body, format="json")
    assert r.status_code == 200, r.content
