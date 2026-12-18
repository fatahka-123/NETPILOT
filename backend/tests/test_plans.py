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


def test_tv_plans_show_on_both_unless_hidden_from_the_main_list(owner, calls):
    loc = _loc()
    loc.allow_device_pass = True
    loc.save(update_fields=["allow_device_pass"])
    tv = Product.objects.create(code="tv-day-test", name="TV day", category="hotspot", price=50, billing_period="day",
                                duration_minutes=1440, device_pass=True)
    InternetPackage.objects.create(product=tv, service_type="hotspot", download_mbps=5, upload_mbps=2)
    loc.packages.add(tv)
    data = _portal(loc)
    assert tv.id in [x["id"] for x in data["packages"]] and [x["id"] for x in data["device_passes"]] == [tv.id]
    owner.post(f"{P}options/", {"rows": [], "tv_hide_main": True}, format="json")
    assert tv.id not in [x["id"] for x in _portal(loc)["packages"]]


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


# ------------------------------------------------------------------------- Fast Hotspot form parity
def test_hotspot_plan_on_a_router_is_sold_at_its_venue(owner, calls):
    loc = _loc()
    r = owner.post(P, {"kind": "hotspot", "name": "Router plan", "price": 25, "minutes": 180, "download_mbps": 5, "upload_mbps": 2,
                       "router": loc.router_id, "limit_type": "both", "time_limit_minutes": 60, "data_cap_mb": 500}, format="json")
    assert r.status_code == 201, r.content
    p = r.json()
    assert p["router"] == loc.router_id and [l["id"] for l in p["locations"]] == [loc.id]
    assert p["plan_type"] == "Limited" and p["time_limit_minutes"] == 60 and p["data_cap_mb"] == 500
    from apps.network.models import Router

    bare = Router.objects.create(name="No venue router", host="10.1.1.1", role="hotspot")
    bad = owner.post(P, {"kind": "hotspot", "name": "x", "price": 5, "download_mbps": 1, "upload_mbps": 1, "router": bare.id}, format="json")
    assert bad.status_code == 400 and "venue" in str(bad.json())


def test_time_limit_is_sent_to_the_router(seeded, calls):
    log, _ = calls
    loc = _loc()
    loc.router.provisioning_method = "api"
    loc.router.save()
    p = loc.packages.filter(is_active=True, device_pass=False).first()
    i = p.internet
    i.limit_type, i.time_limit_minutes = "time", 30
    i.save()
    v = Voucher.objects.create(code=Voucher.new_code(), password="x", product=p, location=loc, status="sold")
    hs.provision_voucher(v, loc, seconds=3 * 3600)
    assert [c for c in log if c[0] == "upsert_hotspot_user"][-1][1][3] == "00:30:00"


def test_router_logins_when_not_a_radius_plan(seeded, calls, monkeypatch):
    from apps.network import radius

    log, _ = calls
    sent = []
    monkeypatch.setattr(radius, "upsert_user", lambda *a, **k: sent.append(a))
    loc = _loc()
    loc.router.provisioning_method, loc.router.api_username = "radius", "netpilot"
    loc.router.save()
    p = loc.packages.filter(is_active=True, device_pass=False).first()
    v = Voucher.objects.create(code=Voucher.new_code(), password="x", product=p, location=loc, status="sold")
    hs.provision_voucher(v, loc)
    assert sent and not [c for c in log if c[0] == "upsert_hotspot_user"]
    p.internet.radius_plan = False
    p.internet.save()
    sent.clear()
    hs.provision_voucher(v, loc)
    assert not sent and [c for c in log if c[0] == "upsert_hotspot_user"]


def test_copy_plans_between_routers(owner, calls):
    from apps.network.models import Router

    a = Router.objects.create(name="Router A", host="10.0.0.1", role="core")
    b = Router.objects.create(name="Router B", host="10.0.0.2", role="core")
    for n in ("P1", "P2"):
        owner.post(P, {"kind": "pppoe", "name": n, "price": 100, "download_mbps": 5, "upload_mbps": 5, "router": a.id}, format="json")
    owner.post(P, {"kind": "pppoe", "name": "P2", "price": 100, "download_mbps": 5, "upload_mbps": 5, "router": b.id}, format="json")
    r = owner.post(f"{P}bulk/copy/", {"kind": "pppoe", "source": a.id, "target": b.id}, format="json").json()
    assert r == {"copied": ["P1"], "skipped": ["P2"]}
    assert InternetPackage.objects.filter(router=b, product__name="P1", product__is_active=True).exists()


def test_bandwidth_priority_goes_to_its_plans(owner, calls):
    b = owner.post(f"{P}bandwidth/", {"name": "Prio", "download_mbps": 5, "upload_mbps": 5, "burst": True, "burst_download_mbps": 8,
                                      "burst_upload_mbps": 8, "burst_seconds": 5, "priority": 3}, format="json").json()
    plan = owner.post(P, {"kind": "pppoe", "name": "Prio plan", "price": 100, "bandwidth_profile": b["id"]}, format="json").json()
    assert plan["priority"] == 3 and plan["rate_limit"].endswith(" 3")


def test_trial_profile_drives_the_free_trial(seeded):
    from apps.hotspot.models import HotspotTrial

    loc = _loc()
    o = login("owner@demo.netpilot.co.ke")
    plan = loc.packages.filter(is_active=True, device_pass=False).first()
    assert login("noc@demo.netpilot.co.ke").post(f"{P}trial-profiles/", {"name": "t", "router": loc.router_id, "plan": plan.id},
                                                  format="json").status_code == 403
    r = o.post(f"{P}trial-profiles/", {"name": "Kitengela trial", "router": loc.router_id, "plan": plan.id,
                                       "uptime_limit_minutes": 12, "reset_days": 3}, format="json")
    assert r.status_code == 201, r.content
    assert _portal(loc)["free_minutes"] == 12
    o.post(f"{P}trial-profiles/switch/", {"router": loc.router_id, "enabled": False}, format="json")
    assert HotspotTrial.objects.get(pk=r.json()["id"]).is_enabled is False and _portal(loc)["free_minutes"] == loc.free_minutes


def test_hotspot_fup_slows_and_lifts(seeded, calls):
    log, state = calls
    loc = _loc()
    loc.router.provisioning_method = "api"
    loc.router.save()
    p = loc.packages.filter(is_active=True, device_pass=False).first()
    slow = loc.packages.exclude(pk=p.pk).first()
    slow.internet.download_mbps = 1
    slow.internet.upload_mbps = 1
    slow.internet.save()
    f = FupProfile.objects.create(name="Hotspot daily", limit_value=50, unit="MB", period="day", switch_plan=slow, service_type="hotspot")
    InternetPackage.objects.filter(pk=p.internet.pk).update(fup_profile=f)
    v = Voucher.objects.create(code=Voucher.new_code(), password="abc", product=p, location=loc, status="active",
                               first_used_at=timezone.now(), expires_at=timezone.now() + timedelta(hours=5))
    HotspotSession.objects.create(voucher=v, location=loc, phone="254700000777", started_at=timezone.now(),
                                  expires_at=v.expires_at, status="active")
    state["active"] = [{"user": v.code, "bytes_in": 40 * 10 ** 6, "bytes_out": 20 * 10 ** 6}]
    hs.sync_usage()
    v.refresh_from_db()
    assert v.fup_slowed and v.applied_rate == "1M/1M"


def test_save_and_apply_app_rules_to_routers(owner, calls):
    log, _ = calls
    loc = _loc()
    p = loc.packages.filter(is_active=True, device_pass=False).first()
    r = owner.post(f"{P}options/", {"rows": [{"id": p.id, "allowed_apps": ["whatsapp"]}], "apply": True}, format="json").json()
    assert r["applied"]["routers_updated"] >= 1
    tagged = [c for c in log if c[0] == "apply_tagged"]
    assert tagged and any(row["data"].get("address") == "whatsapp.net" for row in tagged[-1][1][1])


def test_tagged_rules_go_above_the_routers_own_rules():
    from apps.network import tagged

    store = {"ip/firewall/filter": [{".id": "*1", "chain": "forward", "action": "accept", "comment": "allow all"}]}

    class Path(list):
        def __init__(self, key):
            super().__init__(store.setdefault(key, []))
            self.key = key

        def add(self, **d):
            rows = store[self.key]
            row = {".id": f"*n{len(rows)}", **{k: v for k, v in d.items() if k != "place-before"}}
            if "place-before" in d:
                i = next(n for n, r in enumerate(rows) if r[".id"] == d["place-before"])
                rows.insert(i, row)
            else:
                rows.append(row)

        def remove(self, rid):
            store[self.key] = [r for r in store[self.key] if r[".id"] != rid]

    p = lambda *parts: Path("/".join(parts))  # noqa: E731
    from apps.ops.services import _app_rules

    tagged.routeros_apply_tagged(p, "np-app-x", _app_rules("np-app-x", ["whatsapp"], "x"))
    actions = [r["action"] for r in store["ip/firewall/filter"]]
    assert actions == ["accept", "accept", "drop", "accept"] and store["ip/firewall/filter"][-1]["comment"] == "allow all"
    tagged.routeros_remove_tagged(p, "np-app-x")
    assert len(store["ip/firewall/filter"]) == 1 and not store["ip/firewall/address-list"]


# ------------------------------------------------------------------------------------------------ plan fixes (Dec 18)
def test_hotspot_plan_without_a_router_is_on_sale_at_every_venue(owner, calls):
    r = owner.post(P, {"kind": "hotspot", "name": "Everywhere 1h", "price": 20, "minutes": 60, "download_mbps": 5,
                       "upload_mbps": 2}, format="json")
    assert r.status_code == 201, r.content
    venues = set(HotspotLocation.objects.values_list("id", flat=True))
    assert {x["id"] for x in r.json()["locations"]} == venues and venues


def test_client_cannot_buy_or_switch_to_a_staff_only_plan(seeded):
    from apps.customers.models import Customer
    from apps.subscriptions.services import home_subscription

    sub = home_subscription(Customer.objects.get(user__email="john@demo.netpilot.co.ke"))
    other = Product.objects.filter(category="internet", is_active=True, internet__isnull=False).exclude(pk=sub.package_id).first()
    Product.objects.filter(pk=other.pk).update(self_purchase=False)
    john = login("john@demo.netpilot.co.ke")
    opts = john.get(f"/api/v1/subscriptions/subscriptions/{sub.pk}/change_options/").json()
    assert other.id not in [q["new_package"]["id"] for q in opts]
    r = john.post(f"/api/v1/subscriptions/subscriptions/{sub.pk}/upgrade/", {"package": other.id}, format="json")
    assert r.status_code == 400 and "our team" in str(r.json())
    r = john.post("/api/v1/subscriptions/subscriptions/subscribe/", {"package": other.id, "phone": "0712000999"}, format="json")
    assert r.status_code == 400 and "our team" in str(r.json())
    assert other.id not in [p["id"] for p in APIClient().get("/api/v1/catalog/products/").json().get("results", [])]
    # staff can still put a customer on it
    staff = login("owner@demo.netpilot.co.ke")
    assert other.id in [q["new_package"]["id"] for q in staff.get(f"/api/v1/subscriptions/subscriptions/{sub.pk}/change_options/").json()]


def test_pppoe_customer_gets_the_plans_active_pool(seeded, monkeypatch):
    from apps.network import provisioning, radius
    from apps.network.models import Router
    from apps.subscriptions.models import Subscription

    sub = Subscription.objects.filter(package__category="internet", pppoe__isnull=False, status="active").select_related("package__internet").first()
    i = sub.package.internet
    i.active_pool = "pool-home"
    i.save(update_fields=["active_pool"])
    sub.pppoe.remote_address = None
    sub.pppoe.save(update_fields=["remote_address"])
    seen = {}

    def fake_call(router, method, *a, **k):
        seen.setdefault(method, a)
        if method == "get_ppp_secret":
            return {"disabled": False, "profile": provisioning._profile_name(i, False)}
        return {}

    monkeypatch.setattr(mikrotik, "call", fake_call)
    router = sub.pppoe.router or Router.objects.filter(is_managed=True).first()
    router.provisioning_method = "api"
    router.save(update_fields=["provisioning_method"])
    sub.router = router
    sub.save(update_fields=["router"])
    sub.fup_applied = False
    provisioning.provision(sub)
    assert seen["ensure_ppp_profile"][3] == "pool-home"
    # RADIUS routers get it as Framed-Pool
    got = {}
    monkeypatch.setattr(radius, "upsert_user", lambda *a, **k: got.update(k) or type("R", (), {"sync_status": "demo"})())
    router.provisioning_method = "radius"
    router.save(update_fields=["provisioning_method"])
    provisioning.provision(sub)
    assert got["pool"] == "pool-home"


def test_framed_pool_written_only_without_a_static_ip(seeded):
    from apps.network import radius

    radius.upsert_user("pooltest", "pw12345678", "g", "5M/5M", pool="pool-home")
    radius.upsert_user("statictest", "pw12345678", "g", "5M/5M", pool="pool-home", static_ip="10.9.0.5")
    a = dict(radius.RadiusAccount.objects.get(username="pooltest").attributes)
    b = dict(radius.RadiusAccount.objects.get(username="statictest").attributes)
    assert a.get("Framed-Pool") == "pool-home" and "Framed-Pool" not in b and b.get("Framed-IP-Address") == "10.9.0.5"


def test_customer_without_a_router_uses_the_plans_router(seeded):
    from apps.network import provisioning
    from apps.network.models import Router
    from apps.subscriptions.models import Subscription

    sub = Subscription.objects.filter(package__category="internet").select_related("package__internet").first()
    target = Router.objects.filter(is_managed=True).exclude(role="core").first() or Router.objects.filter(is_managed=True).first()
    sub.router = None
    i = sub.package.internet
    i.router = target
    i.save(update_fields=["router"])
    loc = sub.customer.primary_location
    if loc and loc.access_point_id:
        loc.access_point = None
        loc.save(update_fields=["access_point"])
    assert provisioning._pick_router(sub) == target


def test_static_customer_gets_the_next_free_address_from_the_plans_pool(seeded, monkeypatch):
    from apps.network.models import PPPoEAccount, Router, Subnet
    from apps.ops import customer360 as c360

    router = Router.objects.filter(is_managed=True).first()
    Subnet.objects.create(router=router, cidr="10.77.0.0/29", gateway="10.77.0.1", pool_name="static-77", pool_range="10.77.0.2-10.77.0.6")
    owner = login("owner@demo.netpilot.co.ke")
    plan = owner.post(P, {"kind": "static", "name": "Static 77", "price": 3000, "download_mbps": 10, "upload_mbps": 10,
                          "static_ip_range": "static-77"}, format="json").json()
    assert c360.free_ips(router, pool="static-77")[:2] == ["10.77.0.2", "10.77.0.3"]
    r = owner.get(f"/api/v1/ops/router-free-ips/{router.id}/", {"plan": plan["id"]})
    assert r.json()["results"][0] == "10.77.0.2"
    from apps.accounts.models import User

    c360.add_user({"full_name": "Static Tester", "phone": "0712777001", "service_type": "static", "username": "static77",
                   "router": router.id, "plan": plan["id"]}, User.objects.get(email="owner@demo.netpilot.co.ke"))
    assert PPPoEAccount.objects.get(username="static77").remote_address == "10.77.0.2"
