"""Dashboard: upload/download for each period and the Refresh online users button."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.hotspot.models import HotspotSession
from apps.network.models import Router

from .conftest import login
from .test_hotspot_reuse import _sold, _venue

pytestmark = pytest.mark.django_db
O = "/api/v1/ops"


def test_usage_has_upload_and_download_for_day_week_month(seeded):
    loc = _venue()
    v = _sold(loc)
    HotspotSession.objects.create(voucher=v, location=loc, mac_address="AA:BB:CC:00:00:01", started_at=timezone.now(),
                                  expires_at=timezone.now() + timedelta(hours=1), status="active",
                                  bytes_in=2_000_000, bytes_out=9_000_000)
    d = login("owner@demo.netpilot.co.ke").get(f"{O}/reports/dashboard/").json()
    for key in ("usage_today", "usage_week_total", "usage_month_total"):
        t = d[key]
        assert t["total"] == t["upload"] + t["download"]
        assert t["download"] >= 9_000_000 and t["upload"] >= 2_000_000, key  # router "out" = guest download
    today = d["usage_week"][-1]
    assert today["bytes"] == today["upload"] + today["download"] and today["download"] >= 9_000_000
    assert len(d["usage_week"]) == 7 and len(d["usage_month"]) == 30


def test_refresh_online_users(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    r = owner.post(f"{O}/reports/refresh-online/", {}, format="json")
    assert r.status_code == 200
    body = r.json()
    assert body["checked"] + len(body["failed"]) == Router.objects.filter(is_managed=True).count()
    one = Router.objects.filter(is_managed=True).first()
    assert owner.post(f"{O}/reports/refresh-online/", {"router": one.id}, format="json").json()["checked"] <= 1
    assert login("customer@demo.netpilot.co.ke").post(f"{O}/reports/refresh-online/", {}, format="json").status_code == 403
    assert owner.post(f"{O}/reports/nope/", {}, format="json").status_code == 400
