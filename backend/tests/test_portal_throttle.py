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
