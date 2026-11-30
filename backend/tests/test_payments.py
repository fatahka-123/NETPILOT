"""Spec §26.C — payment tests."""
from decimal import Decimal
from unittest import mock

import pytest
from rest_framework.test import APIClient

from apps.payments.models import Payment, PaymentCallback
from apps.payments.services import initiate_payment, process_stk_callback

from .conftest import stk_callback

TOKEN = "cb-secret-token"


@pytest.fixture
def pending(seeded, settings):
    settings.MPESA = {**settings.MPESA, "CALLBACK_TOKEN": TOKEN}
    from apps.customers.models import Customer

    c = Customer.objects.get(user__email="john@demo.netpilot.co.ke")
    sub = c.subscriptions.first()
    return initiate_payment(customer=c, purpose="renewal", subscription=sub, product=sub.package, phone="0722000002")


def post_cb(payload, token=TOKEN):
    return APIClient().post(f"/api/v1/payments/mpesa/callback/stk/{token}/", payload, format="json")


@pytest.mark.django_db
def test_successful_payment_extends(pending):
    before = pending.subscription.expires_at
    assert post_cb(stk_callback(pending)).status_code == 200
    pending.refresh_from_db()
    pending.subscription.refresh_from_db()
    assert pending.status == "completed" and pending.fulfilled_at and pending.subscription.expires_at > before
    assert hasattr(pending, "receipt")


@pytest.mark.django_db
def test_failed_payment_does_not_activate(pending):
    before = pending.subscription.expires_at
    post_cb(stk_callback(pending, code=1032))
    pending.refresh_from_db()
    pending.subscription.refresh_from_db()
    assert pending.status == "cancelled" and pending.subscription.expires_at == before


@pytest.mark.django_db
def test_duplicate_callback_is_idempotent(pending):
    post_cb(stk_callback(pending))
    pending.subscription.refresh_from_db()
    exp = pending.subscription.expires_at
    post_cb(stk_callback(pending))
    pending.subscription.refresh_from_db()
    assert pending.subscription.expires_at == exp
    assert PaymentCallback.objects.filter(payment=pending, is_duplicate=True).count() == 1


@pytest.mark.django_db
def test_delayed_callback_still_processed(pending):
    from datetime import timedelta

    from django.utils import timezone

    Payment.objects.filter(pk=pending.pk).update(created_at=timezone.now() - timedelta(hours=3))
    post_cb(stk_callback(pending))
    pending.refresh_from_db()
    assert pending.status == "completed"


@pytest.mark.django_db
def test_unknown_reference_ignored(pending):
    bogus = stk_callback(pending)
    bogus["Body"]["stkCallback"]["CheckoutRequestID"] = "ws_CO_does_not_exist"
    assert post_cb(bogus).status_code == 200
    pending.refresh_from_db()
    assert pending.status == "processing"


@pytest.mark.django_db
def test_amount_mismatch_rejected(pending):
    post_cb(stk_callback(pending, amount=1))
    pending.refresh_from_db()
    # Money moved but not the amount asked for: held for finance to reconcile, nothing activated.
    assert pending.status == "review" and "mismatch" in pending.fulfilment_error and not pending.fulfilled_at


@pytest.mark.django_db
def test_wrong_callback_token_rejected(pending):
    r = post_cb(stk_callback(pending), token="guessed")
    assert r.status_code == 403
    pending.refresh_from_db()
    assert pending.status == "processing"


@pytest.mark.django_db
def test_duplicate_receipt_on_other_payment_rejected(pending):
    post_cb(stk_callback(pending, receipt="SAMERCPT01"))
    from apps.customers.models import Customer

    c = Customer.objects.get(user__email="halima@demo.netpilot.co.ke")
    other = initiate_payment(customer=c, purpose="renewal", subscription=c.subscriptions.first(),
                             product=c.subscriptions.first().package, phone="0722000005")
    post_cb(stk_callback(other, receipt="SAMERCPT01"))
    other.refresh_from_db()
    assert other.status != "completed"


@pytest.mark.django_db
def test_live_mode_requires_stk_query_confirmation(pending):
    Payment.objects.filter(pk=pending.pk).update(is_demo=False)
    pending.refresh_from_db()
    with mock.patch("apps.payments.mpesa.DarajaClient.stk_query", return_value={"ResultCode": "1", "ResultDesc": "not paid"}):
        process_stk_callback(stk_callback(pending), token_valid=True)
    pending.refresh_from_db()
    assert pending.status == "review" and not pending.fulfilled_at  # disagreement → reconciliation required


@pytest.mark.django_db
def test_reconciliation_and_refund_workflow(pending, as_user):
    post_cb(stk_callback(pending))
    fin = as_user("finance")
    r = fin.post("/api/v1/payments/reconciliations/", {"days": 2}, format="json")
    assert r.status_code == 201
    r = fin.post("/api/v1/payments/refunds/", {"payment": pending.id, "amount": "100.00", "reason": "Goodwill", "method": "wallet_credit"},
                 format="json")
    assert r.status_code == 201, r.content
    rid = r.json()["id"]
    # requester can't approve own refund
    assert fin.post(f"/api/v1/payments/refunds/{rid}/approve/", {}, format="json").status_code == 400
    owner = as_user("owner")
    r = owner.post(f"/api/v1/payments/refunds/{rid}/approve/", {}, format="json")
    assert r.status_code == 200 and r.json()["status"] == "completed"
    from apps.payments.wallet import wallet_balance

    assert wallet_balance(pending.customer) >= Decimal("100")


@pytest.mark.django_db
def test_c2b_paybill_matches_account(seeded, settings):
    settings.MPESA = {**settings.MPESA, "CALLBACK_TOKEN": TOKEN}
    from apps.customers.models import Customer

    c = Customer.objects.get(user__email="john@demo.netpilot.co.ke")
    sub = c.subscriptions.first()
    before = sub.expires_at
    r = APIClient().post(f"/api/v1/payments/mpesa/callback/c2b-confirmation/{TOKEN}/",
                         {"TransID": "C2BTEST001", "TransAmount": str(sub.package.price), "BillRefNumber": c.account_number,
                          "MSISDN": "254722000002", "FirstName": "John"}, format="json")
    assert r.json()["ResultCode"] == "0"
    sub.refresh_from_db()
    assert sub.expires_at > before
