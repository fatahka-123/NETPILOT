"""The network fixes itself — only for paying customers, and it never switches anyone's internet on."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.network import ap_monitor, mikrotik, self_heal
from apps.network.models import AccessPoint, CustomerRouter, SelfHealCase
from apps.notifications.models import Notification
from apps.support.models import WorkOrder

from .conftest import login
from .test_access_points import _ap
from .test_customer_routers import _checkin, _ready, _sub, _customer

pytestmark = pytest.mark.django_db


def _ago(case_or_router, field, minutes):
    type(case_or_router).objects.filter(pk=case_or_router.pk).update(**{field: timezone.now() - timedelta(minutes=minutes)})
    case_or_router.refresh_from_db()


def _no_internet(serial, token):
    assert _checkin(serial, token, wan="no").status_code == 200


def test_router_without_internet_is_reconnected_then_restarted_then_a_job_is_raised(seeded, monkeypatch):
    owner = login("owner@demo.netpilot.co.ke")
    router, token = _ready(owner)
    sub = _sub(_customer())
    assert self_heal.paid_now(sub)
    kicked = []
    real = mikrotik.call
    monkeypatch.setattr(mikrotik, "call", lambda r, m, *a, **k: kicked.append(a[0]) or {"kicked": True}
                        if m == "kick_active_session" else real(r, m, *a, **k))
    _no_internet(router.serial_number, token)
    self_heal.run()
    case = SelfHealCase.objects.get(customer_router=router)
    assert case.attempts == 0  # gives it a few minutes first
    _ago(case, "created_at", 5)
    self_heal.run()
    case.refresh_from_db()
    assert case.attempts == 1 and kicked == [sub.pppoe.username]
    _ago(case, "last_action_at", 7)
    _no_internet(router.serial_number, token)
    self_heal.run()
    case.refresh_from_db()
    router.refresh_from_db()
    assert case.attempts == 2 and router.pending_restart
    assert "/system reboot" in _checkin(router.serial_number, token, wan="no").content.decode()
    _ago(case, "last_action_at", 7)
    self_heal.run()
    case.refresh_from_db()
    assert case.state == "escalated" and case.work_order and case.work_order.customer == sub.customer
    assert "Raised automatically" in case.work_order.description
    assert Notification.objects.filter(user=sub.customer.user, title="We're fixing your internet").exists()
    # Internet comes back: case closes, customer told, nothing switched on by NetPilot
    _checkin(router.serial_number, token, wan="yes")
    self_heal.run()
    case.refresh_from_db()
    assert case.state == "resolved" and case.ended_at
    assert Notification.objects.filter(user=sub.customer.user, title="Internet is back").exists()


def test_unpaid_or_switched_off_customers_get_nothing(seeded, monkeypatch):
    owner = login("owner@demo.netpilot.co.ke")
    router, token = _ready(owner)
    sub = _sub(_customer())
    _no_internet(router.serial_number, token)
    calls = []
    monkeypatch.setattr(mikrotik, "call", lambda *a, **k: calls.append(a[1]) or {})
    # Plan expired (status not yet updated by the cut-off job): no restarts, no messages
    type(sub).objects.filter(pk=sub.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
    self_heal.run()
    assert not SelfHealCase.objects.filter(customer_router=router).exists()
    # Paid again but switched off by an admin
    type(sub).objects.filter(pk=sub.pk).update(expires_at=timezone.now() + timedelta(days=10))
    CustomerRouter.objects.filter(pk=router.pk).update(admin_enabled=False)
    self_heal.run()
    assert not SelfHealCase.objects.filter(customer_router=router).exists() and calls == []
    # A case already running stops (and stays silent) once the plan stops being paid
    CustomerRouter.objects.filter(pk=router.pk).update(admin_enabled=True)
    self_heal.run()
    case = SelfHealCase.objects.get(customer_router=router)
    _ago(case, "created_at", 5)
    self_heal.run()
    type(sub).objects.filter(pk=sub.pk).update(status="suspended")
    self_heal.run()
    case.refresh_from_db()
    assert case.state == "stopped"
    assert not Notification.objects.filter(user=sub.customer.user, title__in=("We're fixing your internet",
                                                                               "Internet is back")).exists()


def test_self_heal_never_switches_internet_on(seeded, monkeypatch):
    from apps.network import provisioning

    called = []
    for name in ("provision", "restore", "set_access"):
        monkeypatch.setattr(provisioning, name, lambda *a, _n=name, **k: called.append(_n))
    owner = login("owner@demo.netpilot.co.ke")
    router, token = _ready(owner)
    _no_internet(router.serial_number, token)
    for _ in range(4):
        SelfHealCase.objects.filter(customer_router=router).update(created_at=timezone.now() - timedelta(hours=1),
                                                                   last_action_at=timezone.now() - timedelta(hours=1))
        self_heal.run()
    assert called == []


def test_site_wide_outage_does_not_restart_everyones_router(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    router, token = _ready(owner)
    site = _sub(_customer()).pppoe.router
    assert site is not None
    site.status = "offline"
    site.save(update_fields=["status"])
    _no_internet(router.serial_number, token)
    self_heal.run()
    assert not SelfHealCase.objects.filter(customer_router=router).exists()


def test_silent_router_customer_gets_simple_steps_then_a_job(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    router, token = _ready(owner)
    _checkin(router.serial_number, token)
    _ago(router, "last_seen_at", 12)
    self_heal.run()
    case = SelfHealCase.objects.get(customer_router=router, kind="router_offline")
    assert case.attempts == 1
    _ago(router, "last_seen_at", 25)
    self_heal.run()
    case.refresh_from_db()
    assert case.attempts == 2
    assert Notification.objects.filter(user=router.customer.user, title="Your NetPilot router is offline").exists()
    _ago(router, "last_seen_at", 61)
    self_heal.run()
    case.refresh_from_db()
    assert case.state == "escalated" and WorkOrder.objects.filter(pk=case.work_order_id, work_type="repair").exists()
    _checkin(router.serial_number, token)
    self_heal.run()
    case.refresh_from_db()
    assert case.state == "resolved"


def test_access_point_is_restarted_twice_then_a_job_and_paying_customers_are_told(seeded, monkeypatch):
    ap = _ap(router_port="ether5", status="offline", offline_since=timezone.now() - timedelta(minutes=6))
    restarts = []
    monkeypatch.setattr(ap_monitor, "restart", lambda a, by: restarts.append(a.pk) or {"how": "poe"})
    sub = _sub(_customer())
    loc = sub.location
    if loc is not None:
        loc.access_point = ap
        loc.save(update_fields=["access_point"])
    self_heal.run()
    case = SelfHealCase.objects.get(access_point=ap)
    assert restarts == [ap.pk] and case.attempts == 1
    self_heal.run()
    assert restarts == [ap.pk]  # waits 10 minutes between restarts
    _ago(case, "last_action_at", 11)
    self_heal.run()
    _ago(case, "last_action_at", 11)
    self_heal.run()
    case.refresh_from_db()
    assert len(restarts) == 2 and case.state == "escalated" and case.work_order.priority in ("urgent", "high")
    if loc is not None:
        assert Notification.objects.filter(user=sub.customer.user, title="Internet outage in your area").exists()
    AccessPoint.objects.filter(pk=ap.pk).update(status="online", offline_since=None)
    self_heal.run()
    case.refresh_from_db()
    assert case.state == "resolved"


def test_switch_and_page(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    r = owner.get("/api/v1/network/self-heal/")
    assert r.status_code == 200 and r.json()["enabled"] is True
    assert owner.post("/api/v1/network/self-heal/", {"enabled": False}, format="json").json()["enabled"] is False
    assert self_heal.run() == {"enabled": False}
    support = login("support@demo.netpilot.co.ke")
    assert support.post("/api/v1/network/self-heal/", {"enabled": True}, format="json").status_code == 403
