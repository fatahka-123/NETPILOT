"""A brand-new customer who needs installing: pay → installation request opened for the field team → technician
scheduled → job completed → internet live with the right message, and the owner hears if nobody schedules it."""
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.notifications.models import Notification
from apps.payments.models import Payment
from apps.payments.services import simulate_demo_callback
from apps.subscriptions.models import Subscription
from apps.support.models import InstallationRequest, WorkOrder

from .conftest import login, prove_job

pytestmark = pytest.mark.django_db


def _new_customer_pays():
    c = APIClient()
    r = c.post("/api/v1/accounts/register/", {"first_name": "Jane", "last_name": "Wanjiru", "email": "jane.w@example.com",
                                              "phone": "0714000111", "password": "Kitengela-Fibre-2026!", "accept_privacy": True,
                                              "customer_type": "residential"}, format="json")
    assert r.status_code == 201, r.content
    c = login("jane.w@example.com", "Kitengela-Fibre-2026!")
    from apps.catalog.models import Product
    pkg = Product.objects.filter(category="internet", is_active=True, internet__isnull=False).order_by("price").first()
    r = c.post("/api/v1/subscriptions/subscriptions/subscribe/", {"package": pkg.id, "phone": "0714000111"}, format="json")
    assert r.status_code in (200, 201), r.content
    simulate_demo_callback(Payment.objects.get(pk=r.json()["payment"]["id"]))
    return c, Subscription.objects.get(pk=r.json()["subscription"]["id"])


def test_paid_order_reaches_the_field_team_and_goes_live(seeded):
    cust, sub = _new_customer_pays()
    if sub.status != "pending_installation":
        pytest.skip("this package doesn't need installation")
    req = InstallationRequest.objects.get(customer=sub.customer)
    assert req.subscription_id == sub.id                                    # the field team can see it at once
    lead = User.objects.filter(role__in=("isp_owner", "super_admin")).first()
    assert Notification.objects.filter(title__icontains=req.number).exists()
    # support desk schedules a technician
    desk = login("support@demo.netpilot.co.ke")
    rows = desk.get("/api/v1/support/installations/").json()
    rows = rows["results"] if isinstance(rows, dict) else rows
    assert any(x["number"] == req.number for x in rows)
    tech = User.objects.filter(role="field_technician", is_active=True).first()
    owner = login("owner@demo.netpilot.co.ke")
    r = owner.post(f"/api/v1/support/installations/{req.id}/schedule/", {"technician": tech.id, "work_type": "installation",
                   "scheduled_start": (timezone.now() + timedelta(days=1)).isoformat()}, format="json")
    assert r.status_code == 201, r.content
    wo = WorkOrder.objects.get(pk=r.json()["id"])
    # the technician sees and completes the job
    t = login(tech.email)
    jobs = t.get("/api/v1/support/work-orders/").json()
    jobs = jobs["results"] if isinstance(jobs, dict) else jobs
    assert any(j["id"] == wo.id for j in jobs)
    r = t.post(f"/api/v1/support/work-orders/{wo.id}/complete/", {"report": "Dish and router installed, 180 Mbps.", "force": True,
                                                                "confirm_code": prove_job(wo.id)}, format="json")
    assert r.status_code == 200, r.content
    sub.refresh_from_db()
    sub.customer.refresh_from_db()
    assert sub.status == "active" and sub.expires_at > timezone.now() and sub.customer.status == "active"
    msg = Notification.objects.filter(user=sub.customer.user).order_by("-id").first()
    assert "live" in msg.body.lower() and "pay via m-pesa" not in msg.body.lower()   # no "please pay" to a paid customer
    assert cust.get(f"/api/v1/subscriptions/subscriptions/{sub.id}/").json()["status"] == "active"


def test_owner_is_told_when_a_paid_installation_is_not_scheduled(seeded):
    from apps.core import operations
    from apps.core.models import SecurityAlert

    _, sub = _new_customer_pays()
    if sub.status != "pending_installation":
        pytest.skip("this package doesn't need installation")
    InstallationRequest.objects.filter(subscription=sub).update(created_at=timezone.now() - timedelta(days=3))
    operations.watch()
    assert SecurityAlert.objects.filter(code="ops.installs_unscheduled", acknowledged_at__isnull=True).exists()


def test_busy_lists_stay_fast_as_customers_grow(seeded, django_assert_max_num_queries):
    """Lists use a fixed number of database lookups, not one per row."""
    from apps.catalog.models import Product
    from apps.customers.models import Customer
    from apps.subscriptions.models import ScheduledChange

    pkg = Product.objects.filter(category="internet", internet__isnull=False).first()
    for i in range(30):
        u = User.objects.create_user(email=f"bulk{i}@example.com", password="Bulk-Load-2026!", first_name="B", last_name=str(i),
                                     role="customer", phone=f"25479{i:07d}")
        c = Customer.objects.filter(user=u).first() or Customer.objects.create(user=u, account_number=f"NPB{i:06d}")
        s = Subscription.objects.create(customer=c, package=pkg, status="active", starts_at=timezone.now(),
                                        expires_at=timezone.now() + timedelta(days=5))
        ScheduledChange.objects.create(subscription=s, new_package=pkg, effective_at=s.expires_at)
        Payment.objects.create(customer=c, subscription=s, purpose="renewal", amount=pkg.price, phone=u.phone,
                               status="completed", verified_at=timezone.now(), product=pkg, reference=f"BULK{i:05d}")
    owner = login("owner@demo.netpilot.co.ke")
    for url in ("/api/v1/customers/customers/", "/api/v1/subscriptions/subscriptions/", "/api/v1/payments/payments/"):
        with django_assert_max_num_queries(15):
            assert owner.get(url).status_code == 200


def test_customer_told_technician_on_the_way_and_nothing_forgotten_if_install_is_impossible(seeded):
    from apps.core.models import SecurityAlert

    _, sub = _new_customer_pays()
    if sub.status != "pending_installation":
        pytest.skip("this package doesn't need installation")
    req = InstallationRequest.objects.get(subscription=sub)
    tech = User.objects.filter(role="field_technician", is_active=True).first()
    owner = login("owner@demo.netpilot.co.ke")
    wo = owner.post(f"/api/v1/support/installations/{req.id}/schedule/", {"technician": tech.id, "work_type": "site_survey",
                    "scheduled_start": (timezone.now() + timedelta(days=1)).isoformat()}, format="json").json()
    t = login(tech.email)
    assert t.post(f"/api/v1/support/work-orders/{wo['id']}/en_route/").status_code == 200
    assert Notification.objects.filter(user=sub.customer.user, title__icontains="on the way").exists()
    # survey finds no line of sight: request closed as not feasible
    r = owner.post(f"/api/v1/support/installations/{req.id}/reject/", {"reason": "No line of sight to the tower."}, format="json")
    assert r.status_code == 200
    assert WorkOrder.objects.get(pk=wo["id"]).status == "cancelled"                       # technician's job closed
    assert Notification.objects.filter(user=tech, title__icontains="cancelled").exists()
    assert Notification.objects.filter(user=sub.customer.user, body__icontains="line of sight").exists()
    assert SecurityAlert.objects.filter(code=f"money.install_closed_paid.{req.pk}").exists()  # paid: refund or offer
