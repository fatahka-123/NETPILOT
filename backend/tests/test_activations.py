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
