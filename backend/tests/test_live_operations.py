"""Live-readiness: no free internet from simulated payments, router-side logins or grace periods; automatic watch,
alerts and daily report."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core import operations
from apps.core.models import SecurityAlert, SystemSetting
from apps.network import mikrotik
from apps.network.models import Router
from apps.payments.models import Payment
from apps.subscriptions import services as subs
from apps.subscriptions.models import Subscription

from .conftest import login

pytestmark = pytest.mark.django_db
OWNER = "owner@demo.netpilot.co.ke"


# ------------------------------------------------------------------ live mode
def test_live_system_refuses_simulated_payments(seeded, settings):
    cust = login("customer@demo.netpilot.co.ke")   # signed in before going live
    sub = Subscription.objects.filter(customer__user__email="customer@demo.netpilot.co.ke").first()
    pay = Payment.objects.create(customer=sub.customer, purpose="renewal", subscription=sub, product=sub.package,
                                 amount=sub.package.price, phone="254712345678", status="processing", is_demo=True,
                                 environment="demo")
    settings.NETPILOT_LIVE = True
    r = cust.post(f"/api/v1/subscriptions/subscriptions/{sub.id}/renew/", {"phone": "0712345678"}, format="json")
    assert r.status_code == 400                                   # M-Pesa isn't live: no prompt is sent at all
    from apps.payments.services import simulate_demo_callback
    with pytest.raises(Exception):
        simulate_demo_callback(pay)                               # can't "pay" for free
    expiry = Subscription.objects.get(pk=sub.pk).expires_at
    Payment.objects.filter(pk=pay.pk).update(status="completed")
    from apps.payments.services import fulfil_payment
    fulfil_payment(pay.pk)
    pay.refresh_from_db()
    assert pay.status == "review" and Subscription.objects.get(pk=sub.pk).expires_at == expiry
    assert SecurityAlert.objects.filter(code="payment.demo_blocked").exists()


def test_live_system_refuses_demo_sign_ins(seeded, settings):
    settings.NETPILOT_LIVE = True
    r = APIClient().post("/api/v1/accounts/login/", {"email": OWNER, "password": "Verify-Themes-2026!"}, format="json")
    assert r.status_code in (400, 401)


def test_go_live_checklist_and_switch(seeded):
    owner = login(OWNER)
    d = owner.get("/api/v1/core/go-live/").json()
    keys = {i["key"]: i for i in d["items"]}
    assert not d["live"] and keys["mpesa"]["blocking"] and not d["can_go_live"]
    assert owner.post("/api/v1/core/go-live/", {"confirm": "GO LIVE"}, format="json").status_code == 400  # not ready
    assert login("noc@demo.netpilot.co.ke").get("/api/v1/core/go-live/").status_code == 403


def test_going_live_locks_demo_accounts(seeded, monkeypatch):
    from apps.core import live

    monkeypatch.setattr(live, "readiness", lambda: {"live": False, "items": [], "can_go_live": True})
    owner = login(OWNER)
    from apps.core import views
    monkeypatch.setattr("apps.core.live.readiness", lambda: {"live": True, "items": [], "can_go_live": True})
    r = owner.post("/api/v1/core/go-live/", {"confirm": "GO LIVE"}, format="json")
    assert r.status_code == 200
    from apps.accounts.models import User
    assert not User.objects.filter(email__iendswith="@demo.netpilot.co.ke", is_active=True).exists()
    assert SystemSetting.get("system.live_mode") is True


# ------------------------------------------------------------------ no free grace
def test_renewing_during_grace_pays_for_the_grace_hours(seeded):
    sub = Subscription.objects.filter(customer__user__email="customer@demo.netpilot.co.ke", package__category="internet").first()
    ended = timezone.now() - timedelta(hours=20)
    Subscription.objects.filter(pk=sub.pk).update(status="grace", expires_at=ended, grace_until=timezone.now() + timedelta(hours=4))
    sub.refresh_from_db()
    subs.activate_or_extend(sub)
    sub.refresh_from_db()
    assert abs((sub.expires_at - (ended + timedelta(minutes=sub.package.service_minutes))).total_seconds()) < 5


# ------------------------------------------------------------------ router audit
def _api_router():
    r = Router.objects.filter(is_managed=True).first()
    Router.objects.filter(pk=r.pk).update(provisioning_method="api")
    r.refresh_from_db()
    return r


def test_unknown_router_login_is_signed_out_and_switched_off(seeded):
    router = _api_router()
    mikrotik.call(router, "upsert_ppp_secret", "neighbour-free", "pw", "default")
    assert "neighbour-free" in [a["name"] for a in mikrotik.call(router, "active_ppp")]
    res = operations.audit_router_sessions()
    assert res["unknown"] >= 1
    assert "neighbour-free" not in [a["name"] for a in mikrotik.call(router, "active_ppp")]
    assert SecurityAlert.objects.filter(code="ops.unknown_router_login", severity="critical").exists()


def test_unpaid_customer_still_online_is_signed_out(seeded):
    router = _api_router()
    sub = Subscription.objects.filter(pppoe__isnull=False, status="active").select_related("pppoe").first()
    type(sub.pppoe).objects.filter(pk=sub.pppoe.pk).update(router=router)
    sub.pppoe.refresh_from_db()
    mikrotik.call(router, "upsert_ppp_secret", sub.pppoe.username, "pw", "default")   # still enabled on the router
    Subscription.objects.filter(pk=sub.pk).update(status="expired")
    operations.audit_router_sessions()
    assert SecurityAlert.objects.filter(code="ops.unpaid_session").exists()
    subs.enforce_cutoffs()
    assert sub.pppoe.username not in [a["name"] for a in mikrotik.call(router, "active_ppp")]


def test_unknown_wifi_login_is_removed(seeded):
    router = _api_router()
    mikrotik.call(router, "upsert_hotspot_user", "freeloader", "x", "default")
    mikrotik.call(router, "simulate_hotspot_login", "freeloader", "AA:BB:00:00:00:99")
    operations.audit_router_sessions()
    assert not [a for a in mikrotik.call(router, "active_hotspot") if a["user"] == "freeloader"]
    assert SecurityAlert.objects.filter(code="ops.unknown_wifi_login").exists()


# ------------------------------------------------------------------ watch, heartbeat, daily report
def test_watch_raises_and_then_resolves_alerts(seeded):
    sub = Subscription.objects.filter(customer__user__email="customer@demo.netpilot.co.ke").first()
    p = Payment.objects.create(customer=sub.customer, purpose="renewal", subscription=sub, amount=Decimal(100),
                               phone="254712345678", status="processing")
    Payment.objects.filter(pk=p.pk).update(created_at=timezone.now() - timedelta(minutes=30))
    operations.watch()
    operations.watch()   # repeats are grouped, not duplicated
    open_ = SecurityAlert.objects.filter(code="ops.payments_unconfirmed", acknowledged_at__isnull=True)
    assert open_.count() == 1 and open_.first().count >= 2
    Payment.objects.filter(pk=p.pk).update(status="completed")
    operations.watch()
    assert not SecurityAlert.objects.filter(code="ops.payments_unconfirmed", acknowledged_at__isnull=True).exists()


def test_offline_router_raises_an_alert(seeded):
    r = Router.objects.filter(is_managed=True).first()
    Router.objects.filter(pk=r.pk).update(status="offline", last_seen_at=timezone.now() - timedelta(hours=1))
    operations.watch()
    assert SecurityAlert.objects.filter(code=f"ops.router_offline.{r.pk}", severity="critical").exists()


def test_stopped_automation_is_reported(seeded):
    owner = login(OWNER)
    operations.heartbeat()
    assert owner.get("/api/v1/core/security-alerts/summary/").json()["automation_ok"] is True
    SystemSetting.objects.filter(key="scheduler.heartbeat").update(value=(timezone.now() - timedelta(minutes=30)).isoformat())
    assert owner.get("/api/v1/core/security-alerts/summary/").json()["automation_ok"] is False
    assert SecurityAlert.objects.filter(code="ops.scheduler_stopped").exists()


def test_daily_report_goes_to_the_owner_once(seeded):
    from apps.notifications.models import Notification

    lines = operations.daily_report(force=True)
    assert any("Money in" in l for l in lines) and any("Accountability" in l for l in lines)
    owner_user = __import__("apps.accounts.models", fromlist=["User"]).User.objects.get(email=OWNER)
    assert Notification.objects.filter(user=owner_user, title__icontains="daily report").exists()
    SystemSetting.objects.update_or_create(key="operations.daily_report_for",
                                           defaults={"value": (timezone.localtime() - timedelta(days=1)).date().isoformat()})
    assert operations.daily_report() is None   # already sent for yesterday


def test_refund_takes_back_loyalty_rewards(seeded):
    from apps.payments.models import Refund
    from apps.payments.services import process_refund
    from apps.rewards.models import PointsTransaction

    sub = Subscription.objects.filter(customer__user__email="customer@demo.netpilot.co.ke", package__category="internet").first()
    pay = Payment.objects.create(customer=sub.customer, purpose="renewal", subscription=sub, product=sub.package,
                                 amount=sub.package.price, phone="254712345678", status="completed", verified_at=timezone.now())
    PointsTransaction.objects.create(customer=sub.customer, points=50, reason="Renewal", status="posted",
                                     idempotency_key=f"renewal:{pay.pk}:1")
    before = sum(PointsTransaction.objects.filter(customer=sub.customer).values_list("points", flat=True))
    process_refund(Refund.objects.create(payment=pay, amount=pay.amount, reason="t", method="manual"))
    after = sum(PointsTransaction.objects.filter(customer=sub.customer).values_list("points", flat=True))
    assert after == before - 50
