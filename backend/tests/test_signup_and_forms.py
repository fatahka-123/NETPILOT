"""Sign-up (self-service and staff), and forms that send blank boxes as null."""
import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from .conftest import login

BASE = {"first_name": "Amina", "last_name": "Wanjiru", "customer_type": "residential", "accept_privacy": True}


@pytest.fixture(autouse=True)
def _no_throttle():
    cache.clear()


def register(**over):
    return APIClient().post("/api/v1/accounts/register/", {**BASE, **over}, format="json")


def new_customer():
    r = register(email="amina@example.com", phone="0733 111 222", password="Kahawa-Sukari-2026")
    assert r.status_code == 201, r.content
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.json()['access']}")
    return c


def test_self_signup_works_and_new_customer_portal_loads(roles):
    c = new_customer()
    me = c.get("/api/v1/customers/customers/").json()
    rows = me.get("results", me)
    assert rows and rows[0]["account_number"]
    for path in ["/quality/health-score/", "/quality/history/", "/cloud/account/", "/cloud/folders/",
                 "/network/incidents/status_page/", "/payments/paybill/", "/academy/threads/"]:
        assert c.get("/api/v1" + path).status_code == 200, path
    assert c.get("/api/v1/quality/health-score/").json()["has_subscription"] is False


def test_weak_password_explains_itself(roles):
    r = register(email="weak@example.com", phone="0733111333", password="12345678")
    assert r.status_code == 400
    assert "password" in r.json() and r.json()["password"]


def test_duplicate_email_and_phone_are_rejected_clearly(roles):
    new_customer()
    r = register(email="AMINA@example.com", phone="0733999888", password="Kahawa-Sukari-2026")
    assert r.status_code == 400 and "email" in r.json()
    r = register(email="other@example.com", phone="+254733111222", password="Kahawa-Sukari-2026")
    assert r.status_code == 400 and "phone" in r.json()


def test_staff_can_register_customer_with_blank_optional_boxes(seeded):
    c = login("sales@demo.netpilot.co.ke")
    r = c.post("/api/v1/customers/customers/", {
        "first_name": "Walk", "last_name": "In", "email": "walkin@example.com", "phone": "0745123456",
        "customer_type": "residential", "business_name": None, "address_line": None, "town": None,
        "latitude": None, "longitude": None, "gps_consent": False}, format="json")
    assert r.status_code == 201, r.content
    assert r.json()["account_number"]


def test_blank_numbers_use_defaults_instead_of_errors(seeded):
    c = login("owner@demo.netpilot.co.ke")
    assert c.post("/api/v1/payments/reconciliations/", {"days": None}, format="json").status_code == 201
    assert c.get("/api/v1/network/routers/", {"hours": "abc"}).status_code == 200
    r = c.post("/api/v1/support/tickets/", {"subject": "Slow", "description": "Evening slowness", "category": None,
                                            "priority": None, "channel": None}, format="json")
    assert r.status_code in (201, 400) and "may not be null" not in r.content.decode()


def test_missing_owner_is_a_clear_400_not_a_crash(seeded):
    c = login("noc@demo.netpilot.co.ke")
    for path in ["/home/wifi-requests/", "/home/wifi-surveys/"]:
        r = c.post("/api/v1" + path, {}, format="json")
        assert r.status_code == 400, (path, r.status_code)
    # staff creating a personal record owns it
    owner = login("owner@demo.netpilot.co.ke")
    assert owner.post("/api/v1/careers/alerts/", {"keywords": "network"}, format="json").status_code == 201


def test_sales_agent_sees_customers_they_registered(seeded):
    c = login("sales@demo.netpilot.co.ke")
    r = c.post("/api/v1/customers/customers/", {"first_name": "Mama", "last_name": "Mboga", "email": "mboga@example.com",
                                                "phone": "0745999000", "customer_type": "residential"}, format="json")
    assert r.status_code == 201, r.content
    rows = c.get("/api/v1/customers/customers/").json()
    rows = rows.get("results", rows)
    assert "mboga@example.com" in [x["email"] for x in rows]
