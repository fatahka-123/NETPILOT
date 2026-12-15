"""Check a home customer's speed from the router side: live speed, the router's limit vs the plan, line quality."""
import pytest

from apps.network import speedcheck
from apps.network.models import PPPoEAccount

from .conftest import login

pytestmark = pytest.mark.django_db


def _active_account():
    return (PPPoEAccount.objects.filter(subscription__status="active", router__isnull=False)
            .select_related("subscription__customer").first())


def test_rates_are_read_like_routeros_writes_them():
    assert speedcheck._mbps("10M") == 10 and speedcheck._mbps("512k") == 0.51 and speedcheck._mbps("2500000") == 2.5
    assert speedcheck._pair("5M/10M") == (10.0, 5.0)  # upload/download → (download, upload)
    assert speedcheck._pair("5M/10M 8M/15M") == (10.0, 5.0)


def test_staff_see_live_speed_limit_and_line(seeded):
    acct = _active_account()
    acct.is_enabled = True
    acct.save(update_fields=["is_enabled"])
    c = login("support@demo.netpilot.co.ke")
    r = c.get(f"/api/v1/network/speed-check/?customer={acct.subscription.customer_id}")
    assert r.status_code == 200
    d = r.json()
    assert d["session"]["online"] and d["live"]["download_mbps"] >= 0
    assert d["limit"]["source"] == "router" and d["limit"]["matches_plan"] is True
    assert d["line"]["avg_ms"] is not None and any(v["tone"] == "ok" for v in d["verdict"])


def test_wrong_speed_on_router_is_flagged(seeded):
    acct = _active_account()
    acct.is_enabled = True
    acct.applied_rate = "1M/2M"  # router limited to 2 Mbps, plan is faster
    acct.save(update_fields=["is_enabled", "applied_rate"])
    d = speedcheck.customer_speed(acct.subscription.customer)
    assert d["limit"]["matches_plan"] is False
    assert any(v["tone"] == "error" and "Sync" in v["text"] for v in d["verdict"])


def test_customers_cannot_use_it(seeded):
    acct = _active_account()
    c = login("customer@demo.netpilot.co.ke")
    assert c.get(f"/api/v1/network/speed-check/?customer={acct.subscription.customer_id}").status_code == 403


def test_fast_live_reading_and_customer_device_tests(seeded):
    from apps.quality.models import SpeedTest

    acct = _active_account()
    acct.is_enabled = True
    acct.save(update_fields=["is_enabled"])
    cust = acct.subscription.customer
    SpeedTest.objects.create(subscription=acct.subscription, download_mbps=8.2, upload_mbps=3.1, latency_ms=21,
                             package_download_mbps=10, connection_type="wifi")
    c = login("support@demo.netpilot.co.ke")
    live = c.get(f"/api/v1/network/speed-check/?customer={cust.pk}&part=live").json()
    assert live["download_mbps"] >= 0 and "upload_mbps" in live
    tests = c.get(f"/api/v1/network/speed-check/?customer={cust.pk}&part=tests").json()["device_tests"]
    assert tests[0]["download_mbps"] == 8.2 and tests[0]["percent_of_plan"] == 82
    full = c.get(f"/api/v1/network/speed-check/?customer={cust.pk}&ping=0").json()
    assert full["device_tests"][0]["id"] == tests[0]["id"]
