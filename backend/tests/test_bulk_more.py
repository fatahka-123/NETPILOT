"""Bulk actions part 2: Undo, scheduled changes, WhatsApp notices, choose by area/account numbers, destination router
check, outage make-good days. None may charge money, change prices, or give time twice."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.catalog.models import Product
from apps.network.models import NetworkIncident, Router
from apps.ops import bulk_more
from apps.ops.models import BulkChange, ScheduledBulkChange
from apps.subscriptions.models import Subscription

from .conftest import login

pytestmark = pytest.mark.django_db
O = "/api/v1/ops"
OWNER, OPS, NOC = "owner@demo.netpilot.co.ke", "ops@demo.netpilot.co.ke", "noc@demo.netpilot.co.ke"


@pytest.fixture
def phone(monkeypatch):
    sent = []
    monkeypatch.setattr("apps.core.alerts.notify_owner", lambda title, body, **k: sent.append((title, body)) or True)
    return sent


@pytest.fixture
def msgs(monkeypatch):
    sent = []
    monkeypatch.setattr("apps.notifications.services.notify", lambda user, code, ctx=None, channels=None: sent.append((user.pk, code, channels, ctx)) or [])
    return sent


def _sub():
    return (Subscription.objects.filter(status="active", package__category="internet", package__internet__service_type="pppoe")
            .select_related("package__internet", "customer").first())


def _target(s):
    p = (Product.objects.filter(category="internet", internet__service_type="pppoe", internet__router__isnull=True)
         .exclude(pk=s.package_id).first())
    return p


def _prices():
    return list(Product.objects.order_by("id").values_list("id", "price"))


def _move_plan(owner, s, p, **extra):
    r = owner.post(f"{O}/bulk/plan/", {"plan": s.package_id, "params": {"plan": p.pk, **extra}, "reason": "moving plans for a test"}, format="json")
    assert r.status_code == 200, r.content
    return r.json()


# ---------------------------------------------------------------------------------------------------- 1. undo
def test_undo_puts_plans_back_but_not_ones_changed_since(seeded):
    owner = login(OWNER)
    s = _sub()
    old, p = s.package_id, _target(s)
    others = list(Subscription.objects.filter(package_id=old, status__in=("active", "grace", "suspended", "expired")).values_list("pk", flat=True))
    res = _move_plan(owner, s, p)
    bc = BulkChange.objects.get(pk=res["id"])
    assert str(s.pk) in bc.changes and bc.changes[str(s.pk)]["before"]["package"] == old
    moved_again = [i for i in others if i != s.pk][:1]
    third = Product.objects.filter(category="internet").exclude(pk__in=[old, p.pk]).first()
    Subscription.objects.filter(pk__in=moved_again).update(package=third)  # changed again by someone afterwards
    assert login(OPS).post(f"{O}/bulk-changes/{bc.pk}/undo/").status_code == 403
    r = owner.post(f"{O}/bulk-changes/{bc.pk}/undo/", {"reason": "wrong plan picked"}, format="json").json()
    assert r["restored"] >= 1 and r["changed_since"] == len(moved_again)
    s.refresh_from_db()
    assert s.package_id == old
    for i in moved_again:
        assert Subscription.objects.get(pk=i).package_id == third.pk  # newer change left alone
    again = owner.post(f"{O}/bulk-changes/{bc.pk}/undo/")
    assert again.status_code == 400 and "Already undone" in str(again.content)
    row = next(x for x in owner.get(f"{O}/bulk-changes/").json()["results"] if x["id"] == bc.pk)
    assert row["undone_at"] and row["undo_ok"] is False


def test_undo_only_within_24_hours(seeded):
    owner = login(OWNER)
    s = _sub()
    res = _move_plan(owner, s, _target(s))
    BulkChange.objects.filter(pk=res["id"]).update(created_at=timezone.now() - timedelta(hours=25))
    r = owner.post(f"{O}/bulk-changes/{res['id']}/undo/")
    assert r.status_code == 400 and "24 hours" in str(r.content)


def test_undo_expiry(seeded):
    owner = login(OWNER)
    s = _sub()
    old = s.expires_at
    new = timezone.localtime(old + timedelta(days=5)).strftime("%Y-%m-%dT%H:%M")
    r = owner.post(f"{O}/bulk/expiry/", {"plan": s.package_id, "params": {"expires_at": new}, "reason": "testing expiry undo"}, format="json").json()
    s.refresh_from_db()
    assert s.expires_at > old
    owner.post(f"{O}/bulk-changes/{r['id']}/undo/")
    s.refresh_from_db()
    assert abs((s.expires_at - old).total_seconds()) < 1


# ---------------------------------------------------------------------------------------------------- 2. schedule
def test_schedule_runs_once_at_its_time(seeded, phone):
    owner = login(OWNER)
    s = _sub()
    p = _target(s)
    soon = timezone.localtime(timezone.now() + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M")
    assert owner.post(f"{O}/bulk/plan/", {"plan": s.package_id, "params": {"plan": p.pk}, "reason": "later move", "run_at": soon},
                      format="json").status_code == 400  # at least 5 minutes ahead
    later = timezone.localtime(timezone.now() + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")
    r = owner.post(f"{O}/bulk/plan/", {"plan": s.package_id, "params": {"plan": p.pk}, "reason": "Sunday night move", "run_at": later}, format="json")
    assert r.status_code == 200 and r.json()["scheduled"]
    s.refresh_from_db()
    assert s.package_id != p.pk  # nothing yet
    assert bulk_more.run_due() == 0
    assert bulk_more.run_due(timezone.now() + timedelta(hours=3)) == 1
    s.refresh_from_db()
    sc = ScheduledBulkChange.objects.get(pk=r.json()["scheduled"])
    assert s.package_id == p.pk and sc.status == "done" and sc.bulk_id and "done" in phone[-1][0]
    assert bulk_more.run_due(timezone.now() + timedelta(hours=4)) == 0  # never twice


def test_schedule_cancel_and_permission_rechecked(seeded, phone):
    owner, noc = login(OWNER), login(NOC)
    s = _sub()
    src = s.pppoe.router if getattr(s, "pppoe", None) and s.pppoe.router_id else s.router
    dest = Router.objects.create(name="Night router", host="10.66.0.5", is_demo=True)
    later = timezone.localtime(timezone.now() + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")
    body = {"router": src.pk, "params": {"router": dest.pk}, "reason": "noc scheduled a move", "run_at": later}
    assert login(OPS).post(f"{O}/bulk/plan/", {"plan": s.package_id, "params": {"plan": _target(s).pk}, "reason": "ops plan move",
                                               "run_at": later}, format="json").status_code == 403  # plan moves: owner only
    sid = noc.post(f"{O}/bulk/router/", body, format="json").json()["scheduled"]
    assert login("tech@demo.netpilot.co.ke").post(f"{O}/bulk-scheduled/{sid}/cancel/").status_code == 403
    assert owner.get(f"{O}/bulk-scheduled/?status=waiting").json()["count"] == 1
    assert owner.post(f"{O}/bulk-scheduled/{sid}/cancel/").status_code == 200
    assert bulk_more.run_due(timezone.now() + timedelta(hours=3)) == 0
    # permission is checked again at run time
    sid2 = noc.post(f"{O}/bulk/router/", body, format="json").json()["scheduled"]
    from apps.accounts.models import User

    User.objects.filter(email=NOC).update(is_active=False)
    bulk_more.run_due(timezone.now() + timedelta(hours=3))
    assert ScheduledBulkChange.objects.get(pk=sid2).status == "failed" and "failed" in phone[-1][0]
    assert owner.post(f"{O}/bulk-scheduled/", {"kind": "plan"}, format="json").status_code == 400


def test_expiry_schedule_owner_only(seeded):
    s = _sub()
    later = timezone.localtime(timezone.now() + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")
    new = timezone.localtime(timezone.now() + timedelta(days=9)).strftime("%Y-%m-%dT%H:%M")
    assert login(OPS).post(f"{O}/bulk/expiry/", {"plan": s.package_id, "params": {"expires_at": new}, "reason": "ops tries expiry",
                                                 "run_at": later}, format="json").status_code == 403


# ---------------------------------------------------------------------------------------------------- 3. WhatsApp
def test_notify_only_when_ticked_and_whatsapp_only(seeded, msgs):
    owner = login(OWNER)
    s = _sub()
    before = _prices()
    _move_plan(owner, s, _target(s))
    assert msgs == []
    s2 = _sub()
    res = _move_plan(owner, s2, _target(s2), notify=True)
    assert res["notified"] >= 1 and all(m[1] == "bulk_plan_changed" and m[2] == ["whatsapp", "in_app"] for m in msgs)
    assert _prices() == before


def test_message_templates_exist():
    from apps.notifications.services import render

    subj, body, _ = render("makegood_days", "whatsapp", "en", {"name": "Jane", "days": 2, "package": "Home", "expires": "1 Jan", "reference": "INC1"})
    assert "2 day" in body and "Jane" in body
    for code in ("bulk_plan_changed", "bulk_router_moved", "bulk_expiry_changed"):
        assert render(code, "whatsapp", "sw", {})[1]


# ---------------------------------------------------------------------------------------------------- 4. area / accounts
def test_choose_by_pasted_accounts(seeded):
    owner = login(OWNER)
    s = _sub()
    acc = s.customer.account_number
    r = owner.post(f"{O}/bulk/plan/", {"accounts": f"{acc.lower()}, NOPE123\n", "params": {"plan": _target(s).pk}, "preview": True}, format="json").json()
    assert [x["id"] for x in r["results"]] == [s.pk] and r["missing"] == ["NOPE123"]


def test_choose_by_area(seeded):
    from apps.coverage.models import CoverageZone

    owner = login(OWNER)
    s = _sub()
    z = CoverageZone.objects.create(name="Busia Town", slug="busia-town-test")
    s.customer.coverage_zone = z
    s.customer.save(update_fields=["coverage_zone"])
    rows = owner.post(f"{O}/bulk/plan/", {"area": z.pk, "params": {"plan": _target(s).pk}, "preview": True}, format="json").json()["results"]
    assert [x["id"] for x in rows] == [s.pk]


# ---------------------------------------------------------------------------------------------------- 5. router check
def test_transfer_blocked_to_silent_router_unless_forced(seeded):
    owner = login(OWNER)
    s = _sub()
    src = s.pppoe.router if getattr(s, "pppoe", None) and s.pppoe.router_id else s.router
    dead = Router.objects.create(name="Dead agent", host="10.66.0.1", management="agent", status="offline", is_demo=False)
    m = owner.post(f"{O}/bulk/transfer-router/map/", {"source_router_id": src.pk, "dest_router_id": dead.pk}, format="json").json()
    assert m["dest"]["check"]["ok"] is False and "agent" in m["dest"]["check"]["note"]
    body = {"source_router_id": src.pk, "dest_router_id": dead.pk, "mapping": {}, "transfer_no_plan": True, "reason": "testing dead router"}
    r = owner.post(f"{O}/bulk/transfer-router/execute/", body, format="json")
    assert r.status_code == 400 and "Move anyway" in str(r.content)
    assert owner.post(f"{O}/bulk/transfer-router/execute/", {**body, "force": True}, format="json").status_code == 200


# ---------------------------------------------------------------------------------------------------- 6. make-good
def _incident(s, **kw):
    from apps.network.monitoring import next_incident_reference

    r = s.pppoe.router if getattr(s, "pppoe", None) and s.pppoe.router_id else s.router
    inc = NetworkIncident.objects.create(reference=next_incident_reference(), title="Tower down", severity="major",
                                         started_at=timezone.now() - timedelta(hours=6), **kw)
    inc.affected_routers.add(r)
    return inc


def test_makegood_once_owner_only_and_blocks_auto_credit(seeded, msgs):
    from apps.subscriptions.services import apply_outage_credits

    owner = login(OWNER)
    s = _sub()
    inc = _incident(s)
    old = s.expires_at
    prev = owner.post(f"{O}/bulk/makegood/", {"incident": inc.pk, "days": 2, "preview": True}, format="json").json()
    assert any(r["id"] == s.pk for r in prev["rows"]) and not prev["blocked"]
    assert owner.post(f"{O}/bulk/makegood/", {"incident": inc.pk, "days": 9, "preview": True}, format="json").status_code == 400
    assert login(OPS).post(f"{O}/bulk/makegood/", {"incident": inc.pk, "days": 2, "reason": "ops tries days"}, format="json").status_code == 403
    r = owner.post(f"{O}/bulk/makegood/", {"incident": inc.pk, "days": 2, "reason": "six hour outage", "notify": True}, format="json")
    assert r.status_code == 200 and r.json()["notified"] >= 1 and msgs[-1][1] == "makegood_days"
    s.refresh_from_db()
    assert abs((s.expires_at - old - timedelta(days=2)).total_seconds()) < 1
    again = owner.post(f"{O}/bulk/makegood/", {"incident": inc.pk, "days": 1, "reason": "second time"}, format="json")
    assert again.status_code == 400 and "already" in str(again.content)
    inc.status, inc.resolved_at = "resolved", timezone.now()
    inc.save()
    assert apply_outage_credits(inc) == 0  # automatic credit doesn't stack on top
    s.refresh_from_db()
    assert abs((s.expires_at - old - timedelta(days=2)).total_seconds()) < 1
    bc = BulkChange.objects.get(kind="makegood")
    owner.post(f"{O}/bulk-changes/{bc.pk}/undo/")
    s.refresh_from_db()
    assert abs((s.expires_at - old).total_seconds()) < 1
    assert not owner.post(f"{O}/bulk/makegood/", {"incident": inc.pk, "days": 1, "preview": True}, format="json").json()["blocked"]


def test_makegood_refuses_planned_and_already_credited(seeded):
    owner = login(OWNER)
    s = _sub()
    planned = _incident(s, is_planned=True)
    assert owner.post(f"{O}/bulk/makegood/", {"incident": planned.pk, "days": 1, "preview": True}, format="json").json()["blocked"]
    credited = _incident(s, service_credit_applied=True)
    assert "already" in owner.post(f"{O}/bulk/makegood/", {"incident": credited.pk, "days": 1, "preview": True}, format="json").json()["blocked"]
    lst = owner.get(f"{O}/bulk/makegood/").json()["results"]
    assert planned.pk not in [x["id"] for x in lst] and credited.pk in [x["id"] for x in lst]


# ---------------------------------------------------------------------------------------------------- one outage, paid once
def _router_of(s):
    return s.pppoe.router if getattr(s, "pppoe", None) and s.pppoe.router_id else s.router


def test_compensation_blocks_makegood_and_auto_credit(seeded):
    from apps.ops.models import CompensationRun
    from apps.subscriptions.services import apply_outage_credits

    owner = login(OWNER)
    s = _sub()
    inc = _incident(s)
    CompensationRun.objects.create(outage_start=inc.started_at, outage_end=timezone.now(), router=_router_of(s), minutes=300,
                                   reason="Tower down, ops compensated", status="applied")
    prev = owner.post(f"{O}/bulk/makegood/", {"incident": inc.pk, "days": 1, "preview": True}, format="json").json()
    assert "already paid back" in prev["blocked"]
    old = Subscription.objects.get(pk=s.pk).expires_at
    inc.status, inc.resolved_at = "resolved", timezone.now()
    inc.save()
    assert apply_outage_credits(inc) == 0
    assert Subscription.objects.get(pk=s.pk).expires_at == old


def test_makegood_blocks_compensation_for_same_outage(seeded):
    from apps.ops import services
    from apps.ops.models import CompensationRun

    owner = login(OWNER)
    s = _sub()
    inc = _incident(s)
    assert owner.post(f"{O}/bulk/makegood/", {"incident": inc.pk, "days": 1, "reason": "made good by owner"}, format="json").status_code == 200
    run = CompensationRun.objects.create(outage_start=inc.started_at + timedelta(minutes=10), outage_end=timezone.now(), router=_router_of(s),
                                         minutes=120, reason="Ops tries again for the same outage")
    from apps.accounts.models import User

    with pytest.raises(Exception) as e:
        services.apply_compensation(run, User.objects.get(email=OWNER))
    assert "already paid back" in str(e.value)
    run.refresh_from_db()
    assert run.status != "applied"


def test_auto_credit_blocks_makegood(seeded):
    owner = login(OWNER)
    s = _sub()
    first = _incident(s, service_credit_applied=True)
    second = _incident(s)  # same router, overlapping time: the same outage logged twice
    prev = owner.post(f"{O}/bulk/makegood/", {"incident": second.pk, "days": 1, "preview": True}, format="json").json()
    assert first.reference in prev["blocked"]


def test_ops_cant_add_time_or_move_plans_in_bulk(seeded):
    from apps.accounts.models import User
    from apps.ops import services
    from apps.ops.models import CompensationRun

    s = _sub()
    r = login(OPS).post(f"{O}/bulk/plan/", {"plan": s.package_id, "params": {"plan": _target(s).pk}, "reason": "ops plan move"}, format="json")
    assert r.status_code == 403 and "owner" in str(r.content)
    run = CompensationRun.objects.create(outage_start=timezone.now() - timedelta(hours=2), outage_end=timezone.now() - timedelta(hours=1),
                                         minutes=60, reason="ops adds an hour")
    with pytest.raises(Exception) as e:
        services.apply_compensation(run, User.objects.get(email=OPS))
    assert "owner" in str(e.value)
