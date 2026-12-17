"""Packages & plans: hotspot / PPPoE / static plans, bandwidth plans with burst, shared pools, priority (QoS),
hotspot trials, plans under FUP, TV plans and combos, social media bundles."""
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.catalog.models import BandwidthProfile, InternetPackage, Product
from apps.core.models import AuditLog
from apps.hotspot import services as hs
from apps.hotspot.models import HotspotLocation, HotspotPurchase, HotspotSession, Voucher
from apps.network import mikrotik
from apps.ops.models import DeviceBinding, FupProfile
from apps.payments.models import Payment
from apps.payments.services import simulate_demo_callback

from .conftest import guest_token, login

pytestmark = pytest.mark.django_db
P = "/api/v1/catalog/plans/"


@pytest.fixture
def owner(seeded):
    return login("owner@demo.netpilot.co.ke")


@pytest.fixture
def calls(monkeypatch):
    log, state = [], {"active": []}

    def fake(router, method, *args, **kwargs):
        log.append((method, args, kwargs))
        return state["active"] if method == "active_hotspot" else {}

    monkeypatch.setattr(mikrotik, "call", fake)
    return log, state


def _loc():
    return HotspotLocation.objects.select_related("router").get(slug="kitengela-mall")


# ------------------------------------------------------------------------------------------------ plans
def test_hotspot_plan_with_every_option(owner, calls):
    loc = _loc()
    r = owner.post(P, {"kind": "hotspot", "name": "Night 3 hours", "price": 15, "minutes": 180, "download_mbps": 5,
                       "upload_mbps": 2, "devices": 2, "priority": 2, "is_featured": True, "popular_label": "Best value",
                       "self_purchase": True, "tv_combo": True, "locations": [loc.id]}, format="json")
    assert r.status_code == 201, r.content
    p = r.json()
    assert p["popular_label"] == "Best value" and p["tv_combo"] and p["devices"] == 2 and p["locations"][0]["id"] == loc.id
    assert p["rate_limit"] == "2M/5M 0/0 0/0 0/0 2"  # priority rides inside the speed limit (no burst)
    listed = owner.get(P, {"kind": "hotspot"}).json()
    assert any(x["id"] == p["id"] for x in listed["results"]) and listed["settings"]["priority_tiers"]


def test_pppoe_and_static_plans(owner, calls):
    r = owner.post(P, {"kind": "pppoe", "name": "Home 10", "price": 1500, "minutes": 43200, "download_mbps": 10, "upload_mbps": 5,
                       "active_pool": "pppoe-pool", "expired_pool": "expired-pool"}, format="json")
    assert r.status_code == 201, r.content
    assert r.json()["active_pool"] == "pppoe-pool" and r.json()["kind"] == "pppoe"
    bad = owner.post(P, {"kind": "static", "name": "Static 20", "price": 3000, "download_mbps": 20, "upload_mbps": 20}, format="json")
    assert bad.status_code == 400 and "pool" in str(bad.json()).lower()
    ok = owner.post(P, {"kind": "static", "name": "Static 20", "price": 3000, "download_mbps": 20, "upload_mbps": 20,
                        "static_ip_range": "static-pool"}, format="json")
    assert ok.status_code == 201 and ok.json()["kind"] == "static"
    assert owner.post(P, {"kind": "pppoe", "name": "x", "price": 10, "download_mbps": 5, "upload_mbps": 5, "active_pool": "bad pool!"},
                      format="json").status_code == 400


def test_copy_reorder_delete_and_sync(owner, calls):
    log, _ = calls
    a = owner.post(P, {"kind": "pppoe", "name": "Plan A", "price": 100, "download_mbps": 5, "upload_mbps": 5}, format="json").json()
    b = owner.post(P, {"kind": "pppoe", "name": "Plan B", "price": 200, "download_mbps": 5, "upload_mbps": 5}, format="json").json()
    copy = owner.post(f"{P}{a['id']}/copy/").json()
    assert copy["name"] == "Plan A (copy)" and copy["is_active"] is False and copy["id"] != a["id"]
    owner.post(f"{P}bulk/reorder/", {"kind": "pppoe", "ids": [b["id"], a["id"]]}, format="json")
    order = [x["id"] for x in owner.get(P, {"kind": "pppoe"}).json()["results"] if x["id"] in (a["id"], b["id"])]
    assert order == [b["id"], a["id"]]
    from apps.network.models import Router

    Router.objects.filter(pk=Router.objects.filter(role="core").first().pk).update(provisioning_method="api", is_managed=True)
    log.clear()
    s = owner.post(f"{P}bulk/sync/", {"kind": "pppoe", "ids": [a["id"]]}, format="json").json()
    assert s["plans"] == 1 and any(m == "ensure_ppp_profile" for m, *_ in log)
    d = owner.post(f"{P}bulk/delete/", {"kind": "pppoe", "ids": [copy["id"]]}, format="json").json()
    assert d["deleted"] == ["Plan A (copy)"] and not Product.objects.filter(pk=copy["id"]).exists()


def test_a_sold_plan_is_hidden_not_deleted(owner, calls):
    loc = _loc()
    p = loc.packages.first()
    Voucher.objects.create(code=Voucher.new_code(), password="x", product=p, location=loc, status="sold")
    d = owner.post(f"{P}bulk/delete/", {"kind": "hotspot", "ids": [p.id]}, format="json").json()
    p.refresh_from_db()
    assert d["hidden"] == [p.name] and p.is_active is False


def test_view_only_staff_cannot_change_plans(seeded):
    c = login("support@demo.netpilot.co.ke")
    assert c.post(P, {"kind": "pppoe", "name": "x", "price": 1, "download_mbps": 1, "upload_mbps": 1}, format="json").status_code == 403


# ------------------------------------------------------------------------------- bandwidth plans & burst
def test_bandwidth_plan_with_burst_drives_its_plans(owner, calls):
    bad = owner.post(f"{P}bandwidth/", {"name": "B", "download_mbps": 5, "upload_mbps": 5, "burst": True,
                                        "burst_download_mbps": 4, "burst_upload_mbps": 4, "burst_seconds": 8}, format="json")
    assert bad.status_code == 400  # burst lower than the normal speed
    b = owner.post(f"{P}bandwidth/", {"name": "5M burst", "download_mbps": 5, "upload_mbps": 5, "burst": True,
                                      "burst_download_mbps": 10, "burst_upload_mbps": 8, "threshold_download_mbps": 4,
                                      "threshold_upload_mbps": 4, "burst_seconds": 8}, format="json")
    assert b.status_code == 201, b.content
    plan = owner.post(P, {"kind": "pppoe", "name": "Burst plan", "price": 500, "bandwidth_profile": b.json()["id"]}, format="json").json()
    assert plan["download_mbps"] == 5 and plan["rate_limit"] == "5M/5M 8M/10M 4M/4M 8/8"
    owner.post(f"{P}bandwidth/{b.json()['id']}/", {"name": "5M burst", "download_mbps": 6, "upload_mbps": 6, "burst": False}, format="json")
    i = InternetPackage.objects.get(product_id=plan["id"])
    assert float(i.download_mbps) == 6 and i.burst_download_mbps is None and i.rate_limit() == "6M/6M"
    assert owner.delete(f"{P}bandwidth/{b.json()['id']}/").status_code == 400  # still used


def test_priority_tiers_can_be_switched_off(owner, calls):
    p = owner.post(P, {"kind": "pppoe", "name": "Premium", "price": 100, "download_mbps": 5, "upload_mbps": 5, "priority": 1}, format="json").json()
    assert p["rate_limit"].endswith(" 1")
    assert owner.post(f"{P}settings/", {"priority_tiers": False}, format="json").json()["priority_tiers"] is False
    assert InternetPackage.objects.get(product_id=p["id"]).rate_limit() == "5M/5M"


# ----------------------------------------------------------------------------- advanced bandwidth (pools)
def test_shared_pool_and_its_router_script(owner, calls):
    s = owner.post(f"{P}pools/", {"name": "Rush hour", "download": 100, "upload": 50, "unit": "Mbps"}, format="json")
    assert s.status_code == 201 and s.json()["download_kbps"] == 100000
    plan = owner.post(P, {"kind": "pppoe", "name": "Shared 5", "price": 100, "download_mbps": 5, "upload_mbps": 5,
                          "shared_pool": s.json()["id"]}, format="json").json()
    assert plan["shared_pool_name"] == "Rush hour"
    script = owner.get(f"{P}pools/", {"script": 1}).json()["script"]
    assert "max-limit=50000k/100000k" in script and f'parent-queue="{s.json()["queue"]}"' in script and "kind=pcq" in script
    assert owner.delete(f"{P}pools/{s.json()['id']}/").status_code == 400


# ------------------------------------------------------------------------------------------- trials
def test_only_the_owner_turns_on_free_trial_time(seeded):
    loc = _loc()
    noc = login("noc@demo.netpilot.co.ke")
    assert noc.get(f"{P}trials/").json()["can_change"] is False
    assert noc.post(f"{P}trials/", {"location": loc.id, "free_minutes": 30}, format="json").status_code == 403
    o = login("owner@demo.netpilot.co.ke")
    assert o.post(f"{P}trials/", {"location": loc.id, "free_minutes": 15}, format="json").json()["free_minutes"] == 15
    assert AuditLog.objects.filter(action="hotspot.trial_changed").exists()
    assert o.post(f"{P}trials/", {"location": loc.id, "free_minutes": 0}, format="json").json()["free_minutes"] == 0


# ---------------------------------------------------------------------------------------- plans under FUP
def test_plan_under_fup_applies_its_profile(owner, calls):
    from apps.ops import fup
    from apps.subscriptions.models import Subscription

    sub = Subscription.objects.filter(status="active", package__category="internet").select_related("package__internet").first()
    slow = Product.objects.filter(category="internet").exclude(pk=sub.package_id).first()
    f = FupProfile.objects.create(name="Daily 1GB", limit_value=1, unit="GB", period="day", switch_plan=slow)
    r = owner.post(f"{P}fup/", {"profile": f.id, "plans": [sub.package_id]}, format="json").json()
    assert r["plans"] == 1
    sub.refresh_from_db()
    pol = fup.policy(sub)
    assert pol and pol["limit"] == 10 ** 9 and pol["switch_plan"] == slow and "Daily 1GB" in pol["source"]
    data = owner.get(f"{P}fup/").json()
    assert any(p["id"] == sub.package_id for x in data["profiles"] if x["id"] == f.id for p in x["plans"])


# ------------------------------------------------------------------------------------ portal-facing options
def _portal(loc):
    return APIClient().get(f"/api/v1/hotspot/portal/{loc.slug}/").json()


def test_customers_only_see_self_purchase_plans_and_the_ribbon(owner, calls):
    loc = _loc()
    p = loc.packages.filter(is_active=True, device_pass=False).first()
    owner.patch(f"{P}{p.id}/", {"is_featured": True, "popular_label": "Most bought"}, format="json")
    row = next(x for x in _portal(loc)["packages"] if x["id"] == p.id)
    assert row["is_featured"] and row["popular_label"] == "Most bought"
    owner.patch(f"{P}{p.id}/", {"self_purchase": False}, format="json")
    assert p.id not in [x["id"] for x in _portal(loc)["packages"]]
    phone = "0711555001"
    r = APIClient().post("/api/v1/hotspot/portal/purchase/", {"location": loc.slug, "package": p.id, "phone": phone,
                                                             "guest_token": guest_token(phone)}, format="json")
    assert r.status_code == 400


def test_tv_plans_can_also_show_on_the_main_price_list(owner, calls):
    loc = _loc()
    tv = Product.objects.create(code="tv-day-test", name="TV day", category="hotspot", price=50, billing_period="day",
                                duration_minutes=1440, device_pass=True)
    InternetPackage.objects.create(product=tv, service_type="hotspot", download_mbps=5, upload_mbps=2)
    loc.packages.add(tv)
    assert tv.id not in [x["id"] for x in _portal(loc)["packages"]]
    owner.post(f"{P}settings/", {"tv_on_main": True}, format="json")
    assert tv.id in [x["id"] for x in _portal(loc)["packages"]]


def test_tv_and_phone_combo_end_together(owner, calls):
    loc = _loc()
    loc.allow_device_pass = True
    loc.save(update_fields=["allow_device_pass"])
    p = loc.packages.filter(is_active=True, device_pass=False).order_by("price").first()
    owner.patch(f"{P}{p.id}/", {"tv_combo": True}, format="json")
    phone = "0711555002"
    r = APIClient().post("/api/v1/hotspot/portal/purchase/", {"location": loc.slug, "package": p.id, "phone": phone,
                                                             "guest_token": guest_token(phone), "tv_mac": "aa-bb-cc-11-22-33"}, format="json")
    assert r.status_code == 201, r.content
    simulate_demo_callback(Payment.objects.get(pk=r.json()["payment_id"]))
    pur = HotspotPurchase.objects.get(pk=r.json()["purchase_id"])
    b = DeviceBinding.objects.get(mac_address="AA:BB:CC:11:22:33")
    assert pur.voucher and b.status == "active" and b.expires_at == pur.voucher.expires_at
    # a package that isn't a combo can't carry a TV
    other = loc.packages.filter(is_active=True, device_pass=False, tv_combo=False).exclude(pk=p.id).first()
    if other:
        bad = APIClient().post("/api/v1/hotspot/portal/purchase/", {"location": loc.slug, "package": other.id, "phone": phone,
                                                                   "guest_token": guest_token(phone), "tv_mac": "AA:BB:CC:11:22:44"}, format="json")
        assert bad.status_code == 400


# --------------------------------------------------------------------------------------- social bundles
def test_social_bundle_keeps_the_apps_after_the_data(owner, calls):
    log, state = calls
    loc = _loc()
    loc.router.provisioning_method = "api"
    loc.router.save()
    p = loc.packages.filter(is_active=True, device_pass=False).first()
    p.internet.data_cap_mb = 100
    p.internet.save()
    r = owner.post(f"{P}social/", {"apps": ["whatsapp", "tiktok"], "packages": [p.id]}, format="json").json()
    assert "np-social" in r["script"] and "whatsapp.net" in r["script"]
    v = Voucher.objects.create(code=Voucher.new_code(), password="abc", product=p, location=loc, status="active",
                               first_used_at=timezone.now(), expires_at=timezone.now() + timedelta(minutes=50))
    s = HotspotSession.objects.create(voucher=v, location=loc, phone="254700000999", started_at=v.first_used_at,
                                      expires_at=v.expires_at, status="active", mac_address="AA:00:00:00:00:09")
    state["active"] = [{"user": v.code, "bytes_in": 90 * 1048576, "bytes_out": 20 * 1048576}]
    hs.sync_usage()
    v.refresh_from_db()
    s.refresh_from_db()
    assert v.social_only and s.status == "active" and v.status != "expired"
    prof = [c for c in log if c[0] == "ensure_hotspot_profile"][-1]
    assert prof[1][0].endswith("-social") and prof[1][3] == "np-social"
    assert [c for c in log if c[0] == "upsert_hotspot_user"][-1][2]["limit_bytes"] is None
    # a normal data bundle still ends when the data is finished
    owner.post(f"{P}social/", {"apps": ["whatsapp"], "packages": []}, format="json")
    assert InternetPackage.objects.get(pk=p.internet.pk).social_apps == []
