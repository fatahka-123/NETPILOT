"""Bulk Actions like Fast Hotspot: Transfer Router (plan mapping, routers updated too), Delete ALL Users (typed
confirmation, Recycle bin, money records kept), and the bulk edits now covering Hotspot plans and the plan's router."""
import pytest

from apps.customers.models import Customer
from apps.network.models import Router
from apps.ops.models import BulkChange, DeletedRecord
from apps.subscriptions.models import Subscription

from .conftest import login

pytestmark = pytest.mark.django_db
O = "/api/v1/ops"


def _router_with_customers():
    s = Subscription.objects.filter(status="active", package__category="internet", pppoe__router__isnull=False).select_related("pppoe").first()
    return s.pppoe.router


def test_transfer_router_maps_plans_and_moves_customers(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    src = _router_with_customers()
    dest = Router.objects.create(name="Tower B core", host="10.88.0.40", is_demo=True)
    m = owner.post(f"{O}/bulk/transfer-router/map/", {"source_router_id": src.pk, "dest_router_id": dest.pk}, format="json")
    assert m.status_code == 200, m.content
    body = m.json()
    assert body["source"]["customers"] >= 1 and body["dest"]["name"] == "Tower B core" and body["plans"]
    first = body["plans"][0]
    # plans with no router set work everywhere, so the same plan is suggested
    assert first["suggested"] == first["plan_id"]
    on_src = Subscription.objects.filter(status__in=("active", "grace"), pppoe__router=src, package_id=first["plan_id"]).count()
    mapping = {str(p["plan_id"]): "skip" for p in body["plans"]}
    mapping[str(first["plan_id"])] = str(first["plan_id"])
    r = owner.post(f"{O}/bulk/transfer-router/execute/", {"source_router_id": src.pk, "dest_router_id": dest.pk, "mapping": mapping,
                                                          "transfer_no_plan": False, "reason": "Tower B has its own router"}, format="json")
    assert r.status_code == 200, r.content
    res = r.json()
    assert res["moved"] == on_src and "removed them from the old one" in res["detail"]
    assert Subscription.objects.filter(pppoe__router=dest, router=dest, package_id=first["plan_id"]).count() == on_src
    assert BulkChange.objects.filter(kind="transfer", affected=on_src).exists()
    # same router twice / a plan not on the destination are refused; technicians can't do it
    assert owner.post(f"{O}/bulk/transfer-router/map/", {"source_router_id": src.pk, "dest_router_id": src.pk}, format="json").status_code == 400
    assert owner.post(f"{O}/bulk/transfer-router/execute/", {"source_router_id": dest.pk, "dest_router_id": src.pk,
                                                            "mapping": {str(first["plan_id"]): "999999"}}, format="json").status_code == 400
    assert login("tech@demo.netpilot.co.ke").post(f"{O}/bulk/transfer-router/map/", {"source_router_id": src.pk, "dest_router_id": dest.pk},
                                                  format="json").status_code == 403
    hist = owner.get(f"{O}/bulk-changes/?kind=transfer").json()["results"]
    assert hist and hist[0]["reason"] == "Tower B has its own router"


def test_transfer_with_everything_skipped_needs_a_choice(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    src = _router_with_customers()
    dest = Router.objects.create(name="Empty", host="10.88.0.41", is_demo=True)
    r = owner.post(f"{O}/bulk/transfer-router/execute/", {"source_router_id": src.pk, "dest_router_id": dest.pk, "mapping": {},
                                                          "transfer_no_plan": False}, format="json")
    assert r.status_code == 400


def test_delete_all_users(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    counts = owner.get(f"{O}/bulk/delete-all/").json()
    assert counts["customers"] > 0 and "recharges" in counts and "keep_records" in counts
    assert owner.post(f"{O}/bulk/delete-all/", {"confirm_phrase": "delete all"}, format="json").status_code == 400
    ops = login("ops@demo.netpilot.co.ke")
    assert ops.post(f"{O}/bulk/delete-all/", {"confirm_phrase": "DELETE ALL"}, format="json").status_code == 403
    total = counts["customers"]
    r = owner.post(f"{O}/bulk/delete-all/", {"confirm_phrase": "DELETE ALL", "reason": "fresh start"}, format="json")
    assert r.status_code == 200, r.content
    res = r.json()
    assert res["removed"] + res["closed"] + res["failed"] == total and res["failed"] == 0
    assert not Subscription.objects.filter(status__in=("active", "grace")).exclude(customer__user__is_staff=True).exists()
    assert Customer.objects.filter(user__is_staff=False).exclude(status="closed").count() == 0
    assert DeletedRecord.objects.filter(model_label="customers.Customer").count() >= res["removed"]
    assert all(not c.user.is_active for c in Customer.objects.filter(status="closed").select_related("user"))
    assert owner.get(f"{O}/bulk/delete-all/").json()["customers"] == 0


def test_bulk_edit_router_covers_the_plan_router_and_says_when_nothing_matches(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    dest = Router.objects.create(name="New core", host="10.88.0.42", is_demo=True)
    s = Subscription.objects.filter(status="active", package__category="internet").first()
    Subscription.objects.filter(pk=s.pk).update(router=dest)
    other = Router.objects.create(name="Other", host="10.88.0.43", is_demo=True)
    # filter by the plan's own router works (not only the PPPoE login's router)
    prev = owner.post(f"{O}/bulk/router/", {"router": dest.pk, "preview": True}, format="json").json()["results"]
    assert any(r["id"] == s.pk for r in prev)
    r = owner.post(f"{O}/bulk/router/", {"router": dest.pk, "params": {"router": other.pk}, "reason": "moving to other"}, format="json")
    assert r.status_code == 200 and r.json()["affected"] >= 1
    s.refresh_from_db()
    assert s.router_id == other.pk
    empty = owner.post(f"{O}/bulk/plan/", {"router": dest.pk, "params": {"plan": s.package_id}, "reason": "nothing here"}, format="json")
    assert not Subscription.objects.filter(pppoe__router=dest).exists()  # the login moved with the plan
    assert empty.status_code == 400
    assert "No customers" in str(empty.content)
