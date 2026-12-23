"""The Wi-Fi sign-in page is limited per device, not per venue address (every customer at a venue shares one)."""
import pytest
from django.core.cache import cache
from rest_framework.test import APIClient


@pytest.fixture(autouse=True)
def _clear():
    cache.clear()
    yield
    cache.clear()


def _hit(mac, n, ip="41.90.10.10"):
    c = APIClient()
    codes = [c.post("/api/v1/hotspot/portal/login/", {"location": "nowhere", "code": "X", "mac": mac},
                    format="json", REMOTE_ADDR=ip, HTTP_X_FORWARDED_FOR=ip).status_code for _ in range(n)]
    return codes


@pytest.mark.django_db
def test_many_customers_at_one_venue_are_not_locked_out():
    # 10 phones behind the same venue address, 15 requests each = 150 requests in a minute: nobody is throttled.
    for i in range(10):
        assert 429 not in _hit(f"AA:BB:CC:00:00:{i:02d}", 15)


@pytest.mark.django_db
def test_one_device_hammering_is_still_stopped():
    codes = _hit("AA:BB:CC:00:00:99", 25)
    assert codes.count(429) >= 4
    # ...but the next phone at the venue still gets in.
    assert 429 not in _hit("AA:BB:CC:00:00:98", 3)


@pytest.mark.django_db
def test_a_crowded_market_is_not_capped():
    # 300 phones at one market, 10 requests each = 3,000 requests in a minute from one Starlink address.
    for i in range(300):
        assert 429 not in _hit(f"AA:BB:{i // 256:02X}:{i % 256:02X}:00:01", 10)


def test_router_script_is_sized_for_markets():
    from apps.hotspot.admin_api import HS_POOL, HS_UPGRADE
    import ipaddress
    first, rest = HS_POOL.split(",")
    count = 0
    for r in (first, rest):
        a, b = r.split("-")
        count += int(ipaddress.ip_address(b)) - int(ipaddress.ip_address(a)) + 1
    assert count > 4000
    net = ipaddress.ip_network("10.5.48.0/20")
    assert ipaddress.ip_address("10.5.50.1") in net and "10.5.50.1" not in HS_POOL.replace("10.5.50.10", "")
    assert any("lease-time=15m" in l for l in HS_UPGRADE)
