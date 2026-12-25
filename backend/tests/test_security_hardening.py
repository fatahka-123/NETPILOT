"""Fraud and takeover protections, and the owner's Security & fraud alerts."""
from django.utils import timezone
import pytest
from django.test import override_settings
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.core.audit import audit
from apps.core.models import SecurityAlert
from apps.customers.models import Customer
from apps.subscriptions.models import Subscription

from .conftest import login

pytestmark = pytest.mark.django_db
A = "/api/v1"


@pytest.fixture
def manager(seeded):
    u = User.objects.filter(role="operations_manager").first() or User.objects.create_user(
        email="ops-test@demo.netpilot.co.ke", password="Ops-Manager-2026!", role="operations_manager", first_name="Opal")
    c = APIClient()
    c.force_authenticate(u)
    return u, c


def alerts(code):
    return SecurityAlert.objects.filter(code=code)


# ---------------------------------------------------------------- staff takeover / escalation
def test_manager_cannot_take_over_the_owner_account(manager):
    _, c = manager
    owner = User.objects.get(email="owner@demo.netpilot.co.ke")
    r = c.patch(f"{A}/accounts/users/{owner.pk}/", {"password": "Taken-Over-2026!x"}, format="json")
    assert r.status_code == 403
    r = c.patch(f"{A}/accounts/users/{owner.pk}/", {"email": "attacker@example.com"}, format="json")
    assert r.status_code == 403
    owner.refresh_from_db()
    assert owner.email == "owner@demo.netpilot.co.ke" and not owner.check_password("Taken-Over-2026!x")
    assert alerts("staff.blocked").filter(severity="critical").exists()


def test_nobody_raises_their_own_access(manager):
    u, c = manager
    r = c.patch(f"{A}/accounts/users/{u.pk}/", {"role": "isp_owner"}, format="json")
    assert r.status_code == 403
    finance = login("finance@demo.netpilot.co.ke")
    me = User.objects.get(email="finance@demo.netpilot.co.ke")
    assert finance.patch(f"{A}/accounts/users/{me.pk}/", {"extra_permissions": ["*"]}, format="json").status_code == 403
    u.refresh_from_db()
    assert u.role == "operations_manager"


def test_only_the_owner_hands_out_full_access(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    tech = User.objects.get(email="tech@demo.netpilot.co.ke")
    r = owner.patch(f"{A}/accounts/users/{tech.pk}/", {"extra_permissions": ["finance.adjust"]}, format="json")
    assert r.status_code == 200
    assert alerts("staff.update").exists()


def test_role_permissions_only_changed_by_owner(manager):
    from apps.accounts.models import Role

    role = Role.objects.filter(code="support_agent").first()
    if role is None:
        pytest.skip("roles not seeded")
    _, c = manager
    assert c.patch(f"{A}/accounts/roles/{role.pk}/", {"permissions": ["*"]}, format="json").status_code == 403


# ---------------------------------------------------------------- free service / money by hand
def _sub():
    return Subscription.objects.filter(status__in=["active", "expired"]).select_related("customer").first()


def test_free_activation_is_capped_for_staff_and_alerts_the_owner(manager):
    u, c = manager
    u.extra_permissions = ["finance.adjust"]
    u.save()
    sub = _sub()
    r = c.post(f"{A}/subscriptions/subscriptions/{sub.pk}/manual_activate/", {"reason": "friend", "days": 365}, format="json")
    assert r.status_code == 403
    r = c.post(f"{A}/subscriptions/subscriptions/{sub.pk}/manual_activate/", {"reason": "goodwill after outage", "days": 7}, format="json")
    assert r.status_code == 403  # internet without payment is the owner's decision only (Dec 2026 audit)
    r = login("owner@demo.netpilot.co.ke").post(f"{A}/subscriptions/subscriptions/{sub.pk}/manual_activate/",
                                                {"reason": "goodwill after outage", "days": 7}, format="json")
    assert r.status_code == 200, r.content
    a = alerts("subscription.manual_activate").get()
    assert a.severity == "critical" and "goodwill after outage" in a.detail


def test_same_cash_receipt_cannot_pay_twice(seeded):
    fin = login("finance@demo.netpilot.co.ke")
    cust = Customer.objects.first()
    body = {"customer": cust.pk, "amount": "2999", "method": "cash", "reference": "RCPT-0042"}
    assert fin.post(f"{A}/payments/payments/record_manual/", body, format="json").status_code == 201
    r = fin.post(f"{A}/payments/payments/record_manual/", body, format="json")
    assert r.status_code == 400 and "already been recorded" in r.content.decode()
    a = alerts("payment.manual_recorded").get()
    assert "KES 2,999" in a.detail and "RCPT-0042" in a.detail


@override_settings(NETPILOT_STAFF_CREDIT_LIMIT=5000)
def test_staff_credit_has_a_limit(seeded):
    fin = login("finance@demo.netpilot.co.ke")
    cust = Customer.objects.first()
    assert fin.post(f"{A}/payments/wallet/adjust/", {"customer": cust.pk, "amount": "20000", "reason": "x"}, format="json").status_code == 403
    # Adding credit is the owner's decision only (Dec 2026 audit): staff can't add any, however small.
    assert fin.post(f"{A}/payments/wallet/adjust/", {"customer": cust.pk, "amount": "500", "reason": "late install"}, format="json").status_code == 403
    owner = login("owner@demo.netpilot.co.ke")
    assert owner.post(f"{A}/payments/wallet/adjust/", {"customer": cust.pk, "amount": "500", "reason": "late install"}, format="json").status_code == 201
    assert alerts("wallet.credit").exists()
    assert owner.post(f"{A}/payments/wallet/adjust/", {"customer": cust.pk, "amount": "20000", "reason": "settlement"}, format="json").status_code == 201
    assert alerts("wallet.credit").filter(severity="critical").exists()


# ---------------------------------------------------------------- payments that weren't paid
def test_demo_payment_cannot_be_completed_after_going_live(seeded, settings):
    from apps.payments.models import Payment
    from apps.payments.services import initiate_payment

    settings.MPESA = {**settings.MPESA, "MODE": "demo"}
    sub = _sub()
    pay = initiate_payment(customer=sub.customer, purpose="renewal", subscription=sub, product=sub.package, phone="0712345678")
    assert pay.is_demo
    settings.MPESA = {**settings.MPESA, "MODE": "sandbox"}
    c = login(sub.customer.user.email) if sub.customer.user.email.endswith("demo.netpilot.co.ke") else None
    if c is None:
        c = APIClient()
        c.force_authenticate(sub.customer.user)
    r = c.post(f"{A}/payments/payments/{pay.pk}/simulate/", {"success": True}, format="json")
    assert r.status_code == 403
    pay.refresh_from_db()
    assert pay.status != "completed"
    assert alerts("payment.demo_blocked").filter(severity="critical").exists()


def test_fake_payment_confirmations_are_flagged_and_grouped(seeded):
    c = APIClient()
    for _ in range(3):
        c.post(f"{A}/payments/pay/notify/stk/not-the-real-key/", {"Body": {}}, format="json")
    a = alerts("payment.callback_rejected").get()
    assert a.kind == "attack" and a.count == 3


def test_mpesa_paybill_change_is_critical(seeded):
    audit("payments.mpesa_settings_updated", changes={"live.shortcode": "updated"})
    audit("payments.mpesa_settings_updated", changes={"mode:sandbox->demo": "updated"})
    sev = list(alerts("payments.mpesa_settings_updated").values_list("severity", flat=True))
    assert sev == ["critical", "critical"]


def test_locked_staff_account_alerts(seeded):
    c = APIClient()
    for _ in range(5):
        c.post(f"{A}/accounts/login/", {"email": "finance@demo.netpilot.co.ke", "password": "wrong-guess"}, format="json")
    a = alerts("auth.account_locked").get()
    assert a.severity == "warning" and "staff" in a.title


# ---------------------------------------------------------------- free Wi-Fi
def test_free_wifi_once_per_device_not_just_per_phone(seeded, monkeypatch):
    from apps.hotspot import services as hs
    from apps.hotspot.models import HotspotGuest

    monkeypatch.setattr(hs, "provision_voucher", lambda *a, **k: {})
    c = APIClient()
    tokens = []
    for phone in ("254711000001", "254711000002"):
        g = HotspotGuest.objects.create(phone=phone, token=f"tok-{phone}", verified_at=timezone.now(),
                                        accepted_terms_at="2026-01-01T00:00:00Z")
        tokens.append(g.token)
    body = {"location": "kitengela-mall", "mac": "AA:BB:CC:DD:EE:01"}
    assert c.post(f"{A}/hotspot/portal/free/", {**body, "guest_token": tokens[0]}, format="json").status_code == 200
    r = c.post(f"{A}/hotspot/portal/free/", {**body, "guest_token": tokens[1]}, format="json")
    assert r.status_code == 400 and "already used today" in r.content.decode()


# ---------------------------------------------------------------- the owner's view
def test_security_centre_api(seeded):
    audit("customer.export", metadata={"count": 120})
    owner = login("owner@demo.netpilot.co.ke")
    s = owner.get(f"{A}/core/security-alerts/summary/").json()
    assert s["open_warning"] >= 1
    rows = owner.get(f"{A}/core/security-alerts/?state=open").json()
    rows = rows["results"] if isinstance(rows, dict) else rows
    a = next(x for x in rows if x["code"] == "customer.export")
    assert "120 customers" in a["detail"]
    assert owner.post(f"{A}/core/security-alerts/{a['id']}/acknowledge/", {"note": "monthly report"}, format="json").status_code == 200
    assert SecurityAlert.objects.get(pk=a["id"]).acknowledged_at
    cust = login("john@demo.netpilot.co.ke")
    assert cust.get(f"{A}/core/security-alerts/").status_code == 403


def test_owner_is_notified_of_serious_alerts(seeded):
    from apps.notifications.models import Notification

    audit("subscription.manual_activate", metadata={"reason": "test", "days": 3})
    owner = User.objects.get(email="owner@demo.netpilot.co.ke")
    assert Notification.objects.filter(user=owner, title__icontains="Service given without payment").exists()
