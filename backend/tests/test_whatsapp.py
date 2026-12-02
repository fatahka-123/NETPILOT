"""WhatsApp self-service: linking, plan, renewal with M-Pesa, faults, tracking, handover and the webhook."""
import hashlib
import hmac
import json

import pytest
from rest_framework.test import APIClient

from apps.notifications import whatsapp_bot as bot
from apps.notifications.models import WhatsAppConversation, WhatsAppMessage
from apps.payments.models import Payment
from apps.support.models import Ticket

from .conftest import login

pytestmark = pytest.mark.django_db
JOHN = "254722000002"  # John's registered phone in the demo data
SECRET = "test-app-secret"


def say(phone, text, **kw):
    conv = bot.receive(phone, text, **kw)
    return conv, conv.messages.filter(direction="out").order_by("-id").first().body


@pytest.fixture
def wa(seeded, settings):
    settings.WHATSAPP = {**settings.WHATSAPP, "MODE": "demo", "APP_SECRET": SECRET, "BUSINESS_NUMBER": "254700111222"}
    return True


def test_registered_number_is_recognised_and_sees_plan(wa):
    conv, reply = say(JOHN, "hi")
    assert conv.customer and conv.customer.user.email == "john@demo.netpilot.co.ke"
    assert "1 · My plan" in reply and "John" in reply
    _, reply = say(JOHN, "1")
    assert conv.customer.account_number in reply and "Plan:" in reply


def test_unknown_number_must_link_with_portal_code(wa):
    stranger = "254799000123"
    conv, reply = say(stranger, "1")
    assert conv.customer is None and "isn't linked" in reply  # no account data for an unknown number
    john = login("john@demo.netpilot.co.ke")
    code = john.post("/api/v1/notifications/whatsapp/link/").json()["code"]
    conv, reply = say(stranger, f"LINK {code}")
    conv.refresh_from_db()
    assert conv.customer.user.email == "john@demo.netpilot.co.ke"
    linked = john.get("/api/v1/notifications/whatsapp/link/").json()["linked"]
    assert any(x["phone"] == stranger for x in linked)
    _, reply = say(stranger, "LINK 000000")
    assert "isn't valid" in reply
    assert john.delete(f"/api/v1/notifications/whatsapp/link/?phone={stranger}").status_code == 204
    conv.refresh_from_db()
    assert conv.customer is None


def test_renew_sends_prompt_and_confirms_payment_on_whatsapp(wa):
    from apps.payments.services import simulate_demo_callback

    conv, _ = say(JOHN, "2")
    assert conv.state == "renew_confirm"
    conv, reply = say(JOHN, "yes")
    assert "enter your M-Pesa PIN" in reply
    pay = Payment.objects.filter(customer=conv.customer).latest("created_at")
    assert pay.purpose in ("renewal", "subscription") and pay.phone == JOHN
    conv.refresh_from_db()
    assert conv.context["pending_payment"] == pay.reference
    simulate_demo_callback(pay, success=True)
    last = conv.messages.filter(direction="out").latest("id").body
    assert "Payment received" in last
    # A second YES while nothing is pending just asks again; no extra prompt is sent.
    n = Payment.objects.count()
    say(JOHN, "yes")
    assert Payment.objects.count() == n


def test_failed_payment_is_reported(wa):
    from apps.payments.services import simulate_demo_callback

    say(JOHN, "2")
    conv, _ = say(JOHN, "yes")
    pay = Payment.objects.filter(customer=conv.customer).latest("created_at")
    simulate_demo_callback(pay, success=False)
    assert "didn't go through" in conv.messages.filter(direction="out").latest("id").body


def test_fault_opens_ticket_and_tracking_shows_it(wa):
    say(JOHN, "3")
    conv, _ = say(JOHN, "1")
    assert conv.state == "fault_details"
    conv, reply = say(JOHN, "No internet since morning, red light on router")
    t = Ticket.objects.get(customer=conv.customer, channel="whatsapp")
    assert t.category == "no_internet" and t.number in reply
    _, reply = say(JOHN, "4")
    assert t.number in reply


def test_handover_inbox_reply_and_back_to_bot(wa):
    conv, reply = say(JOHN, "5")
    assert conv.state == "handover" and "person will reply" in reply
    conv, _ = say(JOHN, "my router is blinking")
    assert conv.messages.filter(direction="out").count() == 1  # the bot stays quiet during a handover
    sup = login("support@demo.netpilot.co.ke")
    lst = sup.get("/api/v1/notifications/whatsapp/conversations/").json()
    rows = lst["results"] if isinstance(lst, dict) else lst
    assert rows[0]["id"] == conv.id and rows[0]["unread"] == 1
    msgs = sup.get(f"/api/v1/notifications/whatsapp/conversations/{conv.id}/messages/").json()
    assert msgs[-1]["body"] == "my router is blinking"
    r = sup.post(f"/api/v1/notifications/whatsapp/conversations/{conv.id}/reply/", {"body": "Hi John, restart it please"}, format="json")
    assert r.status_code == 200, r.content
    assert WhatsAppMessage.objects.filter(conversation=conv, is_bot=False, author__email="support@demo.netpilot.co.ke").exists()
    sup.post(f"/api/v1/notifications/whatsapp/conversations/{conv.id}/return_to_bot/")
    conv.refresh_from_db()
    assert conv.state == "menu"


def test_customers_cannot_read_the_inbox(wa):
    say(JOHN, "hi")
    john = login("john@demo.netpilot.co.ke")
    assert john.get("/api/v1/notifications/whatsapp/conversations/").status_code == 403


def _signed_post(payload, secret=SECRET):
    raw = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return APIClient().generic("POST", "/api/v1/notifications/whatsapp/webhook/", raw, content_type="application/json",
                               HTTP_X_HUB_SIGNATURE_256=sig)


def _meta(text, mid="wamid.1", frm=JOHN):
    return {"entry": [{"changes": [{"value": {"contacts": [{"wa_id": frm, "profile": {"name": "John O"}}],
                                              "messages": [{"from": frm, "id": mid, "type": "text", "text": {"body": text}}]}}]}]}


def test_webhook_verifies_signature_and_ignores_retries(wa):
    assert _signed_post(_meta("hi"), secret="wrong").status_code == 403
    assert not WhatsAppConversation.objects.exists()
    assert _signed_post(_meta("1")).status_code == 200
    assert _signed_post(_meta("1")).status_code == 200  # Meta retry of the same message
    conv = WhatsAppConversation.objects.get(phone=JOHN)
    assert conv.profile_name == "John O"
    assert conv.messages.filter(direction="in").count() == 1 and conv.messages.filter(direction="out").count() == 1


def test_webhook_verification_handshake(wa):
    from apps.notifications.whatsapp_config import resolve

    token = resolve()["verify_token"]
    c = APIClient()
    ok = c.get("/api/v1/notifications/whatsapp/webhook/", {"hub.mode": "subscribe", "hub.verify_token": token, "hub.challenge": "42"})
    assert ok.status_code == 200 and ok.content == b"42"
    bad = c.get("/api/v1/notifications/whatsapp/webhook/", {"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "42"})
    assert bad.status_code == 403


def test_settings_hide_secrets_and_simulator_works(wa):
    owner = login("owner@demo.netpilot.co.ke")
    r = owner.put("/api/v1/notifications/whatsapp/settings/", {"phone_number_id": "1234567890", "access_token": "EAAG-secret-token-xyz",
                                                               "business_number": "+254 700 111 222"}, format="json")
    assert r.status_code == 200, r.content
    body = r.json()
    assert "EAAG-secret-token-xyz" not in json.dumps(body)
    assert body["secrets"]["access_token"]["set"] and body["business_number"] == "254700111222"
    assert body["webhook_url"].endswith("/api/v1/notifications/whatsapp/webhook/")
    s = owner.post("/api/v1/notifications/whatsapp/simulate/", {"phone": "0722000002", "text": "1"}, format="json").json()
    assert s["customer"] and "Plan:" in s["replies"][0]
    sup = login("support@demo.netpilot.co.ke")
    assert sup.put("/api/v1/notifications/whatsapp/settings/", {"mode": "live"}, format="json").status_code == 403
