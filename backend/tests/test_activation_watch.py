"""Activation watch: paid-not-connected, offline too long, outage compensation drafts, Wi-Fi code history, technician
read-only lists and automatic renew links."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.network.models import NetworkAlert, PPPoEAccount
from apps.notifications.models import NotificationDelivery
from apps.ops import watchers
from apps.ops.models import CompensationRun
from apps.ops.renewals import mark_presence_checked
from apps.subscriptions.models import Subscription
from apps.support.models import Ticket

from .conftest import login

pytestmark = pytest.mark.django_db
L = "/api/v1/ops/lists"


def _live_plan():
    s = (Subscription.objects.filter(package__category="internet", status="active").exclude(pppoe=None)
         .select_related("pppoe__router", "customer__user").first())
    s.pppoe.router.status = "online"
    s.pppoe.router.save(update_fields=["status"])
    return s


def test_paid_not_connected_is_listed_and_the_office_told_once(seeded, monkeypatch):
    from apps.ops import activations

    monkeypatch.setattr(activations, "online_logins", lambda: {})  # the demo router reports everyone online
    now = timezone.now()
    s = _live_plan()
    Subscription.objects.filter(pk=s.pk).update(starts_at=now - timedelta(hours=8))
    PPPoEAccount.objects.filter(pk=s.pppoe.pk).update(last_online_at=None)
    from apps.network.models import UsageRecord

    UsageRecord.objects.filter(subscription=s).delete()
    owner = login("owner@demo.netpilot.co.ke")
    rows = owner.get(f"{L}/never/").json()["results"]
    assert any(r["id"] == s.pk and "not online since" in r["reason"] for r in rows)
    assert watchers.alert_never_connected() >= 1
    assert watchers.alert_never_connected() == 0  # once per plan
    # once they come online they drop off the list
    PPPoEAccount.objects.filter(pk=s.pppoe.pk).update(last_online_at=now)
    assert not any(r["id"] == s.pk for r in owner.get(f"{L}/never/").json()["results"])


def test_offline_too_long_gets_one_whatsapp_and_one_ticket(seeded):
    now = timezone.now()
    s = _live_plan()
    Subscription.objects.filter(pk=s.pk).update(starts_at=now - timedelta(days=5))
    PPPoEAccount.objects.filter(pk=s.pppoe.pk).update(last_online_at=now - timedelta(hours=30))
    Ticket.objects.filter(customer=s.customer).update(status="closed")
    mark_presence_checked()
    out = watchers.offline_too_long()
    assert out["tickets"] >= 1 and out["messaged"] >= 1
    assert NotificationDelivery.objects.filter(user=s.customer.user, channel="whatsapp", code="offline_check").count() == 1
    t = Ticket.objects.filter(customer=s.customer, channel="system", category="no_internet").first()
    assert t and "Offline for over" in t.subject
    watchers.offline_too_long()  # same offline spell: nothing more
    assert NotificationDelivery.objects.filter(user=s.customer.user, code="offline_check").count() == 1
    assert Ticket.objects.filter(customer=s.customer, channel="system").count() == 1


def test_offline_check_waits_for_fresh_data_and_skips_router_outages(seeded):
    from apps.core.models import SystemSetting
    from apps.ops.renewals import PRESENCE_KEY

    now = timezone.now()
    s = _live_plan()
    Subscription.objects.filter(pk=s.pk).update(starts_at=now - timedelta(days=5))
    PPPoEAccount.objects.filter(pk=s.pppoe.pk).update(last_online_at=now - timedelta(hours=30))
    SystemSetting.objects.filter(key=PRESENCE_KEY).delete()
    assert "skipped" in watchers.offline_too_long()
    mark_presence_checked()
    s.pppoe.router.status = "offline"
    s.pppoe.router.save(update_fields=["status"])
    watchers.offline_too_long()
    assert not NotificationDelivery.objects.filter(user=s.customer.user, code="offline_check").exists()


def test_router_outage_drafts_a_compensation_that_waits_for_approval(seeded):
    now = timezone.now()
    s = _live_plan()
    a = NetworkAlert.objects.create(kind="router_offline", severity="critical", router=s.pppoe.router, message="down")
    NetworkAlert.objects.filter(pk=a.pk).update(created_at=now - timedelta(minutes=95), resolved_at=now - timedelta(minutes=5))
    before = Subscription.objects.get(pk=s.pk).expires_at
    assert watchers.draft_outage_compensations() == 1
    assert watchers.draft_outage_compensations() == 0  # once per outage
    run = CompensationRun.objects.get(source_alert=a)
    assert run.drafted_automatically and run.status == "preview" and run.minutes == 90 and run.affected
    assert Subscription.objects.get(pk=s.pk).expires_at == before  # nothing added until approved
    owner = login("owner@demo.netpilot.co.ke")
    drafts = owner.get("/api/v1/ops/compensations/?status=preview&drafted_automatically=true").json()["results"]
    assert [d["id"] for d in drafts] == [run.id]
    assert login("support@demo.netpilot.co.ke").post(f"/api/v1/ops/compensations/{run.id}/dismiss/").status_code == 403
    assert owner.post(f"/api/v1/ops/compensations/{run.id}/apply/").status_code == 200
    assert Subscription.objects.get(pk=s.pk).expires_at == before + timedelta(minutes=90)


def test_short_outages_are_not_drafted_and_a_draft_can_be_dismissed(seeded):
    now = timezone.now()
    s = _live_plan()
    short = NetworkAlert.objects.create(kind="router_offline", router=s.pppoe.router, message="blip")
    NetworkAlert.objects.filter(pk=short.pk).update(created_at=now - timedelta(minutes=20), resolved_at=now - timedelta(minutes=5))
    assert watchers.draft_outage_compensations() == 0
    long = NetworkAlert.objects.create(kind="router_offline", router=s.pppoe.router, message="down")
    NetworkAlert.objects.filter(pk=long.pk).update(created_at=now - timedelta(minutes=50), resolved_at=now - timedelta(minutes=2))
    watchers.draft_outage_compensations()
    run = CompensationRun.objects.get(source_alert=long)
    owner = login("owner@demo.netpilot.co.ke")
    assert owner.post(f"/api/v1/ops/compensations/{run.id}/dismiss/").json()["status"] == "dismissed"
    assert owner.post(f"/api/v1/ops/compensations/{run.id}/apply/").status_code == 400
    assert CompensationRun.objects.get(pk=run.pk).status == "dismissed"


def test_wifi_code_history_tells_the_whole_story(seeded):
    from rest_framework.test import APIClient

    from apps.hotspot.models import HotspotLocation, HotspotPurchase

    loc = HotspotLocation.objects.get(slug="kitengela-mall")
    c = APIClient()
    r = c.post("/api/v1/hotspot/portal/purchase/", {"location": loc.slug, "package": loc.packages.first().id, "phone": "0799400111",
                                                    "accept_terms": True, "mac": "AA:BB:CC:40:00:01"}, format="json").json()
    c.post(f"/api/v1/hotspot/portal/purchase/{r['purchase_id']}/simulate/", {"success": True, "token": r["token"]}, format="json")
    code = HotspotPurchase.objects.get(pk=r["purchase_id"]).voucher.code
    c.post("/api/v1/hotspot/portal/login/", {"location": loc.slug, "code": code, "mac": "AA:BB:CC:40:00:01"}, format="json")
    h = login("owner@demo.netpilot.co.ke").get(f"/api/v1/ops/wifi-codes/{code.lower()}/history/").json()
    whats = " | ".join(e["what"] for e in h["events"])
    assert h["bought"] == "M-Pesa" and h["phone"] == "254799400111" and h["sign_ins"] >= 1
    assert "Bought by M-Pesa" in whats and "First used" in whats and "Signed in on AA:BB:CC:40:00:01" in whats
    assert login("support@demo.netpilot.co.ke").get(f"/api/v1/ops/wifi-codes/{code}/history/").status_code == 200
    assert login("tech@demo.netpilot.co.ke").get(f"/api/v1/ops/wifi-codes/{code}/history/").status_code == 403


def test_technician_sees_online_and_offline_only(seeded):
    tech = login("tech@demo.netpilot.co.ke")
    assert tech.get(f"{L}/online/").status_code == 200
    assert tech.get(f"{L}/offline/").status_code == 200
    for view in ("all", "expired", "never"):
        assert tech.get(f"{L}/{view}/").status_code == 403
    assert tech.post(f"{L}/disconnect/", {"id": "1"}, format="json").status_code == 403
    assert tech.post(f"{L}/sync/", {}, format="json").status_code == 403


def test_automatic_renew_links_when_a_plan_ends_and_three_days_later(seeded):
    now = timezone.now()
    s = Subscription.objects.filter(package__category="internet").exclude(pppoe=None).select_related("customer__user").first()
    Subscription.objects.filter(customer=s.customer).exclude(pk=s.pk).update(status="cancelled", created_at=now - timedelta(days=60))
    Subscription.objects.filter(pk=s.pk).update(status="expired", expires_at=now - timedelta(hours=1))
    first = watchers.auto_renew_links()
    assert first["sent"] == 1
    assert NotificationDelivery.objects.filter(user=s.customer.user, channel="whatsapp", code="renewal_expired").count() == 1
    assert watchers.auto_renew_links()["sent"] == 0  # once
    Subscription.objects.filter(pk=s.pk).update(expires_at=now - timedelta(days=3, hours=1))
    assert watchers.auto_renew_links()["sent"] == 1
    assert NotificationDelivery.objects.filter(user=s.customer.user, code="renewal_winback").count() == 1


def test_no_renew_link_once_renewed_or_switched_off(seeded):
    from apps.core.models import SystemSetting

    now = timezone.now()
    s = Subscription.objects.filter(package__category="internet").exclude(pppoe=None).first()
    Subscription.objects.filter(pk=s.pk).update(status="expired", expires_at=now - timedelta(hours=1))
    other = Subscription.objects.filter(customer=s.customer).exclude(pk=s.pk).first()
    if other:
        Subscription.objects.filter(pk=other.pk).update(status="active")
    else:
        Subscription.objects.create(customer=s.customer, package=s.package, status="active", expires_at=now + timedelta(days=30))
    assert watchers.auto_renew_links()["sent"] == 0
    SystemSetting.objects.update_or_create(key="ops.notify", defaults={"value": {"auto_renew": False}, "category": "notifications"})
    assert watchers.run()["renew_links"] == "off"


def test_activation_watch_settings_save(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    r = owner.post("/api/v1/ops/auto-notifications/", {"watch_offline": False, "offline_hours": 2, "auto_renew_channel": "fax"}, format="json").json()
    assert r["settings"]["watch_offline"] is False and r["settings"]["offline_hours"] == 6 and r["settings"]["auto_renew_channel"] == "whatsapp"


def test_no_offline_message_right_after_a_router_outage(seeded):
    now = timezone.now()
    s = _live_plan()
    Subscription.objects.filter(pk=s.pk).update(starts_at=now - timedelta(days=5))
    PPPoEAccount.objects.filter(pk=s.pppoe.pk).update(last_online_at=now - timedelta(hours=30))
    a = NetworkAlert.objects.create(kind="router_offline", router=s.pppoe.router, message="down")
    NetworkAlert.objects.filter(pk=a.pk).update(created_at=now - timedelta(hours=31), resolved_at=now - timedelta(minutes=20))
    mark_presence_checked()
    watchers.offline_too_long()
    assert not NotificationDelivery.objects.filter(user=s.customer.user, code="offline_check").exists()
    NetworkAlert.objects.filter(pk=a.pk).update(resolved_at=now - timedelta(hours=3))  # back for hours, still offline
    watchers.offline_too_long()
    assert NotificationDelivery.objects.filter(user=s.customer.user, code="offline_check").count() == 1


def test_network_staff_can_list_hotspot_locations_read_only(seeded):
    tech = login("tech@demo.netpilot.co.ke")
    assert tech.get("/api/v1/hotspot/locations/?page_size=200").status_code == 200
    from apps.hotspot.models import HotspotLocation

    assert tech.patch(f"/api/v1/hotspot/locations/{HotspotLocation.objects.first().pk}/", {"name": "x"}, format="json").status_code == 403


def test_one_outage_is_never_compensated_twice(seeded):
    now = timezone.now()
    s = _live_plan()
    owner = login("owner@demo.netpilot.co.ke")
    body = {"outage_start": (now - timedelta(hours=2)).isoformat(), "outage_end": (now - timedelta(hours=1)).isoformat(),
            "minutes": 60, "service_type": "all", "reason": "Power cut at the mast"}
    first = owner.post("/api/v1/ops/compensations/", body, format="json").json()
    assert owner.post(f"/api/v1/ops/compensations/{first['id']}/apply/").status_code == 200
    again = owner.post("/api/v1/ops/compensations/", {**body, "reason": "Power cut again"}, format="json").json()
    r = owner.post(f"/api/v1/ops/compensations/{again['id']}/apply/")
    assert r.status_code == 400 and "already compensated" in str(r.json())
    # a router outage in the same hour is not drafted again either
    a = NetworkAlert.objects.create(kind="router_offline", router=s.pppoe.router, message="down")
    NetworkAlert.objects.filter(pk=a.pk).update(created_at=now - timedelta(minutes=110), resolved_at=now - timedelta(minutes=70))
    assert watchers.draft_outage_compensations() == 0
