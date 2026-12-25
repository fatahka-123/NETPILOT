"""Support desk part 2 (Dec 2026): customer summary in tickets, safe one-tap fixes, ready-made replies, tickets that
follow outages, deadline alerts, the 1-5 rating link, and proof of technician visits. Nothing here gives free service."""
import re
from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.customers.models import Customer
from apps.support import desk, services
from apps.support.models import Ticket, WorkOrderPhoto

from .conftest import login

pytestmark = pytest.mark.django_db
A = "/api/v1/support"
OWNER, SUPPORT, OPS, TECH, FIN, JANE = ("owner@demo.netpilot.co.ke", "support@demo.netpilot.co.ke", "ops@demo.netpilot.co.ke",
                                       "tech@demo.netpilot.co.ke", "finance@demo.netpilot.co.ke", "customer@demo.netpilot.co.ke")


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr("apps.notifications.services.notify", lambda user, code, ctx=None, channels=None: out.append((user, code, ctx, channels)) or [])
    return out


@pytest.fixture
def phone(monkeypatch):
    out = []
    monkeypatch.setattr("apps.core.alerts.notify_owner", lambda title, msg, **k: out.append(title))
    return out


def jane():
    return Customer.objects.get(user__email=JANE)


def jane_ticket(**kw):
    return services.open_ticket(customer=jane(), subject="No internet", description="Since morning", category="no_internet", **kw)


def test_summary_shows_customer_without_switching(seeded):
    t = jane_ticket()
    r = login(SUPPORT).get(f"{A}/tickets/{t.pk}/summary/")
    assert r.status_code == 200, r.content
    d = r.json()
    assert d["customer"]["account"] == jane().account_number and "plan" in d and "last_payment" in d
    assert login(JANE).get(f"{A}/tickets/{t.pk}/summary/").status_code == 403  # customers don't see the staff view


def test_fixes_never_give_service(seeded, sent, monkeypatch):
    from apps.subscriptions.models import Subscription

    t = jane_ticket()
    sub = desk._sub_for(t)
    assert sub
    before = (sub.status, sub.expires_at)
    # reconnect only signs out — it never changes the plan or its end
    monkeypatch.setattr("apps.network.mikrotik.call", lambda *a, **k: True)
    r = login(SUPPORT).post(f"{A}/tickets/{t.pk}/fix/", {"action": "reconnect"}, format="json")
    assert r.status_code in (200, 400), r.content
    sub.refresh_from_db()
    assert (sub.status, sub.expires_at) == before
    # the M-Pesa prompt is for the customer's own plan at its normal price
    seen = {}

    def fake_pay(**kw):
        seen.update(kw)
        from types import SimpleNamespace

        return SimpleNamespace(pk=1)

    monkeypatch.setattr("apps.payments.services.initiate_payment", fake_pay)
    r = login(SUPPORT).post(f"{A}/tickets/{t.pk}/fix/", {"action": "pay_prompt", "phone": "0712345678"}, format="json")
    assert r.status_code == 200, r.content
    assert seen["amount"] == sub.package.price and seen["customer"] == jane()
    sub.refresh_from_db()
    assert (sub.status, sub.expires_at) == before
    assert Subscription.objects.get(pk=sub.pk).expires_at == before[1]
    # people who may only read can't run fixes; unknown fixes are refused
    assert login(FIN).post(f"{A}/tickets/{t.pk}/fix/", {"action": "reconnect"}, format="json").status_code == 403
    assert login(SUPPORT).post(f"{A}/tickets/{t.pk}/fix/", {"action": "free_day"}, format="json").status_code == 400


def test_ready_made_replies(seeded):
    r = login(SUPPORT).get(f"{A}/tickets/replies/")
    assert r.status_code == 200 and r.json()[0]["en"] and r.json()[0]["sw"]
    rows = [{"title": "Hi", "en": "Hello {name}", "sw": "Habari {name}"}]
    assert login(SUPPORT).put(f"{A}/tickets/replies/", {"replies": rows}, format="json").status_code == 200
    assert login(SUPPORT).get(f"{A}/tickets/replies/").json() == rows
    assert login(JANE).get(f"{A}/tickets/replies/").status_code == 403
    assert login(SUPPORT).put(f"{A}/tickets/replies/", {"replies": []}, format="json").status_code == 400


def test_tickets_follow_outages(seeded, sent):
    from apps.network.models import NetworkIncident

    t = jane_ticket()
    sub = desk._sub_for(t)
    acct = getattr(sub, "pppoe", None)
    router = acct.router if acct and acct.router_id else sub.router
    if not router:
        pytest.skip("seed customer has no router")
    Ticket.objects.filter(pk=t.pk).update(network_incident=None)
    inc = NetworkIncident.objects.create(reference="INC-T1", title="Site down", started_at=timezone.now(), severity="minor")
    inc.affected_routers.add(router)
    assert desk.on_outage(inc, True) >= 1
    t.refresh_from_db()
    assert t.network_incident_id == inc.pk
    # a new ticket from the same router links straight away
    t2 = services.open_ticket(customer=jane(), subject="Slow", description="x", category="slow")
    assert t2.network_incident_id == inc.pk
    inc.status = "resolved"
    inc.save()
    assert desk.on_outage(inc, False) >= 1
    t.refresh_from_db()
    assert t.status == "resolved"


def test_deadline_alerts_once(seeded, phone, sent):
    t = jane_ticket()
    Ticket.objects.filter(pk=t.pk).update(resolution_due_at=timezone.now() + timedelta(minutes=10), status="open")
    r1 = desk.sla_watch()
    assert r1["escalated"] == 1 and desk.sla_watch()["escalated"] == 0
    Ticket.objects.filter(pk=t.pk).update(resolution_due_at=timezone.now() - timedelta(minutes=1), status="in_progress")
    assert desk.sla_watch()["overdue"] >= 1
    n = len(phone)
    desk.sla_watch()
    assert len(phone) == n  # told once
    assert all("sms" not in (ch or []) for *_, ch in sent)


def test_rating_link(seeded, sent, phone):
    from rest_framework.test import APIClient

    t = jane_ticket()
    services.resolve_ticket(t, None, "Fixed")
    link = next(c["message"] for _, code, c, _ in sent if code == "ticket_update" and "rate" in (c.get("message") or "").lower())
    token = re.search(r"/rate/([^\s]+)", link).group(1)
    anon = APIClient()
    assert anon.get(f"{A}/rate/{token}/").json()["number"] == t.number
    assert anon.post(f"{A}/rate/{token}/", {"rating": 2, "comment": "slow fix"}, format="json").status_code == 200
    t.refresh_from_db()
    assert t.satisfaction_rating == 2 and t.status == "closed" and phone  # unhappy → owner told
    assert anon.post(f"{A}/rate/{token}/", {"rating": 5}, format="json").status_code == 400  # once only
    assert anon.get(f"{A}/rate/{token}x/").status_code == 403  # tampered link
    open_t = jane_ticket()
    assert anon.post(f"{A}/rate/{desk.rate_token(open_t)}/", {"rating": 5}, format="json").status_code == 400


def _job(seeded_tech=True):
    from apps.accounts.models import User

    tech = User.objects.get(email=TECH)
    wo = services.create_work_order(work_type="repair", title="Fix dish", customer=jane(), technician=tech)
    wo.checklist = [{"item": c["item"], "done": True} for c in wo.checklist]
    wo.save()
    return wo


def test_job_needs_photo_and_customer_code(seeded, sent):
    wo = _job()
    tech = login(TECH)
    r = tech.post(f"{A}/work-orders/{wo.pk}/complete/", {"report": "Realigned"}, format="json")
    assert r.status_code == 400 and "photo" in str(r.content)
    WorkOrderPhoto.objects.create(work_order=wo, image=SimpleUploadedFile("a.jpg", b"x", content_type="image/jpeg"))
    r = tech.post(f"{A}/work-orders/{wo.pk}/complete/", {"report": "Realigned"}, format="json")
    assert r.status_code == 400 and "code" in str(r.content)
    assert tech.post(f"{A}/work-orders/{wo.pk}/send-code/").status_code == 200
    body = next(c["body"] for _, code, c, ch in sent if c and "job code" in str(c.get("title", "")).lower())
    assert "sms" not in next(ch for _, _, c, ch in sent if c and "job code" in str(c.get("title", "")).lower())
    code = re.search(r"\b(\d{6})\b", body).group(1)
    wrong = "000000" if code != "000000" else "111111"
    assert tech.post(f"{A}/work-orders/{wo.pk}/complete/", {"report": "Realigned", "confirm_code": wrong}, format="json").status_code == 400
    assert tech.post(f"{A}/work-orders/{wo.pk}/send-code/").status_code == 400  # wait a minute between codes
    r = tech.post(f"{A}/work-orders/{wo.pk}/complete/", {"report": "Realigned", "confirm_code": code}, format="json")
    assert r.status_code == 200, r.content
    wo.refresh_from_db()
    assert wo.status == "completed" and wo.customer_confirmed_at
    assert "confirm_code_hash" not in r.json()


def test_job_cant_be_finished_by_editing(seeded):
    wo = _job()
    for who in (TECH, OPS, OWNER):
        r = login(who).patch(f"{A}/work-orders/{wo.pk}/", {"status": "completed"}, format="json")
        assert r.status_code in (400, 403), (who, r.content)
    wo.refresh_from_db()
    assert wo.status != "completed"


def test_manager_can_close_without_code_with_reason(seeded):
    wo = _job()
    WorkOrderPhoto.objects.create(work_order=wo, image=SimpleUploadedFile("a.jpg", b"x", content_type="image/jpeg"))
    assert login(TECH).post(f"{A}/work-orders/{wo.pk}/complete/", {"report": "Done", "override_reason": "phone off"},
                            format="json").status_code == 400  # a technician can't skip the code
    r = login(OPS).post(f"{A}/work-orders/{wo.pk}/complete/", {"report": "Done", "override_reason": "Customer's phone is off"}, format="json")
    assert r.status_code == 200, r.content
    wo.refresh_from_db()
    assert wo.proof_override_reason and wo.customer_confirmed_at is None
