"""M-Pesa integration test matrix (spec §14), against a simulated Daraja. No real money and no network calls.

Sandbox flows · security · integration (invoice, renewal, hotspot, PPPoE, static IP, receipts).
"""
import base64
from datetime import timedelta
from decimal import Decimal

import pytest
import requests
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.payments.models import Payment, PaymentCallback
from apps.payments.mpesa_config import SANDBOX, get_config

from .conftest import guest_token, login

pytestmark = pytest.mark.django_db
SITE = "https://np-test.example.com"


class _Resp:
    def __init__(self, data, status=200):
        self._d, self.status_code, self.text = data, status, str(data)

    def json(self):
        return self._d


class FakeDaraja:
    """Behaves like Safaricom's Daraja for the calls NetPilot makes."""

    def __init__(self):
        self.calls, self.n = [], 0
        self.stk = "ok"           # ok | reject | timeout | expired_token_once
        self.query = {}           # CheckoutRequestID -> ResultCode ("0" paid)
        self.bad_keys = set()
        self.tokens_issued = 0

    def get(self, url, auth=None, timeout=None, **kw):
        self.calls.append(("GET", url, auth))
        if auth and auth[0] in self.bad_keys:
            return _Resp({"errorMessage": "Invalid credentials"}, 400)
        self.tokens_issued += 1
        return _Resp({"access_token": f"tok{self.tokens_issued}", "expires_in": "3599"})

    def post(self, url, json=None, timeout=None, headers=None, **kw):
        self.calls.append(("POST", url, json, headers))
        if url.endswith("/stkpush/v1/processrequest"):
            if self.stk == "timeout":
                raise requests.Timeout("read timed out")
            if self.stk == "reject":
                return _Resp({"requestId": "x", "errorCode": "400.002.02", "errorMessage": "Bad Request - Invalid PhoneNumber"}, 400)
            if self.stk == "expired_token_once":
                self.stk = "ok"
                return _Resp({"errorCode": "404.001.04", "errorMessage": "Invalid Access Token"}, 401)
            self.n += 1
            return _Resp({"MerchantRequestID": f"m-{self.n}", "CheckoutRequestID": f"ws_CO_{self.n}", "ResponseCode": "0",
                          "ResponseDescription": "Success. Request accepted for processing", "CustomerMessage": "Success"})
        if url.endswith("/stkpushquery/v1/query"):
            code = self.query.get(json["CheckoutRequestID"], "0")
            if code == "pending":
                return _Resp({"errorCode": "500.001.1001", "errorMessage": "The transaction is being processed"}, 500)
            return _Resp({"ResponseCode": "0", "ResultCode": code, "ResultDesc": "ok" if code == "0" else "failed"})
        if url.endswith("/c2b/v1/registerurl"):
            return _Resp({"ResponseCode": "0", "ResponseDescription": "Success"})
        return _Resp({"errorMessage": "unknown"}, 404)

    def stk_requests(self):
        return [c for c in self.calls if c[0] == "POST" and c[1].endswith("processrequest")]


@pytest.fixture(autouse=True)
def _clean_cache():
    cache.clear()


@pytest.fixture
def daraja(seeded, settings, monkeypatch):
    settings.PUBLIC_SITE_URL = SITE
    fake = FakeDaraja()
    monkeypatch.setattr(requests, "get", fake.get)
    monkeypatch.setattr(requests, "post", fake.post)
    fin = login("finance@demo.netpilot.co.ke")
    r = fin.put("/api/v1/payments/mpesa-settings/", {"mode": "sandbox", "environments": {"sandbox": {
        "shortcode": "174379", "consumer_key": "sbx-key", "consumer_secret": "sbx-secret-value", "passkey": SANDBOX["passkey"]}}},
        format="json")
    assert r.status_code == 200, r.content
    fake.token = get_config().secrets["callback_token"]
    fake.fin = fin
    return fake


def john():
    from apps.customers.models import Customer
    from apps.subscriptions.services import home_subscription

    c = Customer.objects.get(user__email="john@demo.netpilot.co.ke")
    return c, home_subscription(c)


def expire(sub):
    sub.status, sub.expires_at = "expired", timezone.now() - timedelta(days=1)
    sub.save()


def renew(client=None, phone="0722000002", **extra):
    c, sub = john()
    client = client or login("john@demo.netpilot.co.ke")
    r = client.post(f"/api/v1/subscriptions/subscriptions/{sub.pk}/renew/", {"phone": phone, **extra}, format="json")
    return r


def callback(fake, pay, code=0, amount=None, receipt="SBX1A2B3C4", phone=254722000002, checkout=None, merchant=None):
    body = {"MerchantRequestID": merchant or pay.merchant_request_id, "CheckoutRequestID": checkout or pay.checkout_request_id,
            "ResultCode": code, "ResultDesc": "ok" if code == 0 else "not paid"}
    if code == 0:
        body["CallbackMetadata"] = {"Item": [
            {"Name": "Amount", "Value": float(amount if amount is not None else pay.amount)},
            {"Name": "MpesaReceiptNumber", "Value": receipt}, {"Name": "TransactionDate", "Value": 20261130143005},
            {"Name": "PhoneNumber", "Value": phone}]}
    return APIClient().post(f"/api/v1/payments/mpesa/callback/stk/{fake.token}/", {"Body": {"stkCallback": body}},
                            format="json")


# ----------------------------------------------------------------------------------------------- sandbox flows
def test_valid_stk_push_uses_database_price_and_correct_daraja_request(daraja):
    c, sub = john()
    r = renew(amount=1)  # a manipulated amount is ignored
    assert r.status_code == 201, r.content
    pay = Payment.objects.get(pk=r.json()["id"])
    assert pay.amount == sub.package.price and pay.status == "processing" and pay.environment == "sandbox"
    assert pay.checkout_request_id == "ws_CO_1" and pay.merchant_request_id == "m-1"
    _, url, body, headers = daraja.stk_requests()[-1]
    assert url == "https://sandbox.safaricom.co.ke/mpesa/stkpush/v1/processrequest"
    assert headers["Authorization"] == "Bearer tok1"
    assert body["BusinessShortCode"] == body["PartyB"] == "174379" and body["Amount"] == int(sub.package.price)
    assert body["PartyA"] == body["PhoneNumber"] == "254722000002" and body["AccountReference"] == c.account_number
    assert body["CallBackURL"] == f"{SITE}/api/v1/payments/pay/notify/stk/{daraja.token}/"
    assert base64.b64decode(body["Password"]).decode() == f"174379{SANDBOX['passkey']}{body['Timestamp']}"
    oauth = [x for x in daraja.calls if x[0] == "GET"][-1]
    assert oauth[1].startswith("https://sandbox.safaricom.co.ke/oauth/v1/generate") and oauth[2] == ("sbx-key", "sbx-secret-value")


def test_invalid_phone_and_invalid_package_are_refused(daraja):
    assert renew(phone="12345").status_code == 400
    r = login("john@demo.netpilot.co.ke").post("/api/v1/subscriptions/subscriptions/subscribe/", {"package": 999999}, format="json")
    assert r.status_code == 400
    assert not daraja.stk_requests()


def test_missing_credentials_cannot_go_live(daraja):
    r = daraja.fin.put("/api/v1/payments/mpesa-settings/", {"mode": "live"}, format="json")
    assert r.status_code == 400 and "consumer key" in r.content.decode()


def test_invalid_oauth_credentials_are_reported_clearly(daraja):
    daraja.bad_keys.add("sbx-key")
    r = daraja.fin.post("/api/v1/payments/mpesa-settings/test/")
    assert r.status_code == 400 and "rejected the consumer key" in r.json()["message"]
    assert get_config().status == "error"


def test_oauth_test_issues_a_token(daraja):
    r = daraja.fin.post("/api/v1/payments/mpesa-settings/test/")
    assert r.status_code == 200 and "access token was issued" in r.json()["message"]


def test_rejected_stk_push_marks_payment_failed(daraja):
    daraja.stk = "reject"
    pay = Payment.objects.get(pk=renew().json()["id"])
    assert pay.status == "failed" and "Invalid PhoneNumber" in pay.result_description


def test_expired_token_is_refreshed_once(daraja):
    first = Payment.objects.get(pk=renew().json()["id"])  # caches a token
    callback(daraja, first, code=1032)  # finished, so the next renewal gets its own prompt
    daraja.stk = "expired_token_once"
    pay = Payment.objects.get(pk=renew().json()["id"])
    assert pay.status == "processing" and daraja.tokens_issued == 2


def test_no_answer_from_safaricom_is_never_resent_and_is_matched_later(daraja):
    daraja.stk = "timeout"
    pay = Payment.objects.get(pk=renew().json()["id"])
    assert pay.status == "processing" and pay.fulfilment_error == "unconfirmed_request" and len(daraja.stk_requests()) == 1
    # The prompt did go out; its confirmation arrives with an id we never saw → matched by phone + amount.
    r = callback(daraja, pay, checkout="ws_CO_LATE", merchant="m-late")
    assert r.status_code == 200
    pay.refresh_from_db()
    assert pay.status == "completed" and pay.checkout_request_id == "ws_CO_LATE"


def test_late_confirmation_with_hidden_phone_digits_is_still_matched(daraja):
    """Safaricom now hides part of the payer's number in confirmations (0722000***)."""
    daraja.stk = "timeout"
    pay = Payment.objects.get(pk=renew().json()["id"])
    r = callback(daraja, pay, checkout="ws_CO_MASK", merchant="m-mask", phone="0722000***")
    assert r.status_code == 200
    pay.refresh_from_db()
    assert pay.status == "completed" and pay.checkout_request_id == "ws_CO_MASK"


def test_successful_callback_renews_once_with_receipt_and_one_notification(daraja):
    from apps.notifications.models import Notification

    c, sub = john()
    before = sub.expires_at
    notes_before = Notification.objects.filter(user=c.user, code="payment_confirmation").count()
    pay = Payment.objects.get(pk=renew().json()["id"])
    for _ in range(3):  # Safaricom retries
        assert callback(daraja, pay).status_code == 200
    pay.refresh_from_db()
    sub.refresh_from_db()
    assert pay.status == "completed" and pay.mpesa_receipt == "SBX1A2B3C4" and pay.verification_method == "callback+stk_query"
    assert pay.payer_phone == "254722000002" and pay.paid_at is not None
    assert sub.expires_at == before + timedelta(minutes=sub.package.service_minutes)  # extended exactly once
    assert pay.receipt.number and Payment.objects.filter(mpesa_receipt="SBX1A2B3C4").count() == 1
    assert Notification.objects.filter(user=c.user, code="payment_confirmation").count() == notes_before + 1
    assert PaymentCallback.objects.filter(payment=pay, is_duplicate=True).count() == 2


@pytest.mark.parametrize("code,status", [(1032, "cancelled"), (1037, "timeout"), (2001, "failed")])
def test_unsuccessful_callbacks(daraja, code, status):
    c, sub = john()
    before = sub.expires_at
    pay = Payment.objects.get(pk=renew().json()["id"])
    callback(daraja, pay, code=code)
    pay.refresh_from_db()
    sub.refresh_from_db()
    assert pay.status == status and sub.expires_at == before and not pay.fulfilled_at


def test_wrong_amount_needs_review_and_activates_nothing(daraja):
    c, sub = john()
    before = sub.expires_at
    pay = Payment.objects.get(pk=renew().json()["id"])
    callback(daraja, pay, amount=1)
    pay.refresh_from_db()
    sub.refresh_from_db()
    assert pay.status == "review" and sub.expires_at == before and "mismatch" in pay.fulfilment_error


def test_unknown_transaction_is_acknowledged_and_ignored(daraja):
    pay = Payment.objects.get(pk=renew().json()["id"])
    assert callback(daraja, pay, checkout="ws_CO_NOT_OURS", amount=7).status_code == 200
    pay.refresh_from_db()
    assert pay.status == "processing"
    assert PaymentCallback.objects.filter(processing_error="No matching payment").exists()


def test_missing_callback_is_recovered_by_reconciliation(daraja):
    from apps.payments.tasks import reconcile_pending_payments

    c, sub = john()
    before = sub.expires_at
    pay = Payment.objects.get(pk=renew().json()["id"])
    Payment.objects.filter(pk=pay.pk).update(created_at=timezone.now() - timedelta(minutes=10))
    daraja.query[pay.checkout_request_id] = "pending"
    reconcile_pending_payments()
    pay.refresh_from_db()
    # Ten minutes with no answer: the customer was told to try again, but the payment is still watched…
    assert pay.status == "timeout" and pay.result_code == "NOANSWER"
    daraja.query[pay.checkout_request_id] = "0"  # …and completes when Safaricom says it was paid
    reconcile_pending_payments()
    pay.refresh_from_db()
    sub.refresh_from_db()
    assert pay.status == "completed" and pay.verification_method == "stk_query_missing_callback" and sub.expires_at > before


def test_callback_and_safaricom_disagree_goes_to_review(daraja):
    pay = Payment.objects.get(pk=renew().json()["id"])
    daraja.query[pay.checkout_request_id] = "1032"
    callback(daraja, pay)
    pay.refresh_from_db()
    assert pay.status == "review" and not pay.fulfilled_at


# ----------------------------------------------------------------------------------- router activation
def _router_down(monkeypatch, times):
    from apps.core.exceptions import IntegrationError
    from apps.network import radius

    state = {"left": times}
    real = radius.upsert_user

    def flaky(*a, **kw):
        if state["left"] > 0:
            state["left"] -= 1
            raise IntegrationError("RADIUS server unreachable", kind="freeradius")
        return real(*a, **kw)

    monkeypatch.setattr(radius, "upsert_user", flaky)
    return state


def test_paid_but_router_offline_then_retried_until_active(daraja, monkeypatch):
    from apps.notifications.models import Notification
    from apps.payments.provisioning_state import retry_due

    c, sub = john()
    expire(sub)
    _router_down(monkeypatch, times=2)
    pay = Payment.objects.get(pk=renew().json()["id"])
    callback(daraja, pay)
    pay.refresh_from_db()
    sub.refresh_from_db()
    assert pay.status == "completed" and sub.status == "active"          # money is never lost
    assert pay.provisioning_status == "retrying" and pay.provisioning_next_at and "unreachable" in pay.provisioning_error
    assert Notification.objects.filter(code="provisioning_delayed").exists()  # admins told
    Payment.objects.filter(pk=pay.pk).update(provisioning_next_at=timezone.now())
    retry_due()                                                               # still down
    pay.refresh_from_db()
    assert pay.provisioning_status == "retrying" and pay.provisioning_attempts == 2
    assert pay.provisioning_next_at > timezone.now() + timedelta(seconds=90)  # backoff grows
    Payment.objects.filter(pk=pay.pk).update(provisioning_next_at=timezone.now())
    retry_due()                                                               # router back
    pay.refresh_from_db()
    assert pay.provisioning_status in ("succeeded", "simulated")


def test_staff_can_retry_activation_but_customers_cannot(daraja, monkeypatch):
    c, sub = john()
    expire(sub)
    _router_down(monkeypatch, times=1)
    pay = Payment.objects.get(pk=renew().json()["id"])
    callback(daraja, pay)
    assert login("john@demo.netpilot.co.ke").post(f"/api/v1/payments/payments/{pay.pk}/retry_activation/").status_code in (403, 404)
    r = login("noc@demo.netpilot.co.ke").post(f"/api/v1/payments/payments/{pay.pk}/retry_activation/")
    assert r.status_code == 200 and r.json()["provisioning_status"] in ("succeeded", "simulated")


def test_pppoe_and_static_ip_activation_is_verified_on_the_router(daraja):
    from apps.network.models import PPPoEAccount, ProvisioningJob
    from apps.network.provisioning import _pick_router

    c, sub = john()
    expire(sub)
    router = _pick_router(sub)
    router.provisioning_method = "api"
    router.save()
    acct = PPPoEAccount.objects.filter(subscription=sub).first()
    if acct:
        acct.remote_address = "100.64.10.25"  # static IP subscriber
        acct.save()
    pay = Payment.objects.get(pk=renew().json()["id"])
    callback(daraja, pay)
    pay.refresh_from_db()
    job = ProvisioningJob.objects.filter(subscription=sub).latest("created_at")
    assert [s["step"] for s in job.steps][-1] == "router.verify" and pay.provisioning_status in ("succeeded", "simulated")


def test_no_router_for_customer_is_flagged_not_lost(daraja, monkeypatch):
    from apps.network.models import Router

    c, sub = john()
    expire(sub)
    Router.objects.update(is_managed=False)
    sub.router = None
    sub.save()
    monkeypatch.setattr("apps.network.provisioning._pick_router", lambda s: None)
    pay = Payment.objects.get(pk=renew().json()["id"])
    callback(daraja, pay)
    pay.refresh_from_db()
    assert pay.status == "completed" and pay.provisioning_status == "failed" and "No managed router" in pay.provisioning_error


# ------------------------------------------------------------------------------------------------- security
def test_customer_cannot_see_another_customers_payment(daraja):
    pay = Payment.objects.get(pk=renew().json()["id"])
    other = login("customer@demo.netpilot.co.ke")
    assert other.get(f"/api/v1/payments/payments/{pay.pk}/").status_code == 404
    assert other.get(f"/api/v1/payments/payments/{pay.pk}/status/").status_code == 404


def test_duplicate_submission_with_same_key_creates_one_payment(daraja):
    j = login("john@demo.netpilot.co.ke")
    a = j.post("/api/v1/payments/payments/pay/", {"purpose": "topup", "amount": 100, "phone": "0722000002",
                                                  "idempotency_key": "same-key-1"}, format="json")
    b = j.post("/api/v1/payments/payments/pay/", {"purpose": "topup", "amount": 100, "phone": "0722000002",
                                                  "idempotency_key": "same-key-1"}, format="json")
    assert a.json()["id"] == b.json()["id"] and len(daraja.stk_requests()) == 1


def test_forged_and_malformed_callbacks_change_nothing(daraja):
    pay = Payment.objects.get(pk=renew().json()["id"])
    forged = APIClient().post("/api/v1/payments/mpesa/callback/stk/not-the-token/", {"Body": {"stkCallback": {
        "CheckoutRequestID": pay.checkout_request_id, "ResultCode": 0}}}, format="json")
    assert forged.status_code == 403
    bad = APIClient().post(f"/api/v1/payments/mpesa/callback/stk/{daraja.token}/", {"hello": "world"}, format="json")
    assert bad.status_code == 200  # acknowledged so Safaricom doesn't retry garbage
    mismatched = callback(daraja, pay, merchant="someone-else")
    assert mismatched.status_code == 200
    pay.refresh_from_db()
    assert pay.status == "processing"


def test_secrets_never_leave_the_server(daraja):
    from apps.core.models import AuditLog

    body = daraja.fin.get("/api/v1/payments/mpesa-settings/").content.decode()
    assert "sbx-secret-value" not in body and "sbx-key" not in body and daraja.token not in body
    assert "sbx-secret-value" not in str(list(AuditLog.objects.values_list("changes", "metadata")))


def test_only_finance_can_change_settings_and_customers_cannot_fake_payments(daraja):
    assert login("support@demo.netpilot.co.ke").put("/api/v1/payments/mpesa-settings/", {"mode": "demo"}, format="json").status_code == 403
    assert login("john@demo.netpilot.co.ke").get("/api/v1/payments/mpesa-settings/").status_code == 403
    pay = Payment.objects.get(pk=renew().json()["id"])
    j = login("john@demo.netpilot.co.ke")
    assert j.post(f"/api/v1/payments/payments/{pay.pk}/simulate/").status_code in (400, 403)
    assert j.post("/api/v1/payments/payments/record_manual/", {"amount": 5000}, format="json").status_code in (403, 404)
    pay.refresh_from_db()
    assert pay.status == "processing"


def test_sandbox_payment_is_always_checked_in_sandbox(daraja):
    pay = Payment.objects.get(pk=renew().json()["id"])
    daraja.fin.put("/api/v1/payments/mpesa-settings/", {"mode": "live", "environments": {"live": {
        "shortcode": "4123456", "consumer_key": "live-key", "consumer_secret": "live-secret", "passkey": "live-pass"}}},
        format="json")
    from apps.payments.services import verify_pending

    daraja.calls.clear()
    cache.clear()
    verify_pending(pay)
    assert all("sandbox.safaricom.co.ke" in c[1] for c in daraja.calls)
    assert [c for c in daraja.calls if c[0] == "GET"][0][2] == ("sbx-key", "sbx-secret-value")


def test_sandbox_values_cannot_be_used_live(daraja):
    r = daraja.fin.put("/api/v1/payments/mpesa-settings/", {"environments": {"live": {"shortcode": "174379"}}}, format="json")
    assert r.status_code == 400 and "sandbox test number" in r.content.decode()
    r = daraja.fin.put("/api/v1/payments/mpesa-settings/", {"environments": {"live": {"passkey": SANDBOX["passkey"]}}}, format="json")
    assert r.status_code == 400


def test_disabled_integration_refuses_payments_clearly(daraja):
    assert daraja.fin.post("/api/v1/payments/mpesa-settings/disable/").status_code == 200
    pay = Payment.objects.get(pk=renew().json()["id"])
    assert pay.status == "failed" and "switched off" in pay.result_description and not daraja.stk_requests()


def test_rotating_the_callback_token_retires_the_old_one(daraja):
    pay = Payment.objects.get(pk=renew().json()["id"])
    old = daraja.token
    assert daraja.fin.post("/api/v1/payments/mpesa-settings/rotate-callback-token/").status_code == 200
    assert callback(daraja, pay).status_code == 403  # still using the old token
    daraja.token = get_config().secrets["callback_token"]
    assert daraja.token != old and callback(daraja, pay).status_code == 200


def test_cross_tenant_callback_is_refused_and_settings_are_isolated(daraja):
    from apps.accounts.models import User
    from apps.core.models import IntegrationConfig, Tenant

    other = Tenant.objects.create(name="Other ISP", slug="other-isp")
    IntegrationConfig.objects.create(kind="mpesa", name="other", tenant=other, mode="sandbox",
                                     _secrets="", config={"environments": {"sandbox": {"shortcode": "600999"}}})
    cfg = IntegrationConfig.objects.get(tenant=other)
    cfg.secrets = {"callback_token": "other-isp-token"}
    cfg.save()
    pay = Payment.objects.get(pk=renew().json()["id"])
    r = APIClient().post("/api/v1/payments/mpesa/callback/stk/other-isp-token/", {"Body": {"stkCallback": {
        "MerchantRequestID": pay.merchant_request_id, "CheckoutRequestID": pay.checkout_request_id, "ResultCode": 0,
        "CallbackMetadata": {"Item": [{"Name": "Amount", "Value": float(pay.amount)},
                                      {"Name": "MpesaReceiptNumber", "Value": "XTEN1"}]}}}}, format="json")
    assert r.status_code == 403
    pay.refresh_from_db()
    assert pay.status == "processing"
    # The other ISP's finance manager sees only their own settings — never ours.
    u = User.objects.get(email="finance@demo.netpilot.co.ke")
    u.tenant = other
    u.save()
    body = login("finance@demo.netpilot.co.ke").get("/api/v1/payments/mpesa-settings/").json()
    assert body["environments"]["sandbox"]["shortcode"] == "600999"
    assert not body["environments"]["sandbox"]["secrets"]["consumer_key"]["set"]


# ---------------------------------------------------------------------------------------------- integration
def test_invoice_is_settled_by_mpesa(daraja):
    from apps.payments.models import Invoice

    c, sub = john()
    inv = Invoice.objects.create(number="INV-T-1", customer=c, status="issued", issue_date=timezone.localdate(),
                                 due_date=timezone.localdate(), subtotal=Decimal("1500"), total=Decimal("1500"))
    j = login("john@demo.netpilot.co.ke")
    assert j.post("/api/v1/payments/payments/pay/", {"purpose": "invoice", "invoice": inv.pk, "amount": 2000,
                                                     "phone": "0722000002"}, format="json").status_code == 400  # > balance
    r = j.post("/api/v1/payments/payments/pay/", {"purpose": "invoice", "invoice": inv.pk, "phone": "0722000002"}, format="json")
    pay = Payment.objects.get(pk=r.json()["id"])
    callback(daraja, pay)
    inv.refresh_from_db()
    assert inv.status == "paid" and inv.amount_paid == Decimal("1500")


def test_hotspot_purchase_is_activated_by_sandbox_payment(daraja):
    from apps.hotspot.models import HotspotLocation

    loc = HotspotLocation.objects.get(slug="kitengela-mall")
    c = APIClient()
    r = c.post("/api/v1/hotspot/portal/purchase/", {"location": loc.slug, "package": loc.packages.first().id,
                                                    "phone": "0711222333", "mac": "AA:BB:CC:DD:EE:01",
                                                    "guest_token": guest_token("0711222333")}, format="json")
    assert r.status_code == 201, r.content
    pay = Payment.objects.get(pk=r.json()["payment_id"])
    assert pay.environment == "sandbox" and not pay.is_demo
    callback(daraja, pay, phone=254711222333)
    st = c.get(f"/api/v1/hotspot/portal/purchase/{r.json()['purchase_id']}/?token={r.json()['token']}").json()
    assert st["status"] == "paid" and st["voucher"]["code"]


def test_test_stk_push_from_settings_and_overview_report(daraja):
    r = daraja.fin.post("/api/v1/payments/mpesa-settings/stk-test/", {"phone": "0708374149", "amount": 1}, format="json")
    assert r.status_code == 200, r.content
    pay = Payment.objects.get(pk=r.json()["payment"]["id"])
    assert pay.environment == "sandbox" and daraja.stk_requests()[-1][2]["PartyA"] == "254708374149"
    callback(daraja, pay, phone=254708374149)
    pay.refresh_from_db()
    assert pay.status == "completed"
    ov = daraja.fin.get("/api/v1/payments/mpesa-overview/").json()
    assert ov["counts"]["successful"] >= 1 and Decimal(ov["collected"]["today"]) >= 1
    detail = daraja.fin.get(f"/api/v1/payments/payments/{pay.pk}/callbacks/").json()
    assert detail and "254708374149" not in str(detail)  # phone masked in the investigation view


def _age(pay, seconds=40):
    Payment.objects.filter(pk=pay.pk).update(created_at=timezone.now() - timedelta(seconds=seconds))


def test_waiting_screen_completes_payment_when_safaricom_message_is_lost(daraja):
    """Safaricom's confirmation never arrives: the customer's waiting screen asks Safaricom and the plan renews."""
    r = renew()
    pay = Payment.objects.get(pk=r.json()["id"])
    _age(pay)
    client = APIClient()
    client.force_authenticate(pay.customer.user)
    s = client.get(f"/api/v1/payments/payments/{pay.pk}/status/").json()
    assert s["status"] == "completed"
    pay.refresh_from_db()
    assert pay.verification_method in ("stk_query", "stk_query_missing_callback")


def test_waiting_screen_ignores_unclear_answers_but_ends_on_a_cancel(daraja):
    from django.core.cache import cache

    r = renew()
    pay = Payment.objects.get(pk=r.json()["id"])
    _age(pay)
    client = APIClient()
    client.force_authenticate(pay.customer.user)
    daraja.query[pay.checkout_request_id] = "4999"  # unclear sandbox answer: keep waiting for the confirmation
    assert client.get(f"/api/v1/payments/payments/{pay.pk}/status/").json()["status"] == "processing"
    cache.delete(f"pay-check:{pay.pk}")
    daraja.query[pay.checkout_request_id] = "1032"  # the customer cancelled the prompt
    assert client.get(f"/api/v1/payments/payments/{pay.pk}/status/").json()["status"] == "cancelled"


def test_wifi_guest_gets_code_even_if_safaricom_message_is_lost(daraja):
    from apps.hotspot.models import HotspotLocation

    loc = HotspotLocation.objects.get(slug="kitengela-mall")
    pkg = loc.packages.order_by("price").first()
    c = APIClient()
    r = c.post("/api/v1/hotspot/portal/purchase/", {"location": loc.slug, "package": pkg.id, "phone": "0711222555",
                                                    "guest_token": guest_token("0711222555")}, format="json")
    assert r.status_code == 201, r.content
    pay = Payment.objects.get(pk=r.json()["payment_id"])
    _age(pay)
    s = c.get(f"/api/v1/hotspot/portal/purchase/{r.json()['purchase_id']}/?token={r.json()['token']}").json()
    if "voucher" not in s:  # the code is issued right after the payment is saved; the next poll shows it
        s = c.get(f"/api/v1/hotspot/portal/purchase/{r.json()['purchase_id']}/?token={r.json()['token']}").json()
    assert s["payment_status"] == "completed" and s.get("voucher", {}).get("code")


def test_direct_checks_back_off_when_safaricom_rate_limits(daraja, monkeypatch):
    from apps.payments import services
    from apps.payments.mpesa import DarajaClient
    from apps.core.exceptions import IntegrationError

    r = renew()
    pay = Payment.objects.get(pk=r.json()["id"])
    _age(pay)
    pay.refresh_from_db()
    calls = []

    def limited(self, checkout):
        calls.append(checkout)
        raise IntegrationError("Safaricom asked NetPilot to slow down (too many checks); trying again shortly", kind="mpesa")

    monkeypatch.setattr(DarajaClient, "stk_query", limited)
    assert services.check_pending_now(pay) == "processing"
    cache.delete(f"pay-check:{pay.pk}")
    assert services.check_pending_now(pay) == "processing"
    assert len(calls) == 1  # paused after Safaricom's "too many requests"


def test_still_processing_answer_is_not_a_failure_within_the_prompt_minute(daraja):
    from apps.payments.services import verify_pending

    r = renew()
    pay = Payment.objects.get(pk=r.json()["id"])
    daraja.query[pay.checkout_request_id] = "4999"
    _age(pay, 60)
    pay.refresh_from_db()
    assert verify_pending(pay) == "processing"  # the prompt may still be on the phone


def test_customer_is_not_left_waiting_when_mpesa_never_answers_and_a_late_payment_still_counts(daraja):
    """No answer well after the prompt's minute (e.g. no prompt reached the phone): the customer is told at once
    that nothing was taken. If Safaricom later says it was paid, the payment still completes and the plan renews."""
    from apps.payments.services import NO_ANSWER, verify_pending
    from apps.payments.tasks import reconcile_pending_payments

    r = renew()
    pay = Payment.objects.get(pk=r.json()["id"])
    client = APIClient()
    client.force_authenticate(pay.customer.user)
    daraja.query[pay.checkout_request_id] = "4999"
    _age(pay, 200)
    s = client.get(f"/api/v1/payments/payments/{pay.pk}/status/").json()
    assert s["status"] == "timeout" and "no money was taken" in s["result"]
    pay.refresh_from_db()
    assert pay.result_code == NO_ANSWER
    daraja.query[pay.checkout_request_id] = "0"  # Safaricom finally reports it as paid
    reconcile_pending_payments()
    pay.refresh_from_db()
    assert pay.status == "completed" and pay.fulfilled_at


def test_late_confirmation_message_completes_a_payment_we_stopped_waiting_on(daraja):
    from apps.payments.services import give_up_waiting

    r = renew()
    pay = Payment.objects.get(pk=r.json()["id"])
    give_up_waiting(pay)
    assert callback(daraja, pay).status_code == 200
    pay.refresh_from_db()
    assert pay.status == "completed" and pay.mpesa_receipt == "SBX1A2B3C4"


def test_late_failure_reason_is_kept_after_we_stop_waiting(daraja):
    from apps.payments.services import give_up_waiting, verify_pending

    r = renew()
    pay = Payment.objects.get(pk=r.json()["id"])
    give_up_waiting(pay)
    daraja.query[pay.checkout_request_id] = "1"
    pay.refresh_from_db()
    assert verify_pending(pay) == "timeout"
    pay.refresh_from_db()
    assert "Not enough money" in pay.result_description


def test_customer_can_stop_waiting_and_send_a_fresh_prompt(daraja):
    r = renew()
    pay = Payment.objects.get(pk=r.json()["id"])
    client = APIClient()
    client.force_authenticate(pay.customer.user)
    assert client.post(f"/api/v1/payments/payments/{pay.pk}/stop-waiting/").status_code == 400  # too soon
    daraja.query[pay.checkout_request_id] = "4999"
    _age(pay, 30)
    assert client.post(f"/api/v1/payments/payments/{pay.pk}/stop-waiting/").json()["status"] == "timeout"
    r2 = renew()
    assert r2.status_code in (200, 201) and r2.json()["id"] != pay.pk and not r2.json().get("reused")
    other = APIClient()
    other.force_authenticate(Payment.objects.exclude(customer=pay.customer).exclude(customer=None).first().customer.user)
    assert other.post(f"/api/v1/payments/payments/{r2.json()['id']}/stop-waiting/").status_code in (403, 404)


def test_query_errors_dont_keep_the_customer_waiting_forever(daraja, monkeypatch):
    from apps.core.exceptions import IntegrationError
    from apps.payments import services
    from apps.payments.mpesa import DarajaClient

    r = renew()
    pay = Payment.objects.get(pk=r.json()["id"])

    def broken(self, checkout):
        raise IntegrationError("M-Pesa is not responding properly right now", kind="mpesa")

    monkeypatch.setattr(DarajaClient, "stk_query", broken)
    _age(pay, 200)
    pay.refresh_from_db()
    assert services.verify_pending(pay) == "timeout"


@pytest.mark.parametrize("code,status,words", [(2001, "failed", "Wrong M-Pesa PIN"), (1, "failed", "Not enough money"),
                                               (1032, "cancelled", "cancelled")])
def test_wrong_pin_or_no_balance_is_reported_at_once_in_plain_words(daraja, code, status, words):
    r = renew()
    pay = Payment.objects.get(pk=r.json()["id"])
    client = APIClient()
    client.force_authenticate(pay.customer.user)
    assert callback(daraja, pay, code=code).status_code == 200
    s = client.get(f"/api/v1/payments/payments/{pay.pk}/status/").json()
    assert s["status"] == status and words in s["result"]


def test_wrong_pin_is_found_within_seconds_even_without_safaricoms_message(daraja):
    r = renew()
    pay = Payment.objects.get(pk=r.json()["id"])
    _age(pay, 12)
    daraja.query[pay.checkout_request_id] = "2001"
    client = APIClient()
    client.force_authenticate(pay.customer.user)
    s = client.get(f"/api/v1/payments/payments/{pay.pk}/status/").json()
    assert s["status"] == "failed" and "Wrong M-Pesa PIN" in s["result"]


def test_wifi_guest_sees_the_reason_straight_away(daraja):
    from apps.hotspot.models import HotspotLocation

    loc = HotspotLocation.objects.get(slug="kitengela-mall")
    pkg = loc.packages.order_by("price").first()
    c = APIClient()
    r = c.post("/api/v1/hotspot/portal/purchase/", {"location": loc.slug, "package": pkg.id, "phone": "0711222666",
                                                    "guest_token": guest_token("0711222666")}, format="json")
    pay = Payment.objects.get(pk=r.json()["payment_id"])
    callback(daraja, pay, code=1)
    s = c.get(f"/api/v1/hotspot/portal/purchase/{r.json()['purchase_id']}/?token={r.json()['token']}").json()
    assert s["payment_status"] == "failed" and "Not enough money" in s["reason"]


def test_safaricom_web_page_instead_of_answer_fails_cleanly(daraja, monkeypatch):
    """Safaricom's gateway sometimes answers with an HTML page (blocked or maintenance): say so in plain words."""
    class _Html:
        status_code, text = 200, "<!DOCTYPE html><html><body>Request unsuccessful. Incapsula incident</body></html>"

        def json(self):
            raise ValueError("not json")

    real_post = daraja.post

    def post(url, json=None, **kw):
        if url.endswith("/processrequest"):
            return _Html()
        return real_post(url, json=json, **kw)

    monkeypatch.setattr(requests, "post", post)
    r = renew()
    body = r.json()
    pay = Payment.objects.filter(customer__user__email="john@demo.netpilot.co.ke").latest("created_at")
    assert pay.status == "failed" and "web page" in pay.result_description and "<" not in pay.result_description
    assert "DOCTYPE" not in str(body)
