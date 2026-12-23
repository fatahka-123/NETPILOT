"""Data usage: Wi-Fi codes in use today count today; one row per code; 07… search; who may see it."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.catalog.models import Product
from apps.hotspot.models import HotspotLocation, HotspotSession, Voucher

from .conftest import login

pytestmark = pytest.mark.django_db
U = "/api/v1/ops/reports/data-usage/"


def _code(phone, started_days_ago, macs, mb):
    loc = HotspotLocation.objects.get(slug="kitengela-mall")
    now = timezone.now()
    v = Voucher.objects.create(code=Voucher.new_code(), password="x", product=Product.objects.filter(category="hotspot").first(),
                               location=loc, status="active", phone=phone, first_used_at=now - timedelta(days=started_days_ago),
                               expires_at=now + timedelta(days=5))
    for m in macs:
        HotspotSession.objects.create(voucher=v, location=loc, phone=phone, mac_address=m, status="active",
                                      started_at=now - timedelta(days=started_days_ago), expires_at=v.expires_at,
                                      bytes_out=mb * 1_000_000, bytes_in=mb * 100_000)
    return v


def test_wifi_code_in_use_today_counts_today_once(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    v = _code("254799600111", 3, ["AA:BB:CC:60:00:01", "AA:BB:CC:60:00:02"], 200)
    rows = [r for r in owner.get(U, {"period": "daily"}).json()["results"] if r["username"] == v.code]
    assert len(rows) == 1 and rows[0]["devices"] == 2
    assert rows[0]["download"] == 400_000_000 and rows[0]["upload"] == 40_000_000  # bytes-out = to the phone
    assert rows[0]["status"] == "online"


def test_search_finds_phone_typed_as_07_and_totals_split(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    v = _code("254799600222", 0, ["AA:BB:CC:60:00:03"], 10)
    for q in ("0799600222", "0799 600 222", "+254799600222", v.code.lower()):
        assert [r for r in owner.get(U, {"period": "monthly", "q": q}).json()["results"] if r["username"] == v.code], q
    d = owner.get(U, {"period": "monthly"}).json()
    assert d["totals"]["users"] == d["totals"]["home"] + d["totals"]["wifi"] == d["count"]
    assert all(r.get("customer_id") for r in d["results"] if r["kind"] == "plan")


def test_who_can_see_data_usage(seeded):
    for who, ok in (("tech", 200), ("noc", 200), ("finance", 200), ("support", 200), ("customer", 403)):
        assert login(f"{who}@demo.netpilot.co.ke").get(U, {"period": "weekly"}).status_code == ok, who
