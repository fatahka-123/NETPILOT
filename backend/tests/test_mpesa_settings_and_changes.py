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
    assert body["secrets"]["consumer_key"]["set"] is True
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
