"""Owner's communications oversight, background sending and the self-reporting scheduler."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.core.models import SecurityAlert
from apps.customers.models import Customer
from apps.support.models import Ticket, TicketMessage

from .conftest import login

pytestmark = pytest.mark.django_db
OWNER = "owner@demo.netpilot.co.ke"


def _ticket(minutes_ago=0, priority="normal"):
    from apps.support.services import open_ticket

    c = Customer.objects.get(user__email="customer@demo.netpilot.co.ke")
    t = open_ticket(customer=c, subject="No internet since morning", description="Red light on router", priority=priority,
                    author=c.user)
    Ticket.objects.filter(pk=t.pk).update(created_at=timezone.now() - timedelta(minutes=minutes_ago), assigned_to=None,
                                          first_response_at=None, status="open")
    TicketMessage.objects.filter(ticket=t).update(created_at=timezone.now() - timedelta(minutes=minutes_ago))
    return t


def _items(client, view="all"):
    return {i["key"]: i for i in client.get(f"/api/v1/core/inbox/?view={view}").json()["items"]}


def test_unanswered_ticket_shows_up_and_escalates(seeded):
    t = _ticket(minutes_ago=120)
    owner = login(OWNER)
    item = _items(owner, "attention")[f"ticket:{t.pk}"]
    assert item["overdue"] and item["unseen"] and item["waiting_minutes"] >= 119
    assert owner.get("/api/v1/core/inbox/").json()["summary"]["overdue"] >= 1
    from apps.core import operations
    operations.watch()
    assert SecurityAlert.objects.filter(code="ops.unanswered", acknowledged_at__isnull=True).exists()


def test_owner_replies_and_customer_gets_it_then_new_message_reopens(seeded):
    from apps.notifications.models import Notification

    t = _ticket(minutes_ago=30)
    owner = login(OWNER)
    r = owner.post("/api/v1/core/inbox/", {"key": f"ticket:{t.pk}", "action": "reply", "body": "A technician is on the way."}, format="json")
    assert r.status_code == 200, r.content
    assert TicketMessage.objects.filter(ticket=t, body__startswith="A technician").exists()
    assert Notification.objects.filter(user=t.customer.user, body__icontains="technician").exists()
    assert not _items(owner, "attention").get(f"ticket:{t.pk}")
    from apps.support.services import add_message
    add_message(t, t.customer.user, "Still not working")        # customer writes again → back on the list
    assert _items(owner, "attention")[f"ticket:{t.pk}"]["waiting_on_staff"]


def test_owner_assigns_and_the_staff_member_is_told(seeded):
    from apps.accounts.models import User
    from apps.notifications.models import Notification

    t = _ticket(minutes_ago=5)
    agent = User.objects.get(email="support@demo.netpilot.co.ke")
    owner = login(OWNER)
    r = owner.post("/api/v1/core/inbox/", {"key": f"ticket:{t.pk}", "action": "assign", "assignee": agent.pk}, format="json")
    assert r.status_code == 200
    t.refresh_from_db()
    assert t.assigned_to == agent and t.status == "assigned"
    assert Notification.objects.filter(user=agent, title__icontains="assigned").exists()
    assert not _items(owner)[f"ticket:{t.pk}"]["unseen"]


def test_whatsapp_handover_and_enquiries_and_chats_are_covered(seeded):
    from apps.coverage.models import Lead
    from apps.notifications.models import WhatsAppConversation, WhatsAppMessage
    from apps.support.models import ChatMessage, ChatSession

    conv = WhatsAppConversation.objects.create(phone="254711222999", profile_name="Amina", state="handover",
                                               last_inbound_at=timezone.now() - timedelta(minutes=20))
    WhatsAppMessage.objects.create(conversation=conv, direction="in", body="I need a person please")
    lead = Lead.objects.create(name="Peter", phone="254722000111", source="website", stage="new")
    cust = Customer.objects.get(user__email="customer@demo.netpilot.co.ke")
    chat = ChatSession.objects.create(customer_user=cust.user, status="waiting", topic="Billing question")
    ChatMessage.objects.create(session=chat, author=cust.user, body="Hello?")
    owner = login(OWNER)
    items = _items(owner, "attention")
    assert items[f"whatsapp:{conv.pk}"]["overdue"]                       # 20 min > 10 min target
    assert f"lead:{lead.pk}" in items and f"chat:{chat.pk}" in items
    assert owner.post("/api/v1/core/inbox/", {"key": f"whatsapp:{conv.pk}", "action": "reply", "body": "Hi Amina, I'm here."},
                      format="json").status_code == 200
    assert WhatsAppMessage.objects.filter(conversation=conv, direction="out", is_bot=False).exists()
    assert owner.post("/api/v1/core/inbox/", {"key": f"lead:{lead.pk}", "action": "reply", "body": "Hi Peter, we cover your area."},
                      format="json").status_code == 200
    lead.refresh_from_db()
    assert lead.stage == "contacted" and "we cover your area" in lead.notes
    assert owner.post("/api/v1/core/inbox/", {"key": f"chat:{chat.pk}", "action": "reply", "body": "Hi, how can I help?"},
                      format="json").status_code == 200
    chat.refresh_from_db()
    assert chat.agent is not None and chat.status == "active"


def test_undelivered_messages_can_be_resent(seeded):
    from apps.notifications.models import NotificationDelivery

    cust = Customer.objects.get(user__email="customer@demo.netpilot.co.ke")
    d = NotificationDelivery.objects.create(user=cust.user, channel="sms", code="generic", destination="254712345678",
                                            body="Your code is ready", status="failed", attempts=3, error="provider down")
    owner = login(OWNER)
    assert f"undelivered:{d.pk}" in _items(owner, "attention")
    assert owner.post("/api/v1/core/inbox/", {"key": f"undelivered:{d.pk}", "action": "retry"}, format="json").status_code == 200
    d.refresh_from_db()
    assert d.status != "failed"


def test_only_the_owner_side_sees_the_overview(seeded):
    for who in ("support@demo.netpilot.co.ke", "customer@demo.netpilot.co.ke"):
        assert login(who).get("/api/v1/core/inbox/").status_code == 403


# ------------------------------------------------------------------ no delays
@pytest.mark.django_db(transaction=True)
def test_notifications_go_out_in_the_background(settings, monkeypatch):
    import time

    from apps.notifications import providers, services
    from apps.notifications.models import NotificationDelivery

    from apps.accounts.models import User

    settings.NETPILOT_ASYNC_DELIVERY = True  # real commits here (transaction=True), so the background sender sees the row
    User.objects.create_user(email="bg@example.com", password="Background-2026!", role="customer", phone="254712340000")
    monkeypatch.setattr(providers, "send_sms", lambda to, text: (time.sleep(1.5), {"status": "sent"})[1])
    user = User.objects.get(email="bg@example.com")
    t0 = time.monotonic()
    [d] = [x for x in services.notify(user, "generic", {"title": "Hi", "body": "Test"}, channels=["sms"]) if x.channel == "sms"]
    assert time.monotonic() - t0 < 1.0            # the caller didn't wait for the slow SMS provider
    for _ in range(40):
        d.refresh_from_db()
        if d.status == "sent":
            break
        time.sleep(0.1)
    assert d.status == "sent"


def test_a_failing_job_raises_an_alert_and_clears_it_when_fixed(seeded, settings, monkeypatch):
    from apps.core.management.commands import run_scheduler as rs

    monkeypatch.setattr(rs, "close_old_connections", lambda: None)  # the real scheduler runs each job on its own connection

    book = rs.JobBook(["flaky"])
    bad = {"task": "tests.test_communications._boom"}
    for _ in range(3):
        book.jobs["flaky"]["running"] = True
        rs._run_job("flaky", bad, 60, book)
    assert SecurityAlert.objects.filter(code="ops.job_failing.flaky", acknowledged_at__isnull=True).exists()
    rs._run_job("flaky", {"task": "tests.test_communications._ok"}, 60, book)
    assert not SecurityAlert.objects.filter(code="ops.job_failing.flaky", acknowledged_at__isnull=True).exists()
    assert book.snapshot()["flaky"]["failures_in_a_row"] == 0


def _boom():
    raise RuntimeError("database unreachable")


def _ok():
    return "fine"
