"""Fixes from the 6 December full-system run: technician picker, sharing by email/phone, RADIUS paid-until time."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.network.models import RadiusAccount, Router
from apps.subscriptions.models import Subscription

from .conftest import login

pytestmark = pytest.mark.django_db(transaction=True)  # renewals push to the network after commit


def test_schedulers_pick_a_technician_by_name_not_by_id(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    r = owner.get("/api/v1/support/work-orders/technicians/")
    assert r.status_code == 200 and r.json() and {"id", "name", "label", "open_jobs"} <= set(r.json()[0])
    assert login("tech@demo.netpilot.co.ke").get("/api/v1/support/work-orders/technicians/").status_code == 403
    assert login("john@demo.netpilot.co.ke").get("/api/v1/support/work-orders/technicians/").status_code == 403


def test_customer_shares_camera_access_by_email_or_phone(seeded):
    from apps.secure.models import SecuritySite

    from apps.customers.models import Customer

    site = SecuritySite.objects.create(customer=Customer.objects.get(user__email="john@demo.netpilot.co.ke"), name="Home")
    john = login("john@demo.netpilot.co.ke")
    r = john.post("/api/v1/secure/access-grants/", {"site": site.id, "user": "customer@demo.netpilot.co.ke", "level": "live"}, format="json")
    assert r.status_code == 201, r.content
    r = john.post("/api/v1/secure/access-grants/", {"site": site.id, "user": "nobody@example.com", "level": "live"}, format="json")
    assert r.status_code == 400 and "sign up" in str(r.json())


def _radius_home():
    sub = Subscription.objects.filter(status="active", pppoe__isnull=False, package__category="internet").select_related("pppoe").first()
    router = sub.pppoe.router or Router.objects.filter(is_managed=True).first()
    router.provisioning_method = "radius"
    router.save(update_fields=["provisioning_method"])
    sub.pppoe.router = router
    sub.pppoe.save(update_fields=["router"])
    return sub


def test_renewing_a_running_plan_sends_the_new_paid_until_time_to_radius(seeded):
    from apps.network import provisioning
    from apps.subscriptions.services import activate_or_extend

    sub = _radius_home()
    provisioning.provision(sub)
    acct = RadiusAccount.objects.get(username=sub.pppoe.username)
    before = acct.attributes["check:Expiration"]
    activate_or_extend(sub)
    sub.refresh_from_db()
    acct.refresh_from_db()
    assert acct.attributes["check:Expiration"] == int(provisioning.access_until(sub).timestamp()) > before


def test_network_check_repairs_a_stale_paid_until_time(seeded):
    from apps.network import provisioning
    from apps.subscriptions.services import enforce_cutoffs

    sub = _radius_home()
    provisioning.provision(sub)
    acct = RadiusAccount.objects.get(username=sub.pppoe.username)
    acct.attributes = {**acct.attributes, "check:Expiration": int((timezone.now() - timedelta(days=1)).timestamp())}
    acct.save(update_fields=["attributes"])
    assert provisioning.radius_paid_time_stale(sub)
    enforce_cutoffs()
    assert not provisioning.radius_paid_time_stale(sub)


def test_site_router_script_carries_starlink_to_customers_through_radius(seeded):
    r = Router.objects.first()
    noc = login("noc@demo.netpilot.co.ke")
    resp = noc.get(f"/api/v1/network/routers/{r.pk}/setup_script/")
    assert resp.status_code == 200
    text = resp.content.decode()
    for must in ("/ip dhcp-client add interface=ether1", "action=masquerade", "/interface wireguard add",
                 "/radius add service=ppp,hotspot address=10.88.0.1", "/ppp aaa set use-radius=yes accounting=yes",
                 "/interface pppoe-server server add", "in-interface=ether1 action=drop"):
        assert must in text, must
    assert "<RADIUS-SHARED-SECRET>" in text  # no real secret is ever written into the file
    assert login("support@demo.netpilot.co.ke").get(f"/api/v1/network/routers/{r.pk}/setup_script/").status_code == 403


def test_no_free_hours_after_a_plan_ends(seeded):
    """Owner's policy: access stops the moment paid time runs out (no grace hours)."""
    from apps.subscriptions.services import process_expirations

    sub = Subscription.objects.filter(status="active", package__category="internet").first()
    Subscription.objects.filter(pk=sub.pk).update(expires_at=timezone.now() - timedelta(minutes=1), auto_renew=False)
    process_expirations()
    sub.refresh_from_db()
    assert sub.status in ("expired", "suspended")


def test_owner_is_told_when_safaricom_confirmations_stop_arriving(seeded):
    from apps.core.models import SecurityAlert
    from apps.core.operations import watch
    from apps.customers.models import Customer
    from apps.payments.models import Payment, PaymentCallback

    cust = Customer.objects.first()
    for i in range(2):
        p = Payment.objects.create(customer=cust, amount=100, phone="254700000001", method="mpesa_stk", status="completed",
                                   environment="sandbox", checkout_request_id=f"ws_CO_chk{i}", reference=f"NPCHK{i}")
        Payment.objects.filter(pk=p.pk).update(created_at=timezone.now() - timedelta(minutes=30))
    watch()
    assert SecurityAlert.objects.filter(code="ops.mpesa_confirmations_missing", acknowledged_at__isnull=True).exists()
    PaymentCallback.objects.create(kind="stk", payload={}, token_valid=True)
    watch()
    assert not SecurityAlert.objects.filter(code="ops.mpesa_confirmations_missing", acknowledged_at__isnull=True).exists()


def test_secret_confirmation_code_never_reaches_the_log():
    import logging

    from apps.core.logfilters import RedactSecretPaths

    rec = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                            ("::1:0", "POST", "/api/v1/payments/pay/notify/stk/deadbeefcafe1234/", "1.1", 200), None)
    RedactSecretPaths().filter(rec)
    line = rec.getMessage()
    assert "deadbeefcafe1234" not in line and "/notify/stk/•••" in line
