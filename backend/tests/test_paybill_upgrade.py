"""Account-number (Paybill) payments and paid package upgrades."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

TOKEN = "test-callback-token-0123456789abcdef"


@pytest.fixture
def mpesa(settings):
    settings.MPESA = {**settings.MPESA, "CALLBACK_TOKEN": TOKEN}


def paybill(account, amount, trans_id):
    return APIClient().post(f"/api/v1/payments/mpesa/callback/c2b-confirmation/{TOKEN}/",
                            {"TransID": trans_id, "TransAmount": str(amount), "BillRefNumber": account,
                             "MSISDN": "254722000002", "FirstName": "John"}, format="json").json()


def john():
    from apps.customers.models import Customer

    c = Customer.objects.get(user__email="john@demo.netpilot.co.ke")
    from apps.subscriptions.services import home_subscription

    return c, home_subscription(c)


def expire(sub):
    sub.status, sub.expires_at = "expired", timezone.now() - timedelta(days=1)
    sub.save()


def test_exact_paybill_payment_reactivates_service(seeded, mpesa):
    c, sub = john()
    expire(sub)
    assert paybill(c.account_number.lower(), sub.package.price, "PB0001")["ResultCode"] == "0"  # account no. is case-insensitive
    sub.refresh_from_db(); c.refresh_from_db()
    assert sub.status == "active" and sub.expires_at > timezone.now() + timedelta(days=25)
    assert c.account_balance == 0
    assert sub.events.filter(event="renewed_from_account_balance").exists()


def test_partial_payments_accumulate_then_renew(seeded, mpesa):
    c, sub = john()
    expire(sub)
    price = Decimal(sub.package.price)
    first = (price / 2).quantize(Decimal("1"))
    paybill(c.account_number, first, "PB0002")
    sub.refresh_from_db(); c.refresh_from_db()
    assert sub.status == "expired" and c.account_balance == first  # held, not renewed yet
    paybill(c.account_number, price - first, "PB0003")
    sub.refresh_from_db(); c.refresh_from_db()
    assert sub.status == "active" and c.account_balance == 0


def test_advance_payment_renews_several_periods_and_keeps_change(seeded, mpesa):
    c, sub = john()
    before = sub.expires_at
    price = Decimal(sub.package.price)
    paybill(c.account_number, price * 2 + 100, "PB0004")
    sub.refresh_from_db(); c.refresh_from_db()
    assert sub.expires_at - before >= timedelta(minutes=sub.package.service_minutes * 2) - timedelta(seconds=5)
    assert c.account_balance == 100


def test_wrong_account_number_goes_to_review_and_duplicates_ignored(seeded, mpesa):
    from apps.payments.models import Payment

    assert paybill("NP00000000", 500, "PB0005")["ResultCode"] == "0"
    assert Payment.objects.get(mpesa_receipt="PB0005").status == "unmatched"
    c, sub = john()
    before_balance = c.account_balance
    paybill(c.account_number, 10, "PB0006")
    paybill(c.account_number, 10, "PB0006")  # Safaricom retry
    c.refresh_from_db()
    assert c.account_balance == before_balance + 10


def _active_halfway(sub):
    sub.status = "active"
    sub.starts_at = timezone.now() - timedelta(minutes=sub.package.service_minutes / 2)
    sub.expires_at = timezone.now() + timedelta(minutes=sub.package.service_minutes / 2)
    sub.save()


def _bigger_package(sub):
    from apps.catalog.models import Product

    return Product.objects.filter(category="internet", is_active=True, price__gt=sub.package.price,
                                  billing_period=sub.package.billing_period).order_by("price").first()


def test_upgrade_quote_charges_prorated_difference_and_applies_after_payment(seeded, as_user):
    import math

    from apps.payments.models import Payment
    from apps.payments.services import process_stk_callback
    from tests.conftest import stk_callback

    c, sub = john()
    _active_halfway(sub)
    new = _bigger_package(sub)
    cl = as_user("john")
    q = cl.get(f"/api/v1/subscriptions/subscriptions/{sub.id}/upgrade_quote/?to={new.id}").json()
    expected = math.ceil((Decimal(new.price) - Decimal(sub.package.price)) / 2)
    assert q["kind"] == "upgrade" and abs(int(q["amount_due"]) - expected) <= 1
    expiry = sub.expires_at
    r = cl.post(f"/api/v1/subscriptions/subscriptions/{sub.id}/upgrade/", {"package": new.id, "phone": "0722000002"}, format="json").json()
    pay = Payment.objects.get(pk=r["payment"]["id"])
    assert pay.purpose == "upgrade" and pay.amount == Decimal(q["amount_due"])
    sub.refresh_from_db()
    assert sub.package_id != new.id  # nothing changes before payment
    process_stk_callback(stk_callback(pay), token_valid=True)
    sub.refresh_from_db()
    assert sub.package_id == new.id and abs((sub.expires_at - expiry).total_seconds()) < 2  # renewal date unchanged
    assert sub.events.filter(event="upgrade_paid").exists()
    process_stk_callback(stk_callback(pay), token_valid=True)  # duplicate callback: no double processing
    assert sub.events.filter(event="upgrade_paid").count() == 1


def test_missed_upgrade_prompt_can_be_paid_by_paybill_with_account_number(seeded, as_user, mpesa):
    from apps.payments.models import Payment

    c, sub = john()
    _active_halfway(sub)
    new = _bigger_package(sub)
    r = as_user("john").post(f"/api/v1/subscriptions/subscriptions/{sub.id}/upgrade/", {"package": new.id, "phone": "0722000002"}, format="json").json()
    Payment.objects.filter(pk=r["payment"]["id"]).update(status="timeout")  # customer missed the STK prompt
    paybill(c.account_number, r["quote"]["amount_due"], "PB0007")
    sub.refresh_from_db()
    assert sub.package_id == new.id
    assert Payment.objects.get(pk=r["payment"]["id"]).mpesa_receipt == "PB0007"


def test_downgrade_is_scheduled_and_customer_cannot_change_package_for_free(seeded, as_user):
    from apps.catalog.models import Product

    c, sub = john()
    _active_halfway(sub)
    cheaper = Product.objects.filter(category="internet", is_active=True, price__lt=sub.package.price).order_by("-price").first()
    big = _bigger_package(sub)
    cl = as_user("john")
    r = cl.post(f"/api/v1/subscriptions/subscriptions/{sub.id}/upgrade/", {"package": cheaper.id}, format="json").json()
    assert r["quote"]["kind"] == "downgrade" and r["scheduled"]["new_package"] == cheaper.id
    assert cl.post(f"/api/v1/subscriptions/subscriptions/{sub.id}/change_package/", {"package": big.id}, format="json").status_code == 403
    other = as_user("wanjiku")
    assert other.get(f"/api/v1/subscriptions/subscriptions/{sub.id}/upgrade_quote/?to={big.id}").status_code == 404


def test_paybill_info_and_demo_simulation(seeded, as_user, settings):
    c, sub = john()
    expire(sub)
    cl = as_user("john")
    info = cl.get("/api/v1/payments/paybill/").json()
    assert info["account_number"] == c.account_number and Decimal(info["amount_to_renew"]) == sub.package.price
    r = cl.post("/api/v1/payments/paybill/simulate/", {"amount": str(sub.package.price)}, format="json")
    assert r.status_code == 201
    sub.refresh_from_db()
    assert sub.status == "active"
    from apps.core.models import IntegrationConfig

    IntegrationConfig.objects.filter(kind="mpesa").update(mode="sandbox")
    settings.MPESA = {**settings.MPESA, "MODE": "sandbox"}
    assert cl.post("/api/v1/payments/paybill/simulate/", {"amount": "10"}, format="json").status_code == 403
