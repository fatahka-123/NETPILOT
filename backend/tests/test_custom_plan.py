"""A plan just for one customer, made from the customer's page."""
import pytest

from apps.catalog.models import Product
from apps.customers.models import Customer
from apps.subscriptions.models import ScheduledChange
from apps.subscriptions.services import home_subscription

from .conftest import login

pytestmark = pytest.mark.django_db
BODY = {"download_mbps": 8, "upload_mbps": 4, "price": 1200, "days": 30, "name": "John special 8 Mbps"}


def _john():
    return Customer.objects.get(user__email="john@demo.netpilot.co.ke")


def test_owner_gives_a_private_plan_that_starts_at_renewal(seeded):
    c = _john()
    sub = home_subscription(c)
    running = sub.status in ("active", "grace")
    r = login("owner@demo.netpilot.co.ke").post(f"/api/v1/ops/customers/{c.pk}/custom-plan/", BODY, format="json")
    assert r.status_code == 201, r.content
    p = Product.objects.get(pk=r.json()["plan"]["id"])
    assert not p.self_purchase and not p.is_public and p.is_active and p.price == 1200 and p.service_minutes == 30 * 1440
    assert float(p.internet.download_mbps) == 8 and p.internet.service_type in ("pppoe", "static")
    sub.refresh_from_db()
    if running:
        assert ScheduledChange.objects.filter(subscription=sub, new_package=p, status="scheduled").exists()
        assert "next renewal" in r.json()["message"]
    else:
        assert sub.package_id == p.id
    # other customers can't see or buy it
    john = login("john@demo.netpilot.co.ke")
    assert p.id not in [q["new_package"]["id"] for q in john.get(f"/api/v1/subscriptions/subscriptions/{sub.pk}/change_options/").json()]


def test_switch_now_moves_the_customer_immediately(seeded):
    c = _john()
    r = login("owner@demo.netpilot.co.ke").post(f"/api/v1/ops/customers/{c.pk}/custom-plan/", {**BODY, "when": "now"}, format="json")
    assert r.status_code == 201, r.content
    assert home_subscription(c).package_id == r.json()["plan"]["id"]


def test_bad_values_and_roles_are_refused(seeded):
    c = _john()
    owner = login("owner@demo.netpilot.co.ke")
    assert owner.post(f"/api/v1/ops/customers/{c.pk}/custom-plan/", {**BODY, "price": 0}, format="json").status_code == 400
    assert owner.post(f"/api/v1/ops/customers/{c.pk}/custom-plan/", {**BODY, "download_mbps": ""}, format="json").status_code == 400
    support = login("support@demo.netpilot.co.ke")
    assert support.post(f"/api/v1/ops/customers/{c.pk}/custom-plan/", BODY, format="json").status_code == 403
