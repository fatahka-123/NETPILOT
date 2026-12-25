"""Support review (Dec 2026): no SMS from support (WhatsApp, app, push), tickets only to support staff, finished jobs
can't be re-assigned, only the owner lowers an installation fee, customers can't mark tickets urgent or open duplicates,
customers never see internal notes or other customers' tickets, and nothing in support gives free service."""
from decimal import Decimal

import pytest

from apps.customers.models import Customer
from apps.subscriptions.models import Subscription
from apps.support.models import InstallationRequest, Ticket, WorkOrder

from .conftest import login

pytestmark = pytest.mark.django_db
A = "/api/v1/support"
OWNER, SUPPORT, OPS, TECH, JANE, JOHN = ("owner@demo.netpilot.co.ke", "support@demo.netpilot.co.ke", "ops@demo.netpilot.co.ke",
                                       "tech@demo.netpilot.co.ke", "customer@demo.netpilot.co.ke", "john@demo.netpilot.co.ke")


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr("apps.notifications.services.notify", lambda user, code, ctx=None, channels=None: out.append((code, channels)) or [])
    return out


def _ticket(**kw):
    return Ticket.objects.filter(customer__user__email=JANE, **kw).first() or Ticket.objects.first()


def test_support_messages_never_use_sms(seeded, sent):
    t = _ticket()
    assert login(SUPPORT).post(f"{A}/tickets/{t.pk}/reply/", {"body": "We're checking your line now."}, format="json").status_code == 201
    r = login(JANE).post(f"{A}/tickets/", {"subject": "Router keeps restarting", "description": "Since morning", "category": "router"}, format="json")
    assert r.status_code in (200, 201)
    assert sent and all("sms" not in (ch or ["sms"]) for _, ch in sent), sent


def test_tickets_only_go_to_support_staff(seeded):
    from apps.accounts.models import User

    t = _ticket()
    john = User.objects.get(email=JOHN)
    r = login(OWNER).post(f"{A}/tickets/{t.pk}/assign/", {"user": john.pk}, format="json")
    assert r.status_code == 400 and "staff" in str(r.content)
    agent = User.objects.get(email=SUPPORT)
    assert login(OWNER).post(f"{A}/tickets/{t.pk}/assign/", {"user": agent.pk}, format="json").status_code == 200


def test_finished_job_cant_be_reassigned(seeded):
    from apps.accounts.models import User

    from apps.support import services

    wo = services.create_work_order(work_type="repair", title="Done job", customer=Customer.objects.get(user__email=JANE))
    WorkOrder.objects.filter(pk=wo.pk).update(status="completed")
    tech = User.objects.filter(role="field_technician").first()
    r = login(OWNER).post(f"{A}/work-orders/{wo.pk}/assign/", {"technician": tech.pk}, format="json")
    assert r.status_code == 400
    wo.refresh_from_db()
    assert wo.status == "completed"


def test_only_owner_lowers_installation_fee(seeded):
    jane = Customer.objects.get(user__email=JANE)
    req = InstallationRequest.objects.create(number="INTEST001", customer=jane, location=jane.primary_location, installation_fee=Decimal("2500"))
    assert login(OPS).post(f"{A}/installations/{req.pk}/approve/", {"installation_fee": "0"}, format="json").status_code == 403
    req.refresh_from_db()
    assert req.installation_fee == Decimal("2500") and req.status != "approved"
    assert login(OPS).post(f"{A}/installations/{req.pk}/approve/", {"installation_fee": "3000"}, format="json").status_code == 200
    req.refresh_from_db()
    assert req.installation_fee == Decimal("3000")
    assert login(OWNER).post(f"{A}/installations/{req.pk}/approve/", {"installation_fee": "1000"}, format="json").status_code == 200


def test_customer_cant_mark_urgent_or_duplicate(seeded):
    c = login(JANE)
    first = c.post(f"{A}/tickets/", {"subject": "No internet at all", "description": "Lights off", "category": "no_internet",
                                     "priority": "urgent"}, format="json").json()
    assert Ticket.objects.get(pk=first["id"]).priority == "high"
    again = c.post(f"{A}/tickets/", {"subject": "Still no internet", "description": "Please help", "category": "no_internet"}, format="json")
    assert again.status_code == 200 and again.json()["merged"] and again.json()["id"] == first["id"]
    assert Ticket.objects.get(pk=first["id"]).messages.filter(body__contains="Still no internet").exists()


def test_customer_privacy_and_no_staff_actions(seeded):
    t = Ticket.objects.create(number="TKTEST02", customer=Customer.objects.get(user__email=JANE), subject="Slow", description="x")
    login(SUPPORT).post(f"{A}/tickets/{t.pk}/reply/", {"body": "Customer owes 3 months — careful", "is_internal": True}, format="json")
    jane = login(JANE)
    seen = jane.get(f"{A}/tickets/{t.pk}/").json()
    assert all("careful" not in m["body"] for m in seen["messages"])
    other = Ticket.objects.exclude(customer__user__email=JANE).first()
    if other:
        assert jane.get(f"{A}/tickets/{other.pk}/").status_code == 404
    for action, body in (("set_status", {"status": "closed"}), ("assign", {"user": 1}), ("escalate", {"reason": "x"})):
        assert jane.post(f"{A}/tickets/{t.pk}/{action}/", body, format="json").status_code in (403, 404), action


def test_one_technician_visit_per_ticket(seeded):
    t = Ticket.objects.create(number="TKTEST01", customer=Customer.objects.get(user__email=JANE), subject="Cable cut", description="x")
    s = login(SUPPORT)
    assert s.post(f"{A}/tickets/{t.pk}/request_technician/").status_code == 201
    r = s.post(f"{A}/tickets/{t.pk}/request_technician/")
    assert r.status_code == 400 and "already" in str(r.content)


def test_completing_install_doesnt_give_free_internet(seeded):
    """An installation finished for a customer who hasn't paid leaves their plan waiting for payment."""
    from apps.support import services

    jane = Customer.objects.get(user__email=JANE)
    pkg = Subscription.objects.filter(package__category="internet").first().package
    sub = Subscription.objects.create(customer=jane, package=pkg, status="pending_installation")
    req = InstallationRequest.objects.create(number="INTEST002", customer=jane, location=jane.primary_location, subscription=sub)
    wo = services.create_work_order(work_type="installation", title="Install", customer=jane, location=jane.primary_location, installation=req)
    from apps.accounts.models import User

    services.complete_work_order(wo, User.objects.get(email=OWNER), "Installed and tested", "Jane")
    sub.refresh_from_db()
    assert sub.status == "pending" and not sub.expires_at
