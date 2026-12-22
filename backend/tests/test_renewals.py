"""Customers follow-ups: renewal reminders (WhatsApp / SMS / Telegram), expiring-soon and win-back lists, "Renew now",
service state in the customer list, coloured map, duplicate names, bulk actions on ticked customers — and never free
internet."""
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.catalog.models import Product
from apps.customers.models import Customer
from apps.network.models import PPPoEAccount, Router
from apps.notifications import telegram as tg
from apps.notifications.models import NotificationDelivery, NotificationPreference
from apps.ops import renewals
from apps.payments.models import Payment
from apps.subscriptions.models import Subscription, SubscriptionEvent

from .conftest import login

pytestmark = pytest.mark.django_db
R = "/api/v1/ops/renewals"


def _sub(account):
    c = Customer.objects.get(account_number=account)
    return c, c.subscriptions.filter(package__category="internet").order_by("-created_at").first()


def _ending_in(account, hours):
    c, s = _sub(account)
    Subscription.objects.filter(pk=s.pk).update(status="active", expires_at=timezone.now() + timedelta(hours=hours))
    s.refresh_from_db()
    return c, s


def _ended(account, days):
    c, s = _sub(account)
    Subscription.objects.filter(pk=s.pk).update(status="expired", expires_at=timezone.now() - timedelta(days=days))
    Customer.objects.filter(pk=c.pk).update(status="expired")
    s.refresh_from_db()
    return c, s


def test_expiring_soon_and_win_back_lists(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    _, soon = _ending_in("NP26000001", 30)
    _, later = _ending_in("NP26000002", 24 * 6)
    _, gone = _ended("NP26000003", 4)
    _, old = _ended("NP26000004", 50)
    exp = owner.get(f"{R}/expiring/?days=3").json()["results"]
    ids = [r["id"] for r in exp]
    assert soon.pk in ids and later.pk not in ids
    row = next(r for r in exp if r["id"] == soon.pk)
    assert 29 <= row["hours_left"] <= 30 and row["last_reminded_at"] is None
    assert later.pk in [r["id"] for r in owner.get(f"{R}/expiring/?days=7").json()["results"]]
    wb = owner.get(f"{R}/winback/?days=30").json()["results"]
    assert gone.pk in [r["id"] for r in wb] and old.pk not in [r["id"] for r in wb]
    assert next(r for r in wb if r["id"] == gone.pk)["days_since"] == 4
    # renewed customers are not "to win back"
    Subscription.objects.create(customer=gone.customer, package=gone.package, status="active",
                                expires_at=timezone.now() + timedelta(days=30), router=gone.router)
    assert gone.pk not in [r["id"] for r in owner.get(f"{R}/winback/?days=30").json()["results"]]


def test_remind_by_whatsapp_and_sms_with_own_renew_link(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    c, s = _ending_in("NP26000001", 20)
    for ch in ("whatsapp", "sms"):
        r = owner.post(f"{R}/remind/", {"ids": [s.pk], "channel": ch, "kind": "expiring"}, format="json").json()
        assert r["sent"] == 1 and r["failed"] == 0, r
        d = NotificationDelivery.objects.filter(user=c.user, channel=ch, code="renewal_expiring").latest("pk")
        assert "/renew/" in d.body and s.package.name in d.body and c.user.first_name in d.body
    ev = SubscriptionEvent.objects.filter(subscription=s, event="reminder_sent")
    assert ev.count() == 2
    row = next(r for r in owner.get(f"{R}/expiring/").json()["results"] if r["id"] == s.pk)
    assert row["last_reminded_at"] and row["last_reminded_by"] == "sms"
    # a custom message without {link} still gets the link
    owner.post(f"{R}/remind/", {"ids": [s.pk], "channel": "sms", "text": "Hello {name}"}, format="json")
    assert "/renew/" in NotificationDelivery.objects.filter(user=c.user, channel="sms").latest("pk").body


def test_telegram_connect_then_remind(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    c, s = _ending_in("NP26000002", 10)
    r = owner.post(f"{R}/remind/", {"ids": [s.pk], "channel": "telegram"}, format="json").json()
    assert r["sent"] == 0 and r["skipped"] == 1 and "not connected to Telegram" in r["problems"][0]
    # The customer opens their link and presses Start: Telegram calls the webhook (signed with NetPilot's secret).
    hook = "/api/v1/notifications/telegram/webhook/"
    upd = {"message": {"chat": {"id": 7788}, "text": f"/start {tg.start_code(c.user)}"}}
    assert APIClient().post(hook, upd, format="json").status_code == 403  # no secret: refused
    assert APIClient().post(hook, upd, format="json", HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=tg.webhook_secret()).status_code == 200
    assert NotificationPreference.objects.get(user=c.user).telegram_chat_id == "7788"
    # a forged code connects nobody
    bad = {"message": {"chat": {"id": 9999}, "text": f"/start {c.user.pk}-0000000000"}}
    APIClient().post(hook, bad, format="json", HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=tg.webhook_secret())
    assert not NotificationPreference.objects.filter(telegram_chat_id="9999").exists()
    r = owner.post(f"{R}/remind/", {"ids": [s.pk], "channel": "telegram"}, format="json").json()
    assert r["sent"] == 1, r
    d = NotificationDelivery.objects.filter(user=c.user, channel="telegram").latest("pk")
    assert d.destination == "7788" and d.status == "simulated" and "/renew/" in d.body
    # staff message on Telegram works too; /stop disconnects
    assert owner.post(f"/api/v1/ops/customers/{c.pk}/message/", {"channel": "telegram", "text": "Hi {name}"}, format="json").status_code == 200
    APIClient().post(hook, {"message": {"chat": {"id": 7788}, "text": "/stop"}}, format="json",
                     HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=tg.webhook_secret())
    assert NotificationPreference.objects.get(user=c.user).telegram_chat_id == ""


def test_telegram_settings_and_links(seeded, monkeypatch):
    owner = login("owner@demo.netpilot.co.ke")
    st = owner.get("/api/v1/notifications/telegram/settings/").json()
    assert st["mode"] == "demo" and not st["token"]["set"]
    assert owner.put("/api/v1/notifications/telegram/settings/", {"bot_token": "nope"}, format="json").status_code == 400
    monkeypatch.setattr(tg, "check_bot", lambda token: "netpilot_busia_bot")
    calls = []
    monkeypatch.setattr(tg, "set_webhook", lambda token: calls.append(token))
    tok = "123456789:AAEabcdefghijklmnopqrstuvwxyz0123456"
    st = owner.put("/api/v1/notifications/telegram/settings/", {"bot_token": tok}, format="json").json()
    assert st["bot_username"] == "netpilot_busia_bot" and st["token"]["set"] and tok not in str(st)
    st = owner.put("/api/v1/notifications/telegram/settings/", {"mode": "live"}, format="json").json()
    assert st["mode"] == "live" and calls == [tok]
    c, _ = _sub("NP26000001")
    link = owner.get(f"/api/v1/notifications/telegram/link/?customer={c.pk}").json()
    assert link["link"].startswith("https://t.me/netpilot_busia_bot?start=") and not link["connected"]
    me = login("customer@demo.netpilot.co.ke").get("/api/v1/notifications/telegram/link/").json()
    assert me["link"].endswith(tg.start_code(Customer.objects.get(user__email="customer@demo.netpilot.co.ke").user))
    # only managers change it; a customer can't read another customer's link
    assert login("support@demo.netpilot.co.ke").put("/api/v1/notifications/telegram/settings/", {"mode": "demo"}, format="json").status_code == 403
    assert login("customer@demo.netpilot.co.ke").get(f"/api/v1/notifications/telegram/link/?customer={c.pk}").status_code == 403


def test_renew_now_sends_an_mpesa_request_and_gives_nothing_free(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    c, s = _ended("NP26000003", 2)
    before = Payment.objects.count()
    r = owner.post(f"{R}/renew-now/", {"subscription": s.pk}, format="json")
    assert r.status_code == 200, r.content
    assert Payment.objects.count() == before + 1 and c.user.phone in r.json()["detail"]
    s.refresh_from_db()
    assert s.status == "expired"  # still off until the customer pays
    assert login("support@demo.netpilot.co.ke").post(f"{R}/renew-now/", {"subscription": s.pk}, format="json").status_code == 403


def test_service_state_in_customer_list_and_map(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    on, s_on = _ending_in("NP26000001", 24 * 10)
    off, s_off = _ending_in("NP26000002", 24 * 2)
    gone, _ = _ended("NP26000003", 3)
    router = Router.objects.filter(is_managed=True).first()
    renewals.record_presence(router, [PPPoEAccount.objects.get(subscription=s_off).username])
    PPPoEAccount.objects.filter(subscription=s_off).update(last_online_at=timezone.now() - timedelta(hours=3))
    renewals.record_presence(router, [PPPoEAccount.objects.get(subscription=s_on).username])
    renewals.mark_presence_checked()
    rows = {c["account_number"]: c for c in owner.get("/api/v1/customers/customers/?page_size=50").json()["results"]}
    a, b, g = rows["NP26000001"]["service"], rows["NP26000002"]["service"], rows["NP26000003"]["service"]
    assert a["connection"] == "online" and 9 < a["days_left"] <= 10 and a["plan_status"] == "active"
    assert b["connection"] == "offline" and b["last_online_at"] and 1 < b["days_left"] <= 2
    assert g["plan_status"] == "expired" and g["days_left"] < 0
    assert "month_bytes" in a
    pts = {p["account"]: p["status"] for p in owner.get("/api/v1/ops/customer-map/").json()["results"]}
    assert pts.get("NP26000003") == "expired"
    assert pts.get("NP26000001") == "online"


def test_session_check_records_who_is_online(seeded):
    from apps.core.operations import audit_router_sessions

    audit_router_sessions()
    assert PPPoEAccount.objects.filter(last_online_at__isnull=False).exists()


def test_duplicate_name_is_flagged(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    c = Customer.objects.get(account_number="NP26000002")
    full = c.user.get_full_name()
    res = owner.get(f"/api/v1/ops/customers/duplicates/?name={full}").json()["results"]
    assert any(r["id"] == c.pk and r["matched"] == "name" for r in res)
    assert owner.get("/api/v1/ops/customers/duplicates/?name=Totally Different").json()["results"] == []


def test_bulk_message_plan_and_router_for_ticked_customers(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    a, sa = _sub("NP26000001")
    b, sb = _sub("NP26000002")
    r = owner.post("/api/v1/ops/customers/bulk/", {"customers": [a.pk, b.pk], "action": "message", "channel": "sms",
                                                    "text": "Hi {name}, maintenance tonight."}, format="json").json()
    assert r["sent"] == 2
    assert "maintenance" in NotificationDelivery.objects.filter(user=a.user, channel="sms").latest("pk").body
    # telegram to people who haven't connected: reported, not crashed
    r = owner.post("/api/v1/ops/customers/bulk/", {"customers": [a.pk], "action": "message", "channel": "telegram",
                                                    "text": "Hi"}, format="json").json()
    assert r["failed"] == 1 and "Telegram" in r["problems"][0]
    new = Product.objects.filter(category="internet", internet__service_type="pppoe", is_active=True).exclude(pk=sa.package_id).first()
    assert owner.post("/api/v1/ops/customers/bulk/", {"customers": [a.pk, b.pk], "action": "plan", "plan": new.pk,
                                                       "reason": "x"}, format="json").status_code == 400  # reason too short
    r = owner.post("/api/v1/ops/customers/bulk/", {"customers": [a.pk, b.pk], "action": "plan", "plan": new.pk,
                                                    "reason": "Estate upgrade"}, format="json").json()
    assert r["affected"] == 2
    sa.refresh_from_db(); sb.refresh_from_db()
    assert sa.package_id == new.pk and sb.package_id == new.pk
    other = Router.objects.create(name="NEW-TOWER", host="10.9.9.9", is_managed=True, role="core")
    r = owner.post("/api/v1/ops/customers/bulk/", {"customers": [a.pk], "action": "router", "router": other.pk,
                                                    "reason": "Moved to new tower"}, format="json").json()
    assert r["affected"] == 1
    assert PPPoEAccount.objects.get(subscription=sa).router_id == other.pk
    assert PPPoEAccount.objects.get(subscription=sb).router_id != other.pk  # only the ticked customer
    assert login("support@demo.netpilot.co.ke").post("/api/v1/ops/customers/bulk/", {"customers": [a.pk], "action": "plan",
                                                                                     "plan": new.pk, "reason": "Estate upgrade"},
                                                     format="json").status_code == 403
