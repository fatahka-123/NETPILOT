"""Spec §26.A — complete customer lifecycle, end to end through the API."""
import pytest
from rest_framework.test import APIClient

from .conftest import login, stk_callback, prove_job


@pytest.mark.django_db
def test_customer_lifecycle(seeded, settings):
    settings.MPESA = {**settings.MPESA, "CALLBACK_TOKEN": "cb-secret-token"}
    anon = APIClient()
    # 1-2 visit site, check coverage
    r = anon.post("/api/v1/coverage/check/", {"latitude": "-1.4747", "longitude": "36.9590"}, format="json")
    assert r.status_code == 200 and r.json()["available"] is True
    # 3 register
    r = anon.post("/api/v1/accounts/register/", {"email": "new.user@example.com", "phone": "0798765432", "first_name": "New",
                                                 "last_name": "User", "password": "Str0ng!Passw0rd", "accept_privacy": True}, format="json")
    assert r.status_code == 201, r.content
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.json()['access']}")
    # 4 choose package (public catalog)
    pkgs = anon.get("/api/v1/catalog/products/?category=internet").json()["results"]
    pkg = next(p for p in pkgs if p["code"] == "home-plus-20")
    # 5 installation request
    r = c.post("/api/v1/support/installations/", {"address_line": "Plot 9, Kitengela", "latitude": "-1.4747", "longitude": "36.9590",
                                                  "gps_consent": True, "package": pkg["id"]}, format="json")
    assert r.status_code == 201, r.content
    inst_id = r.json()["id"]
    # 6 admin approves, schedules technician
    ops = login("ops@demo.netpilot.co.ke")
    assert ops.post(f"/api/v1/support/installations/{inst_id}/approve/", {}, format="json").status_code == 200
    from apps.accounts.models import User

    tech = User.objects.get(email="tech@demo.netpilot.co.ke")
    r = ops.post(f"/api/v1/support/installations/{inst_id}/schedule/", {"technician": tech.id, "scheduled_start": "2026-12-01T09:00:00Z"},
                 format="json")
    assert r.status_code == 201, r.content
    wo_id = r.json()["id"]
    # 7 technician completes installation
    t = login("tech@demo.netpilot.co.ke")
    wo = t.get(f"/api/v1/support/work-orders/{wo_id}/").json()
    t.post(f"/api/v1/support/work-orders/{wo_id}/update_checklist/", {"checklist": [dict(i, done=True) for i in wo["checklist"]]}, format="json")
    r = t.post(f"/api/v1/support/work-orders/{wo_id}/complete/", {"report": "Installed CPE, -58 dBm", "customer_signature_name": "New User",
                                                                 "confirm_code": prove_job(wo_id)},
               format="json")
    assert r.status_code == 200, r.content
    # 8-9 customer subscribes & initiates M-Pesa (demo mode)
    r = c.post("/api/v1/subscriptions/subscriptions/subscribe/", {"package": pkg["id"], "phone": "0798765432"}, format="json")
    assert r.status_code == 201, r.content
    sub_id, pay = r.json()["subscription"]["id"], r.json()["payment"]
    assert pay["status"] == "processing"
    # service must NOT be active before verification
    assert c.get(f"/api/v1/subscriptions/subscriptions/{sub_id}/").json()["status"] != "active"
    # 10 backend verifies the callback (on the secret URL)
    from apps.payments.models import Payment

    p = Payment.objects.get(pk=pay["id"])
    r = anon.post("/api/v1/payments/mpesa/callback/stk/cb-secret-token/", stk_callback(p), format="json")
    assert r.status_code == 200
    # 11-13 subscription active, provisioned, visible
    s = c.get(f"/api/v1/subscriptions/subscriptions/{sub_id}/").json()
    assert s["status"] == "active" and s["pppoe_username"]
    first_expiry = s["expires_at"]
    from apps.network.models import ProvisioningJob

    assert ProvisioningJob.objects.filter(subscription_id=sub_id, action="provision").exists()
    # 14 usage view
    assert c.get("/api/v1/customers/customers/me/").status_code == 200
    # 15 renewal reminder
    from datetime import timedelta

    from django.utils import timezone

    from apps.notifications.models import NotificationDelivery
    from apps.subscriptions.models import Subscription
    from apps.subscriptions.services import send_renewal_reminders

    Subscription.objects.filter(pk=sub_id).update(expires_at=timezone.now() + timedelta(hours=20))
    send_renewal_reminders()
    assert NotificationDelivery.objects.filter(user__email="new.user@example.com", code="renewal_reminder").exists()
    # 16-17 renew → extended
    r = c.post(f"/api/v1/subscriptions/subscriptions/{sub_id}/renew/", {"phone": "0798765432"}, format="json")
    p2 = Payment.objects.get(pk=r.json()["id"])
    anon.post("/api/v1/payments/mpesa/callback/stk/cb-secret-token/", stk_callback(p2, receipt="QZZ9Y8X7W6"), format="json")
    s2 = Subscription.objects.get(pk=sub_id)
    assert s2.expires_at > timezone.now() + timedelta(days=29)
    assert str(s2.expires_at) != first_expiry
