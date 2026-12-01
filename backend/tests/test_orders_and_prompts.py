"""A chosen package is an order until it's paid; a customer can never be prompted (or charged) twice for one thing."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.payments.models import Payment
from apps.subscriptions.models import Subscription

from .conftest import login
from .test_mpesa_integration import _clean_cache, callback, daraja  # noqa: F401 - fixtures

pytestmark = pytest.mark.django_db


def new_customer_subscribes(client, package_name="Home Basic"):
    from apps.catalog.models import Product

    pkg = Product.objects.filter(name__startswith=package_name, category="internet").first()
    return client.post("/api/v1/subscriptions/subscriptions/subscribe/", {"package": pkg.id, "phone": "0733555111"},
                       format="json"), pkg


def signup():
    from django.core.cache import cache
    from rest_framework.test import APIClient

    cache.clear()
    r = APIClient().post("/api/v1/accounts/register/", {"first_name": "Neema", "last_name": "K", "email": "neema@example.com",
                                                        "phone": "0733555111", "password": "Kahawa-Sukari-2026",
                                                        "customer_type": "residential", "accept_privacy": True}, format="json")
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.json()['access']}")
    return c


def test_failed_payment_leaves_only_an_unpaid_order(daraja):
    c = signup()
    r, pkg = new_customer_subscribes(c)
    assert r.status_code == 201, r.content
    sub = Subscription.objects.get(pk=r.json()["subscription"]["id"])
    assert sub.status == "awaiting_payment"
    callback(daraja, Payment.objects.get(pk=r.json()["payment"]["id"]), code=1032)  # customer cancelled the prompt
    sub.refresh_from_db()
    assert sub.status == "awaiting_payment" and sub.starts_at is None
    from apps.subscriptions.services import home_subscription

    assert home_subscription(sub.customer) is None  # not shown as their service
    assert not sub.customer.installation_requests.exists()


def test_paid_order_becomes_installation_or_service(daraja):
    c = signup()
    r, pkg = new_customer_subscribes(c)
    pay = Payment.objects.get(pk=r.json()["payment"]["id"])
    callback(daraja, pay, phone=254733555111)
    sub = Subscription.objects.get(pk=r.json()["subscription"]["id"])
    assert sub.status == "pending_installation"  # first home internet: technician next; time starts at install


def test_choosing_again_reuses_the_order_and_never_sends_two_prompts(daraja):
    c = signup()
    a, _ = new_customer_subscribes(c)
    b, _ = new_customer_subscribes(c)  # double tap / second tab
    assert a.json()["subscription"]["id"] == b.json()["subscription"]["id"]
    assert a.json()["payment"]["id"] == b.json()["payment"]["id"] and b.json()["payment"]["reused"] is True
    assert len(daraja.stk_requests()) == 1


def test_renew_double_tap_sends_one_prompt(daraja):
    from .test_mpesa_integration import john, renew

    first = renew().json()
    second = renew().json()
    assert first["id"] == second["id"] and second["reused"] is True and len(daraja.stk_requests()) == 1
    # Once that prompt is finished (cancelled), a new attempt gets a new prompt.
    callback(daraja, Payment.objects.get(pk=first["id"]), code=1032)
    third = renew().json()
    assert third["id"] != first["id"] and len(daraja.stk_requests()) == 2


def test_customer_can_cancel_an_unpaid_order_and_old_orders_lapse(daraja):
    c = signup()
    r, _ = new_customer_subscribes(c)
    sub_id = r.json()["subscription"]["id"]
    assert c.post(f"/api/v1/subscriptions/subscriptions/{sub_id}/cancel_order/").status_code == 400  # prompt still open
    callback(daraja, Payment.objects.get(pk=r.json()["payment"]["id"]), code=1032)
    assert c.post(f"/api/v1/subscriptions/subscriptions/{sub_id}/cancel_order/").status_code == 200
    assert Subscription.objects.get(pk=sub_id).status == "cancelled"
    # another unpaid order, left for more than a day
    r2, _ = new_customer_subscribes(c, "Home Plus")
    callback(daraja, Payment.objects.get(pk=r2.json()["payment"]["id"]), code=1037)
    Subscription.objects.filter(pk=r2.json()["subscription"]["id"]).update(created_at=timezone.now() - timedelta(hours=25))
    from apps.subscriptions.services import cancel_unpaid_orders

    assert cancel_unpaid_orders() == 1
    assert Subscription.objects.get(pk=r2.json()["subscription"]["id"]).status == "cancelled"


def test_an_order_cannot_be_cancelled_once_paid(daraja):
    c = signup()
    r, _ = new_customer_subscribes(c)
    callback(daraja, Payment.objects.get(pk=r.json()["payment"]["id"]), phone=254733555111)
    assert c.post(f"/api/v1/subscriptions/subscriptions/{r.json()['subscription']['id']}/cancel_order/").status_code == 400
