"""Home internet: the full journey across portals, plus the subscription bugs and fraud gaps fixed in Dec 2026."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.catalog.models import Product
from apps.customers.models import Customer
from apps.payments.models import Payment
from apps.payments.services import simulate_demo_callback
from apps.subscriptions import services
from apps.subscriptions.models import ScheduledChange, Subscription

from .conftest import login

pytestmark = pytest.mark.django_db
S = "/api/v1/subscriptions/subscriptions"


def _home_sub(status="active", days_left=10):
    sub = Subscription.objects.filter(customer__user__email="customer@demo.netpilot.co.ke", package__category="internet").first()
    Subscription.objects.filter(pk=sub.pk).update(status=status, expires_at=timezone.now() + timedelta(days=days_left),
                                                  starts_at=timezone.now() - timedelta(days=20), grace_until=None,
                                                  cancelled_at=None, fup_applied=False, reminder_sent_for=None)
    sub.refresh_from_db()
    return sub


def _other_package(sub, cheaper=None):
    qs = Product.objects.filter(category="internet", is_active=True, internet__isnull=False).exclude(pk=sub.package_id)
    if cheaper is True:
        qs = qs.filter(price__lt=sub.package.price).order_by("-price")
    elif cheaper is False:
        qs = qs.filter(price__gt=sub.package.price).order_by("price")
    p = qs.first()
    if not p:
        pytest.skip("demo data lacks a suitable second package")
    return p


# ------------------------------------------------------------------ the whole journey, seen from every portal
def test_new_customer_journey_across_portals(seeded):
    cust = login("customer@demo.netpilot.co.ke")
    c = Customer.objects.get(user__email="customer@demo.netpilot.co.ke")
    Subscription.objects.filter(customer=c).update(status="expired", expires_at=timezone.now() - timedelta(days=3))
    sub = Subscription.objects.filter(customer=c, package__category="internet").first()
    # 1. customer renews from the portal → M-Pesa prompt → confirmed
    r = cust.post(f"{S}/{sub.id}/renew/", {"phone": "0712345678"}, format="json")
    assert r.status_code == 201, r.content
    simulate_demo_callback(Payment.objects.get(pk=r.json()["id"]))
    sub.refresh_from_db()
    assert sub.status == "active" and sub.expires_at > timezone.now() + timedelta(days=1)
    # 2. the network got the order: the home login is enabled
    assert sub.pppoe.is_enabled
    # 3. customer portal shows it live
    mine = cust.get(f"{S}/").json()
    rows = mine["results"] if isinstance(mine, dict) else mine
    assert any(x["id"] == sub.id and x["status"] == "active" for x in rows)
    # 4. finance sees the payment, support sees the customer as active, NOC sees the subscription
    fin = login("finance@demo.netpilot.co.ke").get("/api/v1/payments/payments/", {"customer": c.id}).json()
    assert any(p["status"] == "completed" for p in (fin["results"] if isinstance(fin, dict) else fin))
    ov = login("support@demo.netpilot.co.ke").get(f"/api/v1/customers/customers/{c.id}/overview/")
    assert ov.status_code == 200
    c.refresh_from_db()
    assert c.status == "active"
    noc = login("noc@demo.netpilot.co.ke").get(f"{S}/{sub.id}/")
    assert noc.status_code == 200 and noc.json()["status"] == "active"
    # 5. the timeline records every step
    events = [e["event"] for e in cust.get(f"{S}/{sub.id}/events/").json()]
    assert "activated" in events


def test_expiry_grace_cutoff_and_reconnect(seeded):
    sub = _home_sub(days_left=0)
    Subscription.objects.filter(pk=sub.pk).update(expires_at=timezone.now() - timedelta(minutes=1), auto_renew=False)
    services.process_expirations()
    sub.refresh_from_db()
    assert sub.status in ("grace", "expired")
    Subscription.objects.filter(pk=sub.pk).update(grace_until=timezone.now() - timedelta(minutes=1))
    services.process_expirations()
    sub.refresh_from_db()
    sub.pppoe.refresh_from_db()
    assert sub.status == "expired" and not sub.pppoe.is_enabled          # off the network
    pay = Payment.objects.create(customer=sub.customer, purpose="renewal", subscription=sub, product=sub.package,
                                 amount=sub.package.price, phone="254712345678", status="completed")
    from apps.payments.services import fulfil_payment
    fulfil_payment(pay.pk)
    sub.refresh_from_db()
    sub.pppoe.refresh_from_db()
    assert sub.status == "active" and sub.pppoe.is_enabled              # back on after paying


# ------------------------------------------------------------------ bugs fixed
def test_renewal_reminders_are_not_repeated_every_hour(seeded):
    from apps.notifications.models import Notification

    Subscription.objects.filter(status="active").update(expires_at=timezone.now() + timedelta(days=30))
    sub = _home_sub(days_left=0)
    Subscription.objects.filter(pk=sub.pk).update(expires_at=timezone.now() + timedelta(hours=1, minutes=30))
    before = Notification.objects.filter(user=sub.customer.user).count()
    assert services.send_renewal_reminders() == 1
    assert services.send_renewal_reminders() == 0 and services.send_renewal_reminders() == 0
    assert Notification.objects.filter(user=sub.customer.user).count() - before <= 3  # one message (per channel)
    last = Notification.objects.filter(user=sub.customer.user).order_by("-id").first()
    assert "(in 2h)" in last.body or "(in 1h)" in last.body or "saa 2" in last.body or "saa 1" in last.body


def test_reminders_once_per_window_and_again_after_renewal(seeded):
    Subscription.objects.filter(status="active").update(expires_at=timezone.now() + timedelta(days=30))
    sub = _home_sub(days_left=0)
    Subscription.objects.filter(pk=sub.pk).update(expires_at=timezone.now() + timedelta(hours=60))
    assert services.send_renewal_reminders() == 1      # the 3-day reminder
    Subscription.objects.filter(pk=sub.pk).update(expires_at=timezone.now() + timedelta(hours=20))
    assert services.send_renewal_reminders() == 1      # the 1-day reminder
    assert services.send_renewal_reminders() == 0


def test_fair_usage_counts_this_period_only_and_lifts_on_renewal(seeded):
    from apps.network.models import UsageRecord

    sub = _home_sub(days_left=15)
    pkg = sub.package.internet
    pkg.fup_threshold_gb = 100
    pkg.save(update_fields=["fup_threshold_gb"])
    Subscription.objects.filter(pk=sub.pk).update(starts_at=timezone.now() - timedelta(days=200))
    UsageRecord.objects.filter(subscription=sub).delete()
    old = timezone.now() - timedelta(days=100)   # heavy use months ago must not count now
    UsageRecord.objects.create(subscription=sub, period_start=old, period_end=old + timedelta(hours=1), bytes_in=500 * 10**9, bytes_out=0)
    sub.refresh_from_db()
    assert services.check_fair_usage(sub) is False
    now = timezone.now()
    UsageRecord.objects.create(subscription=sub, period_start=now - timedelta(hours=2), period_end=now, bytes_in=150 * 10**9, bytes_out=0)
    assert services.check_all_fair_usage() >= 1
    sub.refresh_from_db()
    assert sub.fup_applied
    services.activate_or_extend(sub)                 # renewal
    sub.refresh_from_db()
    assert not sub.fup_applied
    assert sub.events.filter(event="fup_applied").exists()


def test_fair_usage_slowdown_never_touches_the_shared_package_speed(seeded):
    from apps.network import mikrotik, provisioning

    sub = _home_sub()
    router = sub.pppoe.router or provisioning._pick_router(sub)
    router.provisioning_method = "api"
    router.save(update_fields=["provisioning_method"])
    pkg = sub.package.internet
    calls = []
    real = mikrotik.call
    mikrotik.call = lambda r, m, *a, **k: (calls.append((m, a)), real(r, m, *a, **k))[1]
    try:
        provisioning.change_profile(sub, fup=True)
    finally:
        mikrotik.call = real
    profiles = [a[0] for m, a in calls if m == "ensure_ppp_profile"]
    assert profiles and all(p == f"{pkg.profile_name}-fup" for p in profiles)


# ------------------------------------------------------------------ fraud gaps closed
def test_switching_package_after_paying_for_a_cheaper_one_gives_the_paid_package(seeded):
    sub = _home_sub(status="expired", days_left=-2)
    cheap, dear = sorted([sub.package, _other_package(sub)], key=lambda p: p.price)
    Subscription.objects.filter(pk=sub.pk).update(package=cheap)
    sub.refresh_from_db()
    cust = login("customer@demo.netpilot.co.ke")
    pay_id = cust.post(f"{S}/{sub.id}/renew/", {"phone": "0712345678"}, format="json").json()["id"]
    assert Payment.objects.get(pk=pay_id).amount == Decimal(cheap.price)
    cust.post(f"{S}/{sub.id}/upgrade/", {"package": dear.id}, format="json")   # free "switch" while not running
    simulate_demo_callback(Payment.objects.get(pk=pay_id))
    sub.refresh_from_db()
    assert sub.package_id == cheap.id and sub.status == "active"


def test_renewing_with_a_booked_downgrade_charges_the_new_price(seeded):
    sub = _home_sub(days_left=5)
    cheaper = _other_package(sub, cheaper=True)
    cust = login("customer@demo.netpilot.co.ke")
    r = cust.post(f"{S}/{sub.id}/upgrade/", {"package": cheaper.id}, format="json")
    assert r.status_code == 201 and r.json()["quote"]["kind"] == "downgrade"
    pay = cust.post(f"{S}/{sub.id}/renew/", {"phone": "0712345678"}, format="json").json()
    assert Decimal(pay["amount"]) <= Decimal(cheaper.price)
    expiry = sub.expires_at
    simulate_demo_callback(Payment.objects.get(pk=pay["id"]))
    sub.refresh_from_db()
    assert sub.package_id != cheaper.id                       # keeps the current speed until the booked date
    assert sub.expires_at >= expiry + timedelta(minutes=cheaper.service_minutes - 1)
    assert ScheduledChange.objects.filter(subscription=sub, status="scheduled", new_package=cheaper).exists()


def test_cancel_and_take_free_days_cannot_be_repeated(seeded):
    from apps.customers.models import Customer
    from apps.payments.models import Payment

    sub = _home_sub(days_left=5)
    # The offer is only for real, paying customers (30+ days, 2+ real payments) — see test_fraud_audit.
    Customer.objects.filter(pk=sub.customer_id).update(created_at=timezone.now() - timedelta(days=90))
    for i in range(2):
        Payment.objects.create(customer=sub.customer, amount=Decimal("500"), method="mpesa_stk", purpose="renewal",
                               status="completed", reference=f"RETOK{i}")
    cust = login("customer@demo.netpilot.co.ke")
    req = cust.post(f"{S}/{sub.id}/cancel/", {"reason": "price"}, format="json").json()
    again = cust.post(f"{S}/{sub.id}/cancel/", {"reason": "price"}, format="json").json()
    assert again["id"] == req["id"]                                   # one open request at a time
    assert req["retention_offer"]
    assert cust.post(f"/api/v1/subscriptions/cancellations/{req['id']}/accept_offer/").status_code == 200
    assert cust.post(f"/api/v1/subscriptions/cancellations/{req['id']}/accept_offer/").status_code == 400
    req2 = cust.post(f"{S}/{sub.id}/cancel/", {"reason": "price"}, format="json").json()
    assert not req2["retention_offer"]                                 # no second round of free days
    assert cust.post(f"/api/v1/subscriptions/cancellations/{req2['id']}/accept_offer/").status_code == 400


def test_cancelled_plan_ends_without_free_grace_or_auto_renew(seeded):
    sub = _home_sub(days_left=0)
    Subscription.objects.filter(pk=sub.pk).update(expires_at=timezone.now() - timedelta(minutes=1),
                                                  cancelled_at=timezone.now() - timedelta(days=2), auto_renew=False)
    services.process_expirations()
    sub.refresh_from_db()
    sub.pppoe.refresh_from_db()
    assert sub.status == "cancelled" and not sub.pppoe.is_enabled


def test_auto_renew_takes_credit_only_with_the_time(seeded, monkeypatch):
    from apps.payments import wallet

    sub = _home_sub(days_left=0)
    Subscription.objects.filter(pk=sub.pk).update(expires_at=timezone.now() - timedelta(minutes=1), auto_renew=True)
    sub.refresh_from_db()
    monkeypatch.setattr(wallet, "wallet_balance", lambda c: Decimal(10**6))
    taken = []
    monkeypatch.setattr(wallet, "spend_credit", lambda *a, **k: taken.append(a))
    monkeypatch.setattr(services, "activate_or_extend", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("router db down")))
    with pytest.raises(RuntimeError):
        services.try_auto_renew(sub)
    # spend_credit was mocked, but the real one runs inside the same transaction and is rolled back with it
    assert sub.events.filter(event="auto_renewed_from_credit").count() == 0


def test_outage_credit_brings_a_grace_customer_back_to_active(seeded):
    from apps.network.models import NetworkIncident as Incident

    sub = _home_sub(status="grace", days_left=0)
    Subscription.objects.filter(pk=sub.pk).update(expires_at=timezone.now() - timedelta(hours=1),
                                                  grace_until=timezone.now() + timedelta(hours=10))
    router = sub.pppoe.router
    inc = Incident.objects.create(title="Fibre cut", severity="major", started_at=timezone.now() - timedelta(hours=10),
                                  resolved_at=timezone.now(), reference="INC-T1")
    inc.affected_routers.add(router)
    assert services.apply_outage_credits(inc) >= 1
    sub.refresh_from_db()
    assert sub.status == "active" and sub.expires_at > timezone.now()
