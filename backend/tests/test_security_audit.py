"""Security audit: real visitor addresses, no free internet through a site-agent router, customers can't edit
staff-only fields, and no customer can reach another portal or another customer's records."""
import pytest
from django.test import RequestFactory

from apps.core.live import real_money_required, real_network
from apps.core.middleware import client_ip
from apps.customers.models import Customer
from apps.network.models import Router
from apps.payments.models import Payment

from .conftest import login

pytestmark = pytest.mark.django_db


def _req(xff=None, remote="10.24.67.148"):
    meta = {"REMOTE_ADDR": remote}
    if xff is not None:
        meta["HTTP_X_FORWARDED_FOR"] = xff
    return RequestFactory().get("/", **meta)


def test_client_ip_is_the_real_visitor():
    # Render adds the visitor; Caddy adds Render's balancer. Anything to the left was typed by the visitor.
    assert client_ip(_req("41.90.64.10, 10.24.67.148")) == "41.90.64.10"
    assert client_ip(_req("1.2.3.4, 41.90.64.10, 10.24.67.148")) == "41.90.64.10"  # a faked first entry is ignored
    # Through Cloudflare (onrender.com): the Cloudflare edge is skipped, the visitor before it is the answer.
    assert client_ip(_req("41.90.64.10, 172.71.147.56, 10.24.67.148")) == "41.90.64.10"
    assert client_ip(_req("1.2.3.4, 41.90.64.10, 2606:4700::1, 10.24.67.148")) == "41.90.64.10"
    assert client_ip(_req("127.0.0.1")) == "127.0.0.1"  # local development
    assert client_ip(_req(None, remote="127.0.0.1")) == "127.0.0.1"


def test_agent_router_counts_as_real_network(seeded):
    Router.objects.filter(management="agent", is_demo=False).delete()
    assert not real_network()
    Router.objects.create(name="Venue core", host="192.168.88.1", management="agent", is_demo=False)
    assert real_network() and real_money_required()


def test_no_simulated_payment_once_a_real_agent_router_exists(seeded):
    cust = login("customer@demo.netpilot.co.ke")
    Router.objects.create(name="Venue core", host="192.168.88.1", management="agent", is_demo=False)
    acct = Customer.objects.get(user__email="customer@demo.netpilot.co.ke").account_number
    before = Payment.objects.count()
    r = cust.post("/api/v1/payments/paybill/simulate/", {"account_number": acct, "amount": 5000}, format="json")
    assert r.status_code == 403 and Payment.objects.count() == before


def test_customer_cannot_edit_staff_fields(seeded):
    cust = login("customer@demo.netpilot.co.ke")
    me = Customer.objects.get(user__email="customer@demo.netpilot.co.ke")
    before_status = me.status
    r = cust.patch(f"/api/v1/customers/customers/{me.pk}/",
                   {"status": "suspended", "attributes": {"discount": "100%"}, "account_balance": "99999"}, format="json")
    assert r.status_code == 200
    me.refresh_from_db()
    assert me.status == before_status and me.attributes.get("discount") is None and me.account_balance < 99999


def test_customer_cannot_change_own_role(seeded):
    cust = login("customer@demo.netpilot.co.ke")
    cust.patch("/api/v1/accounts/me/", {"role": "super_admin", "is_staff": True, "is_superuser": True}, format="json")
    from apps.accounts.models import User

    u = User.objects.get(email="customer@demo.netpilot.co.ke")
    assert u.role == "residential_customer" and not u.is_staff and not u.is_superuser


@pytest.mark.parametrize("url", ["/api/v1/customers/customers/", "/api/v1/payments/payments/", "/api/v1/core/audit-logs/",
                                 "/api/v1/core/security-alerts/", "/api/v1/network/routers/", "/api/v1/hotspot/admin/overview/",
                                 "/api/v1/accounts/users/", "/api/v1/payments/mpesa-settings/", "/api/v1/network/radius-server/"])
def test_customers_see_only_their_own(seeded, url):
    cust = login("customer@demo.netpilot.co.ke")
    r = cust.get(url)
    if r.status_code == 200:  # their own records only
        data = r.json()
        rows = data.get("results", data) if isinstance(data, dict) else data
        mine = Customer.objects.get(user__email="customer@demo.netpilot.co.ke")
        for row in rows if isinstance(rows, list) else []:
            assert row.get("customer") in (None, mine.pk) and row.get("id") is not None
        assert url in ("/api/v1/customers/customers/", "/api/v1/payments/payments/")
    else:
        assert r.status_code in (401, 403)


def test_ongoing_operations_problem_is_one_alert(seeded):
    from datetime import timedelta

    from django.utils import timezone

    from apps.core import security_alerts
    from apps.core.models import SecurityAlert

    kw = dict(code="ops.unanswered", severity="warning", kind="operations", title="2 messages waiting", detail="x",
              actor_label="NetPilot automatic check")
    a = security_alerts.record(**kw)
    SecurityAlert.objects.filter(pk=a.pk).update(last_seen_at=timezone.now() - timedelta(hours=5))
    b = security_alerts.record(**kw)
    assert a.pk == b.pk and SecurityAlert.objects.filter(code="ops.unanswered", acknowledged_at__isnull=True).count() == 1
