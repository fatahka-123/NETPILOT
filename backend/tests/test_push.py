"""Installable app notifications (web push): keys made once, devices subscribe, alerts arrive, dead devices removed."""
import pytest

from apps.notifications import webpush
from apps.notifications.models import NotificationDelivery, PushSubscription
from apps.notifications.services import notify

from .conftest import login

pytestmark = pytest.mark.django_db
SUB = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc123", "keys": {"p256dh": "BPk3" + "A" * 80, "auth": "tok" + "B" * 19}}


def test_key_is_made_once_and_the_private_half_is_never_shown(seeded):
    c = login("customer@demo.netpilot.co.ke")
    k1 = c.get("/api/v1/notifications/push-subscriptions/key/").json()["public_key"]
    k2 = c.get("/api/v1/notifications/push-subscriptions/key/").json()["public_key"]
    assert k1 == k2 and len(k1) > 80
    from apps.core.models import SystemSetting

    stored = SystemSetting.get("push.vapid")
    assert "BEGIN" not in stored["private"]  # encrypted at rest


def test_subscribe_send_and_dead_devices_are_dropped(seeded, monkeypatch):
    import pywebpush

    c = login("customer@demo.netpilot.co.ke")
    r = c.post("/api/v1/notifications/push-subscriptions/subscribe/", {"subscription": SUB}, format="json")
    assert r.status_code == 201 and r.json()["devices"] == 1
    # Same phone again: no duplicate
    c.post("/api/v1/notifications/push-subscriptions/subscribe/", {"subscription": SUB}, format="json")
    assert PushSubscription.objects.filter(endpoint=SUB["endpoint"]).count() == 1
    sent = []
    monkeypatch.setattr(pywebpush, "webpush", lambda **kw: sent.append(kw))
    user = PushSubscription.objects.get(endpoint=SUB["endpoint"]).user
    notify(user, "generic", {"title": "Plan ends tomorrow", "body": "Renew to stay online"})
    assert sent and "Plan ends tomorrow" in sent[0]["data"]
    assert NotificationDelivery.objects.filter(user=user, channel="push", status="sent").exists()

    class Gone(pywebpush.WebPushException):
        def __init__(self):
            super().__init__("gone")
            self.response = type("R", (), {"status_code": 410})()

    def gone(**kw):
        raise Gone()

    monkeypatch.setattr(pywebpush, "webpush", gone)
    assert webpush.send(user, "x", "y")["status"] == "skipped"
    assert not PushSubscription.objects.filter(endpoint=SUB["endpoint"]).exists()


def test_no_push_record_for_people_without_the_app(seeded):
    from apps.accounts.models import User

    u = User.objects.get(email="customer@demo.netpilot.co.ke")
    u.push_subscriptions.all().delete()
    notify(u, "generic", {"title": "t", "body": "b"})
    assert not NotificationDelivery.objects.filter(user=u, channel="push").exists()


def test_bad_or_someone_elses_subscription_handling(seeded):
    c = login("customer@demo.netpilot.co.ke")
    assert c.post("/api/v1/notifications/push-subscriptions/subscribe/",
                  {"subscription": {"endpoint": "http://evil", "keys": {}}}, format="json").status_code == 400
    c.post("/api/v1/notifications/push-subscriptions/subscribe/", {"subscription": SUB}, format="json")
    # The phone is handed to another person who signs in: it's now theirs, not the first customer's
    b = login("business@demo.netpilot.co.ke")
    b.post("/api/v1/notifications/push-subscriptions/subscribe/", {"subscription": SUB}, format="json")
    assert PushSubscription.objects.get(endpoint=SUB["endpoint"]).user.email == "business@demo.netpilot.co.ke"
    assert c.get("/api/v1/notifications/push-subscriptions/").json()["count"] == 0
    # Staff with notification rights still only see their own devices
    assert login("owner@demo.netpilot.co.ke").get("/api/v1/notifications/push-subscriptions/").json()["count"] == 0
