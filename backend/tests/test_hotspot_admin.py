"""Admin → Public hotspot: every module, the new-location flow, data bundles and staff disconnects."""
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.hotspot import services
from apps.hotspot.models import HotspotLocation, HotspotPurchase, HotspotSession, Voucher
from apps.network import mikrotik, radius

from .conftest import login

pytestmark = pytest.mark.django_db
H = "/api/v1/hotspot/admin"


@pytest.fixture
def owner(seeded):
    return login("owner@demo.netpilot.co.ke")


@pytest.fixture
def router_calls(monkeypatch):
    calls = []
    state = {"active": []}

    def fake(router, method, *args, **kwargs):
        calls.append((method, args, kwargs))
        if method == "active_hotspot":
            return state["active"]
        return {}

    monkeypatch.setattr(mikrotik, "call", fake)
    return calls, state


def test_every_module_answers(owner):
    for path in ("overview/", "revenue/?period=daily", "revenue/?period=weekly", "revenue/?period=monthly", "payments/",
                 "subscribers/", "sessions/", "expired/", "packages/", "monitoring/", "setup-checklist/"):
        r = owner.get(f"{H}/{path}")
        assert r.status_code == 200, (path, r.status_code, r.content[:200])
    o = owner.get(f"{H}/overview/").json()
    for k in ("active_customers", "revenue_today", "active_locations", "purchases_today", "recent", "last_7_days"):
        assert k in o
    assert len(o["last_7_days"]) == 7


def test_customers_and_unrelated_staff_are_kept_out(seeded):
    assert login("john@demo.netpilot.co.ke").get(f"{H}/overview/").status_code == 403
    assert APIClient().get(f"{H}/overview/").status_code == 401


def test_phone_numbers_are_masked(owner):
    loc = HotspotLocation.objects.first()
    HotspotPurchase.objects.create(location=loc, product=loc.packages.first(), phone="254712345321", amount=20, status="paid")
    rows = owner.get(f"{H}/overview/").json()["recent"]
    assert rows[0]["customer"] == "0712***321"
    assert "254712345321" not in str(owner.get(f"{H}/payments/").json())


def test_new_location_with_router_and_packages_is_live_immediately(owner):
    pkgs = owner.get(f"{H}/packages/").json()["results"]
    chosen = [pkgs[0]["id"], pkgs[1]["id"]]
    r = owner.post(f"{H}/locations/setup/", {
        "name": "Thika Road Stage", "address": "Roysambu stage, Thika Road", "venue_type": "transport", "free_minutes": 10,
        "packages": chosen, "new_router": {"name": "ROYSAMBU-hAP", "host": "10.20.0.5", "api_username": "netpilot",
                                           "api_password": "S3cret-Router-Pass", "method": "radius"}}, format="json")
    assert r.status_code == 201, r.content
    out = r.json()
    assert out["slug"] == "thika-road-stage" and out["router"] == "ROYSAMBU-hAP"
    portal = APIClient().get(f"/api/v1/hotspot/portal/{out['slug']}/").json()
    assert {p["id"] for p in portal["packages"]} == set(chosen)  # customers at the new location see them now
    from apps.network.models import Router

    rt = Router.objects.get(name="ROYSAMBU-hAP")
    assert rt.api_password == "S3cret-Router-Pass" and rt._api_password != "S3cret-Router-Pass"  # stored encrypted
    routers = owner.get("/api/v1/network/routers/").json()
    assert "S3cret-Router-Pass" not in str(routers)  # never sent to the browser
    assert "S3cret-Router-Pass" not in str(owner.get(f"{H}/monitoring/").json())


def test_router_script_and_login_page(owner):
    loc = HotspotLocation.objects.get(slug="kitengela-mall")
    s = owner.get(f"{H}/locations/{loc.id}/router-script/").content.decode()
    for must in ("/ip hotspot add", "walled-garden add dst-host=api.safaricom.co.ke", "dns-name=wifi.login",
                 "/ip dhcp-server add", "/radius add service=hotspot", "/user add name=netpilot group=netpilot"):
        assert must in s, must
    assert "password=<CHOOSE-A-STRONG-PASSWORD>" in s  # never a real password
    page = owner.get(f"{H}/locations/{loc.id}/router-script/?file=login").content.decode()
    assert f"/wifi/{loc.slug}?mac=$(mac-esc)" in page and "link-login-only" in page


def test_create_package_and_edit_bandwidth(owner, router_calls):
    calls, _ = router_calls
    loc = HotspotLocation.objects.get(slug="kitengela-mall")
    r = owner.post(f"{H}/packages/", {"name": "Wi-Fi 500 MB", "price": 25, "minutes": 1440, "download_mbps": 8,
                                      "upload_mbps": 3, "data_cap_mb": 500, "devices": 1, "locations": [loc.id]}, format="json")
    assert r.status_code == 201, r.content
    pid = r.json()["id"]
    assert r.json()["data_cap_mb"] == 500 and r.json()["locations"][0]["id"] == loc.id
    loc.router.provisioning_method = "api"
    loc.router.save()
    r = owner.patch(f"{H}/packages/{pid}/", {"download_mbps": 10, "devices": 2}, format="json")
    assert r.status_code == 200 and r.json()["rate_limit"].startswith("3M/10M")
    assert any(c[0] == "ensure_hotspot_profile" for c in calls)  # new speed pushed to the router


def _session(loc, product, *, minutes_ago=5, phone="254700000111"):
    v = Voucher.objects.create(code=Voucher.new_code(), password="abc", product=product, location=loc, status="active",
                               first_used_at=timezone.now() - timedelta(minutes=minutes_ago),
                               expires_at=timezone.now() + timedelta(minutes=55))
    s = HotspotSession.objects.create(voucher=v, location=loc, phone=phone, started_at=v.first_used_at,
                                      expires_at=v.expires_at, status="active")
    return v, s


def test_data_bundle_is_sent_to_router_and_radius(seeded, router_calls, monkeypatch):
    calls, _ = router_calls
    sent = {}
    monkeypatch.setattr(radius, "upsert_user", lambda *a, **k: sent.update(k))
    loc = HotspotLocation.objects.get(slug="kitengela-mall")
    p = loc.packages.first()
    p.internet.data_cap_mb = 500
    p.internet.save()
    v, s = _session(loc, p)
    loc.router.provisioning_method = "radius"
    loc.router.save()
    services.provision_voucher(v, loc, seconds=600)
    assert sent["total_bytes"] == 500 * 1048576
    s.bytes_in = 300 * 1048576
    s.save()
    services.provision_voucher(v, loc, seconds=600)
    assert sent["total_bytes"] == 200 * 1048576  # reconnecting gives only what's left
    loc.router.provisioning_method = "api"
    loc.router.save()
    services.provision_voucher(v, loc, seconds=600)
    assert calls[-1][0] == "upsert_hotspot_user" and calls[-1][2]["limit_bytes"] == 200 * 1048576


def test_usage_sync_ends_used_up_bundles(seeded, router_calls):
    calls, state = router_calls
    loc = HotspotLocation.objects.get(slug="kitengela-mall")
    loc.router.provisioning_method = "api"
    loc.router.save()
    p = loc.packages.first()
    p.internet.data_cap_mb = 100
    p.internet.save()
    v, s = _session(loc, p)
    state["active"] = [{"user": v.code, "address": "10.5.50.23", "mac": "AA:BB:CC:00:11:22", "bytes_in": 90 * 1048576,
                        "bytes_out": 20 * 1048576}]
    out = services.sync_usage()
    s.refresh_from_db()
    assert out["ended"] == 1 and s.status == "expired" and s.end_reason == "data_cap"
    assert s.ip_address == "10.5.50.23" and ("remove_hotspot_user", (v.code,), {}) in calls


def test_staff_disconnect_and_live_view(owner, router_calls):
    calls, _ = router_calls
    loc = HotspotLocation.objects.get(slug="kitengela-mall")
    loc.router.provisioning_method = "api"
    loc.router.save()
    v, s = _session(loc, loc.packages.first())
    live = owner.get(f"{H}/sessions/").json()
    row = next(r for r in live["results"] if r["id"] == s.id)
    assert row["customer"] == "0700***111" and 50 <= row["minutes_left"] <= 55
    assert owner.post(f"{H}/sessions/{s.id}/disconnect/").status_code == 200
    s.refresh_from_db()
    assert s.status == "terminated" and s.end_reason == "staff" and s.ended_by.email == "owner@demo.netpilot.co.ke"
    exp = owner.get(f"{H}/expired/").json()
    assert any(r["id"] == s.id and r["reason"] == "Disconnected by staff" for r in exp["recent"])


def test_view_only_staff_cannot_change_anything(seeded):
    sup = login("support@demo.netpilot.co.ke")
    assert sup.get(f"{H}/overview/").status_code == 200  # support has hotspot.view
    assert sup.post(f"{H}/packages/", {"name": "x", "price": 1, "minutes": 1}, format="json").status_code == 403
    assert sup.post(f"{H}/expired/").status_code == 403


def test_revenue_and_subscribers(owner):
    loc = HotspotLocation.objects.first()
    pkg = loc.packages.first()
    for phone, st in (("254711000001", "paid"), ("254711000001", "paid"), ("254711000002", "failed")):
        HotspotPurchase.objects.create(location=loc, product=pkg, phone=phone, amount=pkg.price, status=st)
    rev = owner.get(f"{H}/revenue/?period=daily").json()
    assert float(rev["windows"]["today"]) >= float(pkg.price) * 2
    subs = owner.get(f"{H}/subscribers/?search=0711000001").json()
    me = next(r for r in subs["results"] if r["phone"] == "254711000001")
    assert me["purchases"] == 2
    d = owner.get(f"{H}/subscribers/254711000001/").json()
    assert len(d["purchases"]) == 2


def test_overview_counts_are_not_multiplied(owner):
    loc = HotspotLocation.objects.get(slug="kitengela-mall")
    p = loc.packages.first()
    for i in range(3):
        HotspotPurchase.objects.create(location=loc, product=p, phone=f"25471100010{i}", amount=p.price, status="paid")
    o = owner.get(f"{H}/overview/").json()
    row = next(r for r in o["locations"] if r["id"] == loc.id)
    live = HotspotSession.objects.filter(location=loc, status="active", expires_at__gt=timezone.now()).count()
    assert row["live"] == live
    from decimal import Decimal

    assert Decimal(row["revenue_today"]) == p.price * 3
