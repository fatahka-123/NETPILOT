"""M-Pesa settings from Pay & Finance, package-change amounts, and sessions that end cleanly."""
from datetime import timedelta

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from .conftest import login


@pytest.fixture(autouse=True)
def _no_throttle():
    cache.clear()


def test_paybill_setting_reaches_every_customer_immediately(seeded):
    fin = login("finance@demo.netpilot.co.ke")
    r = fin.put("/api/v1/payments/mpesa-settings/", {"paybill_number": "4 123 456", "account_name": "NETPILOT LTD",
                                                    "consumer_key": "ck-123456789", "mode": "demo"}, format="json")
    assert r.status_code == 200, r.content
    body = r.json()
    assert body["paybill_number"] == "4123456"
    assert "ck-123456789" not in r.content.decode()  # secrets never come back
    assert body["environments"]["live"]["secrets"]["consumer_key"]["set"] is True
    for who in ("john", "business"):
        info = login(f"{who}@demo.netpilot.co.ke").get("/api/v1/payments/paybill/").json()
        assert info["business_number"] == "4123456"
        assert "Business number: 4123456" in info["steps"]


def test_mpesa_settings_validation_and_permissions(seeded):
    fin = login("finance@demo.netpilot.co.ke")
    assert fin.put("/api/v1/payments/mpesa-settings/", {"paybill_number": "12ab"}, format="json").status_code == 400
    r = fin.put("/api/v1/payments/mpesa-settings/", {"mode": "live", "paybill_number": "4123456"}, format="json")
    assert r.status_code == 400 and "passkey" in r.content.decode()  # can't go live without keys
    assert login("john@demo.netpilot.co.ke").get("/api/v1/payments/mpesa-settings/").status_code == 403
    assert login("support@demo.netpilot.co.ke").put("/api/v1/payments/mpesa-settings/", {}, format="json").status_code == 403
    ok = fin.post("/api/v1/payments/mpesa-settings/test/")
    assert ok.status_code == 200 and ok.json()["ok"]


def test_saved_callback_token_is_the_one_checked(seeded):
    fin = login("finance@demo.netpilot.co.ke")
    fin.put("/api/v1/payments/mpesa-settings/", {"paybill_number": "4123456"}, format="json")
    from apps.payments.mpesa_settings import mpesa_config

    token = mpesa_config().secrets["callback_token"]
    r = APIClient().post(f"/api/v1/payments/mpesa/callback/c2b-validation/{token}/", {"BillRefNumber": "X"}, format="json")
    assert r.status_code == 200


def _john_sub():
    from apps.customers.models import Customer
    from apps.subscriptions.services import home_subscription

    return home_subscription(Customer.objects.get(user__email="john@demo.netpilot.co.ke"))


def test_every_package_shows_top_up_or_saving(seeded):
    sub = _john_sub()
    opts = login("john@demo.netpilot.co.ke").get(f"/api/v1/subscriptions/subscriptions/{sub.pk}/change_options/").json()
    assert opts
    names = [q["new_package"]["name"] for q in opts]
    assert not any(n.startswith(("Business", "School")) for n in names)  # home customers see home packages
    for q in opts:
        if q["kind"] == "upgrade":
            assert int(q["amount_due"]) > 0 and float(q["extra_per_period"]) > 0
        else:
            assert q["amount_due"] == "0" and float(q["saving_per_period"]) >= 0
            assert "save KES" in q["explanation"]


def test_weekly_vs_monthly_saving_is_like_for_like(seeded):
    from apps.catalog.models import Product
    from apps.subscriptions.services import quote_package_change

    sub = _john_sub()
    weekly = Product.objects.filter(category="internet", billing_period="week").first()
    if not weekly:
        pytest.skip("no weekly package in demo data")
    q = quote_package_change(sub, weekly)
    expected = round(float(weekly.price) * 30 / 7 - float(sub.package.price))  # cost over a 30-day month
    assert q["period"] == "month" and abs(float(q["price_difference"]) - expected) <= 1


def test_lapsed_switch_shows_price_difference(seeded):
    from apps.catalog.models import Product
    from apps.subscriptions.services import quote_package_change

    sub = _john_sub()
    sub.status, sub.expires_at = "expired", timezone.now() - timedelta(days=1)
    sub.save()
    from apps.subscriptions.services import audience_fits

    other = next(p for p in Product.objects.filter(category="internet", billing_period="month", is_active=True)
                 .exclude(pk=sub.package_id).exclude(price=sub.package.price) if audience_fits(p, sub.customer))
    q = quote_package_change(sub, other)
    assert q["kind"] == "switch" and ("less than" in q["explanation"] or "more than" in q["explanation"])
    assert q["price_difference"] != "0"


def test_token_from_before_an_account_existed_is_refused(roles):
    from apps.accounts.models import User
    from rest_framework_simplejwt.tokens import RefreshToken

    u = User.objects.create_user(email="old@example.com", password="Kahawa-Sukari-2026", role="residential_customer")
    stale = RefreshToken.for_user(u)
    User.objects.filter(pk=u.pk).update(date_joined=timezone.now() + timedelta(minutes=5))  # account re-created later
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {stale.access_token}")
    assert c.get("/api/v1/accounts/me/").status_code == 401
    assert APIClient().post("/api/v1/accounts/refresh/", {"refresh": str(stale)}, format="json").status_code == 401


def test_demo_mode_saves_with_the_sites_own_address(seeded, settings):
    settings.PUBLIC_SITE_URL = "http://localhost:3000"
    fin = login("finance@demo.netpilot.co.ke")
    r = fin.put("/api/v1/payments/mpesa-settings/", {"paybill_number": "4123456", "callback_base_url": "http://localhost:3000",
                                                    "mode": "demo"}, format="json")
    assert r.status_code == 200, r.content
    r = fin.put("/api/v1/payments/mpesa-settings/", {"mode": "sandbox", "consumer_key": "k", "consumer_secret": "s",
                                                    "passkey": "p"}, format="json")
    assert r.status_code == 400 and "https" in r.content.decode()


class _Resp:
    def __init__(self, data, status=200):
        self._d, self.status_code, self.text = data, status, str(data)

    def json(self):
        return self._d


def _fake_daraja(monkeypatch, calls):
    import requests

    def fake_get(url, auth=None, timeout=None, **kw):
        calls.append(("GET", url, None))
        return _Resp({"access_token": "tok", "expires_in": "3599"})

    def fake_post(url, json=None, timeout=None, headers=None, **kw):
        calls.append(("POST", url, json))
        if url.endswith("/stkpushquery/v1/query"):
            return _Resp({"ResponseCode": "0", "ResultCode": "0", "ResultDesc": "The service request is processed successfully."})
        return _Resp({"MerchantRequestID": "m1", "CheckoutRequestID": "ws_CO_TEST1", "ResponseCode": "0",
                      "ResponseDescription": "Success. Request accepted for processing", "CustomerMessage": "Success"})

    monkeypatch.setattr(requests, "get", fake_get)
    monkeypatch.setattr(requests, "post", fake_post)


def test_sandbox_setup_and_test_stk_push(seeded, monkeypatch, settings):
    import base64

    settings.PUBLIC_SITE_URL = "https://netpilot-test.onrender.com"
    calls = []
    _fake_daraja(monkeypatch, calls)
    fin = login("finance@demo.netpilot.co.ke")
    r = fin.post("/api/v1/payments/mpesa-settings/sandbox-defaults/")
    assert r.status_code == 200 and r.json()["settings"]["environments"]["sandbox"]["shortcode"] == "174379"
    r = fin.put("/api/v1/payments/mpesa-settings/", {"mode": "sandbox", "consumer_key": "sandbox-key-123",
                                                    "consumer_secret": "sandbox-secret-456"}, format="json")
    assert r.status_code == 200, r.content
    assert fin.post("/api/v1/payments/mpesa-settings/test/").json()["ok"]
    r = fin.post("/api/v1/payments/mpesa-settings/stk-test/", {"phone": "0708374149", "amount": 1}, format="json")
    assert r.status_code == 200, r.content
    pay = r.json()["payment"]
    assert pay["status"] == "processing" and not pay["is_demo"]
    stk = [c for c in calls if c[0] == "POST" and c[1].endswith("/mpesa/stkpush/v1/processrequest")][-1]
    assert stk[1].startswith("https://sandbox.safaricom.co.ke")
    body = stk[2]
    assert body["BusinessShortCode"] == "174379" and body["PartyB"] == "174379"
    assert body["TransactionType"] == "CustomerPayBillOnline" and body["Amount"] == 1 and body["PartyA"] == "254708374149"
    assert body["CallBackURL"].startswith("https://netpilot-test.onrender.com/api/v1/payments/pay/notify/stk/")
    assert len(body["Timestamp"]) == 14
    from apps.payments.mpesa_settings import SANDBOX
    assert base64.b64decode(body["Password"]).decode() == f"174379{SANDBOX['passkey']}{body['Timestamp']}"
    # Safaricom's callback completes the test payment
    from apps.payments.mpesa_settings import mpesa_config

    token = mpesa_config().secrets["callback_token"]
    cb = {"Body": {"stkCallback": {"MerchantRequestID": "m1", "CheckoutRequestID": "ws_CO_TEST1", "ResultCode": 0,
                                   "ResultDesc": "The service request is processed successfully.",
                                   "CallbackMetadata": {"Item": [{"Name": "Amount", "Value": 1},
                                                                 {"Name": "MpesaReceiptNumber", "Value": "TKT123ABC"},
                                                                 {"Name": "PhoneNumber", "Value": 254708374149}]}}}}
    assert APIClient().post(f"/api/v1/payments/mpesa/callback/stk/{token}/", cb, format="json").status_code == 200
    st = fin.get(f"/api/v1/payments/payments/{pay['id']}/status/").json()
    assert st["status"] == "completed" and st["receipt"] == "TKT123ABC", st


def test_till_prompts_use_store_number(seeded, monkeypatch, settings):
    settings.PUBLIC_SITE_URL = "https://netpilot-test.onrender.com"
    calls = []
    _fake_daraja(monkeypatch, calls)
    fin = login("finance@demo.netpilot.co.ke")
    r = fin.put("/api/v1/payments/mpesa-settings/", {"mode": "live", "transaction_type": "CustomerBuyGoodsOnline",
                                                    "paybill_number": "5123456", "store_number": "7123456",
                                                    "consumer_key": "k", "consumer_secret": "s", "passkey": "p"}, format="json")
    assert r.status_code == 200, r.content
    fin.post("/api/v1/payments/mpesa-settings/stk-test/", {"phone": "0712345678", "amount": 2}, format="json")
    body = [c for c in calls if c[0] == "POST" and "stkpush" in c[1]][-1][2]
    assert body["BusinessShortCode"] == "7123456" and body["PartyB"] == "5123456"
    assert body["TransactionType"] == "CustomerBuyGoodsOnline"
    assert [c for c in calls if "stkpush" in c[1]][-1][1].startswith("https://api.safaricom.co.ke")


def test_saved_settings_are_copied_to_render(seeded, monkeypatch):
    import requests

    monkeypatch.setenv("RENDER_API_KEY", "rnd_test")
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-test")
    puts = []
    monkeypatch.setattr(requests, "put", lambda url, json=None, timeout=None, headers=None: (puts.append((url, json)), _Resp({}))[1])
    fin = login("finance@demo.netpilot.co.ke")
    r = fin.put("/api/v1/payments/mpesa-settings/", {"paybill_number": "4123456", "passkey": "pk-1"}, format="json")
    assert r.json()["persisted"]["ok"]
    sent = {u.rsplit("/", 1)[-1]: j["value"] for u, j in puts}
    assert sent["MPESA_LIVE_SHORTCODE"] == "4123456" and sent["MPESA_LIVE_PASSKEY"] == "pk-1"
    assert "MPESA_SANDBOX_PASSKEY" not in sent  # nothing saved for sandbox, so nothing sent
    assert all(u.startswith("https://api.render.com/v1/services/srv-test/env-vars/") for u, _ in puts)


def test_environment_values_apply_after_a_reset(seeded, settings):
    """After a restart the database only has the empty placeholder row: the server environment wins."""
    settings.MPESA = {**settings.MPESA, "MODE": "sandbox", "SHORTCODE": "174379", "ACCOUNT_NAME": "NETPILOT LTD"}
    from apps.core.integrations import integration_mode

    assert integration_mode("mpesa") == "sandbox"
    info = login("john@demo.netpilot.co.ke").get("/api/v1/payments/paybill/").json()
    assert info["business_number"] == "174379" and info["account_name"] == "NETPILOT LTD" and info["mode"] == "sandbox"


def test_callback_urls_avoid_words_safaricom_rejects():
    """Daraja rejects C2B register URLs containing e.g. 'mpesa' or 'safaricom' (Bad Request - Invalid ValidationURL)."""
    from apps.payments.mpesa import DarajaClient

    client = DarajaClient.__new__(DarajaClient)
    client.callback_base = "https://netpilot-test.onrender.com"
    client.callback_token = "0123abcd" * 8
    for kind in ("stk", "c2b-confirmation", "c2b-validation", "reversal"):
        url = client.callback_url(kind).lower()
        for banned in ("mpesa", "m-pesa", "safaricom", "exec", "cmd", "sql", "query"):
            assert banned not in url, (kind, banned)


def test_failed_test_never_switches_away_from_the_server_environment(seeded, settings, monkeypatch):
    """A failed 'Test connection' used to make the database row win, quietly switching payments to demo."""
    import requests

    settings.MPESA = {**settings.MPESA, "MODE": "sandbox"}
    settings.MPESA_ENVIRONMENTS = {**settings.MPESA_ENVIRONMENTS,
                                   "sandbox": {**settings.MPESA_ENVIRONMENTS["sandbox"], "CONSUMER_KEY": "k", "CONSUMER_SECRET": "s"}}
    settings.PUBLIC_SITE_URL = "https://np-test.example.com"
    monkeypatch.setattr(requests, "get", lambda *a, **k: _Resp({"errorMessage": "Invalid credentials"}, 400))
    fin = login("finance@demo.netpilot.co.ke")
    assert fin.post("/api/v1/payments/mpesa-settings/test/", {"environment": "sandbox"}, format="json").status_code == 400
    from apps.core.integrations import integration_mode

    assert integration_mode("mpesa") == "sandbox"
    body = fin.get("/api/v1/payments/mpesa-settings/").json()
    assert body["mode"] == "sandbox" and body["mode_source"] == "server settings"
    # Saving other fields keeps the server setting in charge; choosing an environment on the page overrides it.
    fin.put("/api/v1/payments/mpesa-settings/", {"account_name": "NETPILOT"}, format="json")
    assert integration_mode("mpesa") == "sandbox"
    fin.put("/api/v1/payments/mpesa-settings/", {"mode": "demo"}, format="json")
    assert integration_mode("mpesa") == "demo"
