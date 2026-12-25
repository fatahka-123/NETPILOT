"""Bulk actions review: the preview says exactly what happens to each customer and why some are skipped (same plan,
wrong service type, plan tied to another router, already on that router); expiry can't be set in the past; moving
routers needs the router to move FROM; every tool needs a reason; Mass Delete covers hotspot plans' routers, clears
old logins and is in the history. Prices never change."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.catalog.models import Product
from apps.network.models import Router
from apps.ops.models import BulkChange
from apps.subscriptions.models import Subscription

from .conftest import login

pytestmark = pytest.mark.django_db
O = "/api/v1/ops"
OWNER, OPS, NOC = "owner@demo.netpilot.co.ke", "ops@demo.netpilot.co.ke", "noc@demo.netpilot.co.ke"


def _prices():
    return list(Product.objects.order_by("id").values_list("id", "price"))


def _sub(service="pppoe"):
    return Subscription.objects.filter(status="active", package__category="internet", package__internet__service_type=service).select_related("package__internet").first()


def _other_plan(sub, service=None, router=None):
    p = (Product.objects.filter(category="internet", internet__service_type=service or sub.package.internet.service_type)
         .exclude(pk=sub.package_id).select_related("internet").first())
    if router is not None:
        p.internet.router = router
        p.internet.save(update_fields=["router"])
    return p


def test_plan_preview_explains_and_skips(seeded):
    owner = login(OWNER)
    s = _sub("pppoe")
    same_type = _other_plan(s)
    hotspot = Product.objects.filter(category="internet", internet__service_type="hotspot").first()
    rows = owner.post(f"{O}/bulk/plan/", {"plan": s.package_id, "params": {"plan": same_type.pk}, "preview": True}, format="json").json()
    mine = next(r for r in rows["results"] if r["id"] == s.pk)
    assert mine["change"] == f"{s.package.name} → {same_type.name}" and not mine["skip"] and rows["change"] >= 1
    if hotspot:
        rows = owner.post(f"{O}/bulk/plan/", {"plan": s.package_id, "params": {"plan": hotspot.pk}, "preview": True}, format="json").json()
        assert all("can't move" in r["skip"] for r in rows["results"]) and rows["change"] == 0
        bad = owner.post(f"{O}/bulk/plan/", {"plan": s.package_id, "params": {"plan": hotspot.pk}, "reason": "wrong type test"}, format="json")
        assert bad.status_code == 400 and "Nothing to change" in str(bad.content)
    rows = owner.post(f"{O}/bulk/plan/", {"plan": s.package_id, "params": {"plan": s.package_id}, "preview": True}, format="json").json()
    assert all(r["skip"] == "already on this plan" for r in rows["results"])


def test_plan_tied_to_another_router_is_skipped_and_prices_stay(seeded):
    owner = login(OWNER)
    s = _sub("pppoe")
    elsewhere = Router.objects.create(name="Far router", host="10.77.0.9", is_demo=True)
    tied = _other_plan(s, router=elsewhere)
    before = _prices()
    rows = owner.post(f"{O}/bulk/plan/", {"plan": s.package_id, "params": {"plan": tied.pk}, "preview": True}, format="json").json()["results"]
    assert next(r for r in rows if r["id"] == s.pk)["skip"].endswith("only works on Far router")
    tied.internet.router = None  # now it works on every router
    tied.internet.save(update_fields=["router"])
    free = tied
    exp = Subscription.objects.get(pk=s.pk).expires_at
    r = owner.post(f"{O}/bulk/plan/", {"plan": s.package_id, "params": {"plan": free.pk}, "reason": "moving to the new plan"}, format="json")
    assert r.status_code == 200 and r.json()["affected"] >= 1
    s.refresh_from_db()
    assert s.package_id == free.pk and s.expires_at == exp and _prices() == before


def test_expiry_future_only_owner_only_and_shows_days(seeded):
    owner = login(OWNER)
    s = _sub("pppoe")
    past = (timezone.localtime() - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
    r = owner.post(f"{O}/bulk/expiry/", {"plan": s.package_id, "params": {"expires_at": past}, "reason": "testing past date"}, format="json")
    assert r.status_code == 400 and "future" in str(r.content)
    later = (s.expires_at + timedelta(days=3)) if s.expires_at else timezone.now() + timedelta(days=3)
    val = timezone.localtime(later).strftime("%Y-%m-%dT%H:%M")
    rows = owner.post(f"{O}/bulk/expiry/", {"plan": s.package_id, "params": {"expires_at": val}, "preview": True}, format="json").json()["results"]
    assert "+" in next(r for r in rows if r["id"] == s.pk)["change"]
    assert login(OPS).post(f"{O}/bulk/expiry/", {"plan": s.package_id, "params": {"expires_at": val}, "reason": "ops tries this"},
                           format="json").status_code == 403


def test_router_move_needs_from_router_and_skips_already_there(seeded):
    owner = login(OWNER)
    dest = Router.objects.create(name="Tower C", host="10.77.0.10", is_demo=True)
    r = owner.post(f"{O}/bulk/router/", {"params": {"router": dest.pk}, "preview": True}, format="json")
    assert r.status_code == 400 and "FROM" in str(r.content)
    s = _sub("pppoe")
    src = s.pppoe.router if getattr(s, "pppoe", None) and s.pppoe.router_id else s.router
    rows = owner.post(f"{O}/bulk/router/", {"router": src.pk, "params": {"router": src.pk}, "preview": True}, format="json").json()["results"]
    assert rows and all(x["skip"] == "already on this router" for x in rows)
    rows = owner.post(f"{O}/bulk/router/", {"router": src.pk, "params": {"router": dest.pk}, "preview": True}, format="json").json()["results"]
    assert any(x["change"].endswith("→ Tower C") or "→ Tower C" in x["change"] for x in rows)


def test_reasons_required_for_transfer_and_delete_all(seeded):
    owner = login(OWNER)
    s = _sub("pppoe")
    src = s.pppoe.router if getattr(s, "pppoe", None) and s.pppoe.router_id else s.router
    dest = Router.objects.create(name="Tower D", host="10.77.0.11", is_demo=True)
    r = owner.post(f"{O}/bulk/transfer-router/execute/", {"source_router_id": src.pk, "dest_router_id": dest.pk,
                                                          "mapping": {str(s.package_id): str(s.package_id)}, "reason": ""}, format="json")
    assert r.status_code == 400 and "reason" in r.json()
    r = owner.post(f"{O}/bulk/delete-all/", {"confirm_phrase": "DELETE ALL", "reason": ""}, format="json")
    assert r.status_code == 400 and "reason" in r.json()
    assert Subscription.objects.filter(pk=s.pk, status="active").exists()  # nothing happened


def test_mass_delete_covers_plan_router_clears_logins_and_is_recorded(seeded, monkeypatch):
    from apps.customers.models import Customer

    owner = login(OWNER)
    router = Router.objects.create(name="Old market", host="10.77.0.12", is_demo=True)
    from apps.accounts.models import User

    u = User.objects.create_user(email="idle@example.com", password="Idle-Customer-2026!", role="residential_customer")
    c = Customer.objects.filter(user=u).first() or Customer.objects.create(user=u, account_number="NPIDLE0001")
    pkg = Product.objects.filter(category="internet", internet__service_type="hotspot").first() or Product.objects.filter(category="internet").first()
    old = timezone.now() - timedelta(days=120)
    sub = Subscription.objects.create(customer=c, package=pkg, router=router, status="expired", expires_at=old)
    Customer.objects.filter(pk=c.pk).update(created_at=old)
    gone = []
    monkeypatch.setattr("apps.subscriptions.services._network", lambda s, action: gone.append((s.pk, action)))
    prev = owner.post(f"{O}/cleanup/", {"criteria": "expired", "router": router.pk, "older_days": 30}, format="json").json()
    row = next(r for r in prev["rows"] if r["id"] == c.pk)
    assert row["last_plan"] == pkg.name and prev["total"] >= 1
    done = owner.post(f"{O}/cleanup/", {"criteria": "expired", "router": router.pk, "older_days": 30, "commit": True}, format="json").json()
    assert done["removed"] >= 1 and (sub.pk, "deprovision") in gone
    bc = BulkChange.objects.filter(kind="mass_delete").first()
    assert bc and bc.affected >= 1
    assert owner.get(f"{O}/bulk-changes/?kind=mass_delete").json()["results"][0]["kind_label"] == "Mass delete users"
    assert login(OPS).post(f"{O}/cleanup/", {"criteria": "expired"}, format="json").status_code == 403


def test_noc_cant_change_plans(seeded):
    s = _sub("pppoe")
    p = _other_plan(s)
    r = login(NOC).post(f"{O}/bulk/plan/", {"plan": s.package_id, "params": {"plan": p.pk}, "reason": "noc tries plans"}, format="json")
    assert r.status_code == 403
