"""Activation lists, Sync all, Disconnect, reconnection SMS, safe hotspot pause and compensation extras."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.network.models import Router
from apps.ops.activations import restore_expired_pauses
from apps.ops.models import HotspotPause
from apps.subscriptions.models import Subscription

from .conftest import login

pytestmark = pytest.mark.django_db
L = "/api/v1/ops/lists"


def test_lists_have_rich_columns_and_counts(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    for view in ("all", "active", "expired", "online", "offline", "fup", "grace", "roaming"):
        r = owner.get(f"{L}/{view}/")
        assert r.status_code == 200, (view, r.content)
    d = owner.get(f"{L}/all/").json()
    assert d["count"] == len(d["results"]) and set(d["counts"]) >= {"total", "hotspot", "pppoe", "static"}
    row = next(x for x in d["results"] if x["kind"] == "plan")
    for k in ("method", "last_seen", "data_today", "was_connected", "reason", "fup", "fup_source", "router", "customer_id"):
        assert k in row
    exp = owner.get(f"{L}/expired/").json()["results"]
    assert all(x["status"] in ("expired", "suspended", "terminated") for x in exp if x["kind"] == "plan")
    assert all(x["reason"] for x in exp if x["kind"] == "plan")
    r = Router.objects.filter(is_managed=True).first()
    assert all(x["router_id"] in (r.id, None) for x in owner.get(f"{L}/all/?router={r.id}").json()["results"])
    assert owner.get(f"{L}/all/?type=pppoe").json()["counts"]["hotspot"] == 0
    assert owner.get(f"{L}/all/?type=hotspot").json()["counts"]["pppoe"] == 0
    assert login("customer@demo.netpilot.co.ke").get(f"{L}/all/").status_code == 403


def test_sync_all_never_switches_unpaid_on(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    exp = Subscription.objects.filter(status__in=("expired", "suspended")).exclude(pppoe=None).first()
    if exp:
        exp.pppoe.is_enabled = True
        exp.pppoe.save()
    r = owner.post(f"{L}/sync/", {}, format="json")
    assert r.status_code == 200, r.content
    assert r.json()["added"] >= 1
    if exp:
        exp.pppoe.refresh_from_db()
        assert not exp.pppoe.is_enabled
    assert login("support@demo.netpilot.co.ke").post(f"{L}/sync/", {}, format="json").status_code == 403


def test_disconnect_and_reconnection_sms(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    active = Subscription.objects.filter(status="active").exclude(pppoe=None).exclude(pppoe__router=None).first()
    r = owner.post(f"{L}/disconnect/", {"id": active.id}, format="json")
    assert r.status_code == 200 and "Disconnected" in r.json()["message"]
    exp = Subscription.objects.filter(status="expired").exclude(customer__user__phone="").first()
    ids = [active.id] + ([exp.id] if exp else [])
    d = owner.post(f"{L}/reconnect-sms/", {"ids": ids}, format="json").json()
    assert d["skipped"] >= 1 and d["sent"] == (1 if exp else 0)  # running plans never get it


def test_hotspot_pause_is_owner_only_with_reason_and_timer(seeded):
    r = Router.objects.filter(is_managed=True).first()
    url = f"/api/v1/ops/routers/{r.id}/hotspot/"
    noc = login("noc@demo.netpilot.co.ke")
    assert noc.post(url, {"enabled": False, "minutes": 30, "reason": "M-Pesa down"}, format="json").status_code == 403
    owner = login("owner@demo.netpilot.co.ke")
    assert owner.post(url, {"enabled": False, "minutes": 30}, format="json").status_code == 400  # needs a reason
    assert owner.post(url, {"enabled": False, "minutes": 600, "reason": "M-Pesa down"}, format="json").status_code == 400  # max 3h
    ok = owner.post(url, {"enabled": False, "minutes": 20, "reason": "M-Pesa STK down"}, format="json")
    assert ok.status_code == 200, ok.content
    p = owner.get("/api/v1/ops/hotspot-pauses/").json()["results"]
    assert p and p[0]["router_id"] == r.id and p[0]["minutes_left"] <= 20
    HotspotPause.objects.filter(router=r).update(until=timezone.now() - timedelta(minutes=1))
    assert restore_expired_pauses() == 1 and not HotspotPause.objects.exists()
    owner.post(url, {"enabled": False, "minutes": 20, "reason": "M-Pesa STK down"}, format="json")
    assert noc.post(url, {"enabled": True}, format="json").status_code == 200  # anyone may turn it back ON
    assert not HotspotPause.objects.exists()


def test_compensation_skips_offline_routers_and_texts(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    now = timezone.now()
    dead = Router.objects.filter(is_managed=True).first()
    Router.objects.filter(pk=dead.pk).update(last_seen_at=now - timedelta(days=5))
    Router.objects.exclude(pk=dead.pk).update(last_seen_at=now)
    body = {"outage_start": (now - timedelta(hours=2)).isoformat(), "outage_end": (now - timedelta(hours=1)).isoformat(),
            "service_type": "all", "minutes": 60, "reason": "Fibre cut on main line", "notify": True, "skip_offline_days": 1}
    run = owner.post("/api/v1/ops/compensations/", body, format="json")
    assert run.status_code == 201, run.content
    d = run.json()
    assert dead.name in d["skipped"]
    assert all(r["router"] != dead.name for r in d["affected"])


def _wifi_code(phone="254799300111", minutes_left=40, devices=("AA:BB:CC:01:00:01",), ended_first=True):
    from apps.catalog.models import Product
    from apps.hotspot.models import HotspotLocation, HotspotSession, Voucher

    loc = HotspotLocation.objects.get(slug="kitengela-mall")
    now = timezone.now()
    v = Voucher.objects.create(code=Voucher.new_code(), password="x", product=Product.objects.filter(category="hotspot").first(),
                               location=loc, status="active", phone=phone, first_used_at=now - timedelta(minutes=20),
                               expires_at=now + timedelta(minutes=minutes_left))
    for i, mac in enumerate(devices):
        HotspotSession.objects.create(voucher=v, location=loc, phone=phone, mac_address=mac, started_at=now - timedelta(minutes=20 - i),
                                      expires_at=v.expires_at, status="terminated" if (ended_first and i == 0 and len(devices) > 1) else "active")
    return v


def test_a_wifi_code_is_one_row_however_many_sign_ins(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    v = _wifi_code(devices=("AA:BB:CC:01:00:01", "AA:BB:CC:01:00:02"))  # moved from phone to laptop
    rows = [x for x in owner.get(f"{L}/all/").json()["results"] if x["username"] == v.code]
    assert len(rows) == 1 and rows[0]["status"] == "active" and rows[0]["online"] and rows[0]["devices"] == 2
    # Moved, not ended: it isn't listed as expired
    assert not [x for x in owner.get(f"{L}/expired/").json()["results"] if x["username"] == v.code]
    assert [x for x in owner.get(f"{L}/active/").json()["results"] if x["username"] == v.code]


def test_a_code_with_time_left_but_not_connected_says_so(seeded):
    from apps.hotspot.models import HotspotSession

    owner = login("owner@demo.netpilot.co.ke")
    v = _wifi_code(phone="254799300222", minutes_left=35)
    HotspotSession.objects.filter(voucher=v).update(status="terminated", ended_at=timezone.now())
    row = next(x for x in owner.get(f"{L}/all/").json()["results"] if x["username"] == v.code)
    assert row["status"] == "active" and not row["online"] and "min left" in row["reason"]


def test_lists_find_phone_numbers_typed_as_07(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    v = _wifi_code(phone="254799300333")
    for q in ("0799300333", "0799 300 333", "+254799300333"):
        assert [x for x in owner.get(f"{L}/all/", {"q": q}).json()["results"] if x["username"] == v.code], q


def test_renew_link_by_whatsapp_and_only_for_staff_who_may_message(seeded):
    exp = Subscription.objects.filter(status__in=("expired", "suspended")).first()
    r = login("owner@demo.netpilot.co.ke").post(f"{L}/reconnect-sms/", {"ids": [str(exp.id)], "channel": "whatsapp"}, format="json")
    assert r.status_code == 200 and r.json()["sent"] + r.json()["skipped"] + r.json()["failed"] == 1
    assert login("support@demo.netpilot.co.ke").post(f"{L}/reconnect-sms/", {"ids": [str(exp.id)], "channel": "whatsapp"}, format="json").status_code == 403


def test_past_compensations_can_hide_previews(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    now = timezone.now()
    owner.post("/api/v1/ops/compensations/", {"outage_start": (now - timedelta(hours=1)).isoformat(), "outage_end": now.isoformat(),
                                               "minutes": 60, "service_type": "all", "reason": "Starlink down"}, format="json")
    assert owner.get("/api/v1/ops/compensations/?status=applied").json()["count"] == 0
    assert owner.get("/api/v1/ops/compensations/").json()["count"] >= 1


def test_blocked_number_cannot_buy_without_any_sms_step_and_unblock_works(seeded):
    from rest_framework.test import APIClient

    from apps.hotspot.models import HotspotLocation

    owner = login("owner@demo.netpilot.co.ke")
    b = owner.post("/api/v1/ops/blocked/", {"kind": "phone", "value": "0799300999", "reason": "abuse"}, format="json")
    assert b.status_code == 201
    again = owner.post("/api/v1/ops/blocked/", {"kind": "phone", "value": "+254 799 300 999", "reason": "abuse"}, format="json")
    assert again.status_code == 400 and "already on the block list" in str(again.json())
    assert login("support@demo.netpilot.co.ke").delete(f"/api/v1/ops/blocked/{b.json()['id']}/").status_code == 403
    loc = HotspotLocation.objects.get(slug="kitengela-mall")
    buy = lambda: APIClient().post("/api/v1/hotspot/portal/purchase/", {"location": loc.slug, "package": loc.packages.first().id,
                                                                        "phone": "0799300999", "accept_terms": True}, format="json")
    assert buy().status_code == 403
    assert owner.delete(f"/api/v1/ops/blocked/{b.json()['id']}/").status_code == 204
    assert buy().status_code == 201
