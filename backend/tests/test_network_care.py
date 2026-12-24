"""Network care: outage messages wait out blips (with Hold), planned-work warnings, IP conflicts, PPPoE reconnects,
weekly summary."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.network import care, monitoring
from apps.network.models import NetworkIncident, PPPoEAccount, PPPoEReconnect, Router
from apps.notifications.models import NotificationDelivery
from apps.subscriptions.models import Subscription

from .conftest import login

pytestmark = pytest.mark.django_db


@pytest.fixture
def phone(monkeypatch):
    sent = []
    monkeypatch.setattr("apps.core.alerts.notify_owner", lambda title, body, **k: sent.append((title, body)) or True)
    return sent


def _site(name="Mast router"):
    r = Router.objects.create(name=name, host="10.50.0.1", status="online", is_managed=True, is_demo=False, last_seen_at=timezone.now())
    sub = Subscription.objects.filter(status="active").first()
    Subscription.objects.filter(pk=sub.pk).update(router=r)
    return r, sub


def _told(sub, since_id, code):
    return NotificationDelivery.objects.filter(id__gt=since_id, user=sub.customer.user, code=code).exists()


def _last():
    return NotificationDelivery.objects.order_by("-id").values_list("id", flat=True).first() or 0


def test_short_blip_sends_nothing(seeded, phone):
    r, sub = _site()
    last = _last()
    inc = monitoring.detect_outage(r)
    assert inc.notify_at and not inc.customers_notified_at
    assert "1 customer will get a WhatsApp" in phone[-1][1] or "customers will get a WhatsApp" in phone[-1][1]
    assert not _told(sub, last, "service_interruption")
    r.status = "offline"; r.save()  # still offline when auto-resolve runs? no — it comes back:
    r.status = "online"; r.save()
    monitoring.auto_resolve_incidents(r)
    inc.refresh_from_db()
    assert inc.status == "resolved"
    assert care.send_due_outage_messages(timezone.now() + timedelta(minutes=10)) == 0
    assert not _told(sub, last, "service_interruption") and not _told(sub, last, "network_restored")


def test_real_outage_told_after_hold_then_restored(seeded, phone):
    r, sub = _site()
    last = _last()
    inc = monitoring.detect_outage(r)
    Router.objects.filter(pk=r.pk).update(status="offline")
    assert care.send_due_outage_messages(timezone.now() + timedelta(minutes=2)) == 0  # still within the hold time
    assert care.send_due_outage_messages(timezone.now() + timedelta(minutes=6)) >= 1
    assert _told(sub, last, "service_interruption")
    chans = set(NotificationDelivery.objects.filter(id__gt=last, user=sub.customer.user).values_list("channel", flat=True))
    assert "sms" not in chans
    assert care.send_due_outage_messages(timezone.now() + timedelta(minutes=7)) == 0  # once
    Router.objects.filter(pk=r.pk).update(status="online")
    monitoring.auto_resolve_incidents(Router.objects.get(pk=r.pk))
    assert _told(sub, last, "network_restored")
    assert inc.pk


def test_hold_stops_messages_and_needs_manage(seeded, phone):
    r, sub = _site()
    last = _last()
    inc = monitoring.detect_outage(r)
    Router.objects.filter(pk=r.pk).update(status="offline")
    assert login("tech@demo.netpilot.co.ke").post(f"/api/v1/network/incidents/{inc.id}/hold/", {"held": True}, format="json").status_code == 403
    noc = login("noc@demo.netpilot.co.ke")
    assert noc.post(f"/api/v1/network/incidents/{inc.id}/hold/", {"held": True}, format="json").json()["messages_held"] is True
    assert care.send_due_outage_messages(timezone.now() + timedelta(minutes=10)) == 0 and not _told(sub, last, "service_interruption")
    aud = noc.get(f"/api/v1/network/incidents/{inc.id}/audience/").json()
    assert aud["customers"] >= 1 and aud["held"] is True


def test_hold_time_zero_tells_at_once(seeded, phone):
    login("owner@demo.netpilot.co.ke").post("/api/v1/ops/device-care/settings/", {"outage_hold_minutes": 0}, format="json")
    r, sub = _site()
    last = _last()
    monitoring.detect_outage(r)
    assert _told(sub, last, "service_interruption")


def test_planned_work_warned_once_the_day_before(seeded):
    r, sub = _site()
    now = timezone.now()
    far = NetworkIncident.objects.create(reference="INCP1", title="Mast move", is_planned=True, started_at=now + timedelta(days=3))
    soon = NetworkIncident.objects.create(reference="INCP2", title="Power work", is_planned=True, started_at=now + timedelta(hours=20))
    far.affected_routers.add(r); soon.affected_routers.add(r)
    last = _last()
    assert care.prewarn_planned(now) >= 1
    soon.refresh_from_db(); far.refresh_from_db()
    assert soon.prewarned_at and not far.prewarned_at
    msg = NotificationDelivery.objects.filter(id__gt=last, user=sub.customer.user, code="maintenance_scheduled").first()
    assert msg and "Power work" in msg.body and "sms" != msg.channel
    assert care.prewarn_planned(now) == 0  # once
    cal = login("tech@demo.netpilot.co.ke").get("/api/v1/network/care/calendar/").json()
    assert [x["reference"] for x in cal["rows"]] == ["INCP2", "INCP1"] and cal["rows"][0]["warned_at"]


def test_ip_conflicts(seeded, monkeypatch):
    from apps.network import mikrotik

    r = Router.objects.create(name="LAN router", host="10.50.0.9", status="online", is_managed=True)
    data = {"ip/arp": [{"address": "192.168.88.10", "mac-address": "AA:AA:AA:AA:AA:01", "interface": "bridge"},
                       {"address": "192.168.88.20", "mac-address": "AA:AA:AA:AA:AA:02", "interface": "bridge"},
                       {"address": "192.168.88.1", "mac-address": "AA:AA:AA:AA:AA:09", "interface": "bridge"}],
            "ip/dhcp-server/lease": [{"address": "192.168.88.10", "mac-address": "BB:BB:BB:BB:BB:01", "dynamic": "false", "host-name": "cctv"},
                                     {"address": "192.168.88.20", "mac-address": "aa:aa:aa:aa:aa:02", "host-name": "phone"}],
            "ip/address": [{"address": "192.168.88.1/24", "interface": "bridge"}]}
    monkeypatch.setattr(mikrotik, "call", lambda router, op, path: data[path])
    res = login("tech@demo.netpilot.co.ke").get(f"/api/v1/ops/routers/{r.id}/ip-conflicts/").json()
    kinds = {(x["ip"], x["kind"]) for x in res["rows"]}
    assert ("192.168.88.10", "Two devices, one address") in kinds
    assert ("192.168.88.1", "A device is using the router's own address") in kinds
    assert not any(ip == "192.168.88.20" for ip, _ in kinds)  # same device (MAC case differs)


def test_uptime_text():
    assert care.uptime_seconds("1w2d3h4m5s") == 604800 + 2 * 86400 + 3 * 3600 + 245
    assert care.uptime_seconds("00:12:05") == 725 and care.uptime_seconds("") is None


def test_reconnects_recorded_and_listed(seeded):
    r = Router.objects.create(name="Home router", host="10.50.1.1", status="online", is_managed=True, is_demo=False)
    acc = PPPoEAccount.objects.first()
    now = timezone.now()
    care.record_sessions(r, [{"name": acc.username, "uptime": "3h"}], now)  # first sight: no reconnect
    assert not PPPoEReconnect.objects.filter(account=acc).exists()
    care.record_sessions(r, [{"name": acc.username, "uptime": "3h5m"}], now + timedelta(minutes=5))  # same session
    assert not PPPoEReconnect.objects.filter(account=acc).exists()
    for i in range(1, 6):  # reconnects every 10 minutes
        care.record_sessions(r, [{"name": acc.username, "uptime": "1m"}], now + timedelta(minutes=10 * i))
    assert PPPoEReconnect.objects.filter(account=acc).count() == 5
    rows = login("tech@demo.netpilot.co.ke").get("/api/v1/network/care/reconnects/").json()["rows"]
    row = next(x for x in rows if x["login"] == acc.username)
    assert row["today"] == 5 and row["router"] == "Home router"
    demo = Router.objects.filter(is_demo=True).first()
    assert care.record_sessions(demo, [{"name": acc.username, "uptime": "1s"}]) == 0  # sample routers are ignored


def test_weekly_summary_monday_once(seeded, phone):
    Router.objects.create(name="Summary router", host="10.50.2.1", status="online", is_managed=True, is_demo=False)
    monday = timezone.make_aware(timezone.datetime(2026, 12, 28, 9, 0))
    assert care.weekly_summary(monday) is not None and phone[-1][0] == "NetPilot weekly network summary"
    n = len(phone)
    assert care.weekly_summary(monday + timedelta(hours=1)) is None and len(phone) == n
    assert care.weekly_summary(monday + timedelta(days=2)) is None
