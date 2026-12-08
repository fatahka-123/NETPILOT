"""Speedtest by Ookla in the portals: settings, saving results, comparing with the plan, who sees what."""
import pytest
from rest_framework.test import APIClient

from apps.core.models import SystemSetting
from apps.quality.models import SpeedTest

from .conftest import login

pytestmark = pytest.mark.django_db


def test_ookla_page_address_comes_from_settings_and_only_https(seeded):
    c = APIClient()
    assert c.get("/api/v1/quality/speedtest/config/").json()["ookla_url"] == ""
    SystemSetting.objects.update_or_create(key="speedtest.ookla_url", defaults={"value": "https://netpilot.speedtestcustom.com",
                                                                                "category": "network"})
    assert c.get("/api/v1/quality/speedtest/config/").json()["ookla_url"] == "https://netpilot.speedtestcustom.com"
    SystemSetting.objects.filter(key="speedtest.ookla_url").update(value="javascript:alert(1)")
    assert c.get("/api/v1/quality/speedtest/config/").json()["ookla_url"] == ""


def test_ookla_page_address_can_come_from_the_environment(seeded, monkeypatch):
    monkeypatch.setenv("SPEEDTEST_OOKLA_URL", "https://netpilot.speedtestcustom.com")
    assert APIClient().get("/api/v1/quality/speedtest/config/").json()["ookla_url"] == "https://netpilot.speedtestcustom.com"
    monkeypatch.setenv("SPEEDTEST_OOKLA_URL", "http://insecure.example.com")
    assert APIClient().get("/api/v1/quality/speedtest/config/").json()["ookla_url"] == ""


def test_customer_saves_ookla_result_and_sees_it_against_the_plan(seeded):
    c = login("customer@demo.netpilot.co.ke")
    r = c.post("/api/v1/quality/speed-tests/", {"download_mbps": 9.5, "upload_mbps": 3.1, "latency_ms": 38, "source": "ookla",
                                                "connection_type": "wifi"}, format="json")
    assert r.status_code == 201, r.content
    body = r.json()
    assert body["source"] == "ookla" and body["account_number"]
    if body["package_download_mbps"]:
        assert body["percent_of_plan"] == round(9.5 / body["package_download_mbps"] * 100)
    assert c.post("/api/v1/quality/speed-tests/", {"download_mbps": -1, "upload_mbps": 1, "latency_ms": 1},
                  format="json").status_code == 400


def test_technician_files_a_test_under_the_customer_they_are_installing(seeded):
    from apps.customers.models import Customer

    cust = Customer.objects.filter(user__email="customer@demo.netpilot.co.ke").first()
    t = login("tech@demo.netpilot.co.ke")
    r = t.post("/api/v1/quality/speed-tests/", {"download_mbps": 20, "upload_mbps": 5, "latency_ms": 30, "source": "ookla",
                                                "account_number": cust.account_number, "note": "At installation"}, format="json")
    assert r.status_code == 201, r.content
    assert r.json()["account_number"] == cust.account_number
    assert t.post("/api/v1/quality/speed-tests/", {"download_mbps": 20, "upload_mbps": 5, "latency_ms": 30,
                                                   "account_number": "NOPE999"}, format="json").status_code == 400


def test_customers_only_see_their_own_tests_and_network_staff_see_all(seeded):
    a = login("customer@demo.netpilot.co.ke")
    a.post("/api/v1/quality/speed-tests/", {"download_mbps": 5, "upload_mbps": 1, "latency_ms": 20}, format="json")
    b = login("business@demo.netpilot.co.ke")
    b.post("/api/v1/quality/speed-tests/", {"download_mbps": 6, "upload_mbps": 1, "latency_ms": 20}, format="json")
    mine = a.get("/api/v1/quality/speed-tests/").json()
    rows = mine.get("results", mine)
    assert rows and all(r["user"] == rows[0]["user"] for r in rows)
    noc = login("noc@demo.netpilot.co.ke").get("/api/v1/quality/speed-tests/").json()
    assert (noc.get("count") or len(noc.get("results", noc))) >= SpeedTest.objects.count() >= 2
