"""Customer routers: zero-touch setup with fraud checks, check-ins, the admin on/off switch, restart and monitoring."""
import re
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import SecurityAlert
from apps.customers.models import Customer
from apps.network import cpe, provisioning
from apps.network.models import CustomerRouter, PPPoEAccount
from apps.subscriptions.models import Subscription

from .conftest import login

pytestmark = pytest.mark.django_db
MAC = "48:8F:5A:12:34:56"


def _customer():
    return Customer.objects.get(user__email="customer@demo.netpilot.co.ke")


def _sub(cust):
    return cust.subscriptions.filter(package__category="internet").exclude(status__in=("cancelled", "expired")).order_by("-created_at").first()


def _register(owner, serial="HEX7A1B2C3", mac=MAC):
    r = owner.post("/api/v1/network/customer-routers/register/", {"serial_number": serial, "mac_address": mac,
                                                                  "model": "hAP ax2"}, format="json")
    assert r.status_code == 201, r.content
    return r.json()


def _setup(serial, key, mac=MAC):
    return APIClient().post("/api/v1/network/cpe/setup/", {"serial": serial, "key": key, "mac": mac})


def _token(script):
    return re.search(r"X-NetPilot-Device: ([A-Za-z0-9]+)", script).group(1)


def _checkin(serial, token, **extra):
    data = {"serial": serial, "uptime": "1d02:03:04", "cpu": "7", "mem": "104857600", "ver": "7.16", "board": "hAP ax2",
            "wan": "yes", "clients": "4", **extra}
    return APIClient().post("/api/v1/network/cpe/checkin/", data, HTTP_X_NETPILOT_DEVICE=token)


def _ready(owner, serial="HEX7A1B2C3"):
    """Registered, assigned to the paying demo customer, set up. Returns (router, device token)."""
    reg = _register(owner, serial)
    cust = _customer()
    assert owner.post(f"/api/v1/network/customer-routers/{reg['router']['id']}/assign/",
                      {"account_number": cust.account_number}, format="json").status_code == 200
    r = _setup(serial, reg["setup_key"])
    assert r.status_code == 200, r.content
    return CustomerRouter.objects.get(serial_number=serial), _token(r.content.decode())


def test_router_sets_itself_up_once_with_the_customers_own_login_and_reports_in(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    reg = _register(owner)
    assert "np-setup" in reg["bootstrap"] and reg["setup_key"] in reg["bootstrap"]
    assert reg["router"]["state"] == "in_stock"
    # Not assigned yet: nothing handed out
    assert _setup("HEX7A1B2C3", reg["setup_key"]).status_code == 409
    cust = _customer()
    a = owner.post(f"/api/v1/network/customer-routers/{reg['router']['id']}/assign/", {"account_number": cust.account_number},
                   format="json")
    assert a.status_code == 200 and a.json()["state"] == "assigned"
    router = CustomerRouter.objects.get(serial_number="HEX7A1B2C3")
    assert router.setup_login.startswith("np-setup-")  # paid plan: temporary walled-garden login created
    r = _setup("HEX7A1B2C3", reg["setup_key"])
    assert r.status_code == 200
    script = r.content.decode()
    acct = PPPoEAccount.objects.get(subscription=_sub(cust))
    assert acct.username in script and "np-checkin" in script
    router.refresh_from_db()
    assert router.state == "active" and router.setup_login == "" and router.setup_completed_at
    # The setup key works once only — a copy is refused and flagged
    assert _setup("HEX7A1B2C3", reg["setup_key"]).status_code == 403
    assert SecurityAlert.objects.filter(code="cpe.bad_setup_key").exists()
    # Check-in: online, numbers stored
    c = _checkin("HEX7A1B2C3", _token(script), login=acct.username)
    assert c.status_code == 200 and "disabled=no" in c.content.decode()
    router.refresh_from_db()
    assert router.online and router.uptime_seconds == 93784 and router.wifi_clients == 4 and router.internet_up
    s = owner.get("/api/v1/network/customer-routers/summary/").json()
    assert s["online"] == 1 and s["total"] == 1
    listed = owner.get("/api/v1/network/customer-routers/?status=online").json()
    assert listed["results"][0]["account_number"] == cust.account_number
    assert "setup_key_hash" not in listed["results"][0] and "device_token_hash" not in listed["results"][0]


def test_unknown_router_or_wrong_mac_gets_nothing_and_is_flagged(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    assert _setup("FAKE12345", "whatever").status_code == 403
    assert SecurityAlert.objects.filter(code="cpe.unknown_router").exists()
    reg = _register(owner)
    owner.post(f"/api/v1/network/customer-routers/{reg['router']['id']}/assign/",
               {"account_number": _customer().account_number}, format="json")
    r = _setup("HEX7A1B2C3", reg["setup_key"], mac="AA:BB:CC:DD:EE:FF")
    assert r.status_code == 403 and b"PPPoE" not in r.content
    assert SecurityAlert.objects.filter(code="cpe.mac_mismatch").exists()
    assert CustomerRouter.objects.get(serial_number="HEX7A1B2C3").state == "assigned"


def test_no_settings_until_the_customer_has_paid(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    reg = _register(owner)
    cust = _customer()
    sub = _sub(cust)
    Subscription.objects.filter(pk=sub.pk).update(status="awaiting_payment")
    sub.payments.update(status="failed")
    owner.post(f"/api/v1/network/customer-routers/{reg['router']['id']}/assign/", {"account_number": cust.account_number},
               format="json")
    router = CustomerRouter.objects.get(serial_number="HEX7A1B2C3")
    assert router.setup_login == ""  # no walled-garden login either
    assert _setup("HEX7A1B2C3", reg["setup_key"]).status_code == 402


def test_technician_can_only_install_for_a_customer_on_their_own_open_job(seeded):
    from apps.accounts.models import User
    from apps.support.models import WorkOrder

    owner = login("owner@demo.netpilot.co.ke")
    _register(owner)
    cust = _customer()
    tech = login("tech@demo.netpilot.co.ke")
    body = {"serial_number": "HEX7A1B2C3", "account_number": cust.account_number}
    WorkOrder.objects.filter(customer=cust).update(status="completed")
    assert tech.post("/api/v1/network/customer-routers/install/", body, format="json").status_code == 403
    wo = WorkOrder.objects.create(number="WO-T-1", work_type="installation", title="Install", customer=cust,
                                  technician=User.objects.get(email="tech@demo.netpilot.co.ke"), status="on_site")
    r = tech.post("/api/v1/network/customer-routers/install/", body, format="json")
    assert r.status_code == 200 and r.json()["paid"] is True
    assert CustomerRouter.objects.get(serial_number="HEX7A1B2C3").work_order == wo
    # technicians can't switch routers off/on; customers can't see the fleet at all
    rid = CustomerRouter.objects.get(serial_number="HEX7A1B2C3").pk
    assert tech.post(f"/api/v1/network/customer-routers/{rid}/switch/", {"on": False, "reason": "x"},
                     format="json").status_code == 403
    assert login("customer@demo.netpilot.co.ke").get("/api/v1/network/customer-routers/").status_code == 403


def test_admin_switch_off_blocks_internet_and_survives_renewals_until_switched_on(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    router, token = _ready(owner)
    sub = router.subscription
    acct = PPPoEAccount.objects.get(subscription=sub)
    provisioning.restore(sub)
    acct.refresh_from_db()
    assert acct.is_enabled
    url = f"/api/v1/network/customer-routers/{router.pk}/switch/"
    assert owner.post(url, {"on": False}, format="json").status_code == 400  # a reason is required
    assert owner.post(url, {"on": False, "reason": "Equipment not returned"}, format="json").status_code == 200
    acct.refresh_from_db()
    assert not acct.is_enabled
    provisioning.restore(sub)       # e.g. a renewal payment arrives
    provisioning.provision(sub)     # or a full re-provision
    acct.refresh_from_db()
    assert not acct.is_enabled      # the admin switch wins
    assert "disabled=yes" in _checkin(router.serial_number, token).content.decode()  # Wi-Fi off too
    assert owner.post(url, {"on": True}, format="json").json()["admin_enabled"] is True
    acct.refresh_from_db()
    assert acct.is_enabled
    # a switched-off router can't be set up again either
    owner.post(url, {"on": False, "reason": "test"}, format="json")
    key = owner.post(f"/api/v1/network/customer-routers/{router.pk}/setup-key/").json()["setup_key"]
    assert _setup(router.serial_number, key).status_code == 403


def test_only_network_provisioning_staff_can_switch_or_restart(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    router, _ = _ready(owner)
    fin = login("finance@demo.netpilot.co.ke")
    assert fin.post(f"/api/v1/network/customer-routers/{router.pk}/switch/", {"on": False, "reason": "x"},
                    format="json").status_code in (403, 404)


def test_restart_is_delivered_at_the_next_check_in_once(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    router, token = _ready(owner)
    assert owner.post(f"/api/v1/network/customer-routers/{router.pk}/restart/").status_code == 200
    assert "/system reboot" in _checkin(router.serial_number, token).content.decode()
    assert "/system reboot" not in _checkin(router.serial_number, token).content.decode()


def test_check_in_with_wrong_token_or_another_customers_login_is_flagged(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    router, token = _ready(owner)
    assert _checkin(router.serial_number, "not-the-token").status_code == 403
    assert SecurityAlert.objects.filter(code=f"cpe.bad_token.{router.pk}").exists()
    _checkin(router.serial_number, token, login="someone-else-99")
    assert SecurityAlert.objects.filter(code=f"cpe.login_mismatch.{router.pk}").exists()
    # issuing a new setup key (factory reset) revokes the old device token
    owner.post(f"/api/v1/network/customer-routers/{router.pk}/setup-key/")
    assert _checkin(router.serial_number, token).status_code == 403


def test_paying_customers_router_going_quiet_is_flagged_once(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    router, _ = _ready(owner)
    Subscription.objects.filter(pk=router.subscription_id).update(status="active")
    CustomerRouter.objects.filter(pk=router.pk).update(last_seen_at=timezone.now() - timedelta(minutes=20))
    assert cpe.watch()["offline_flagged"] == 1
    assert SecurityAlert.objects.filter(code="ops.customer_routers_offline").exists()
    assert cpe.watch()["offline_flagged"] == 0
    assert owner.get("/api/v1/network/customer-routers/?status=offline").json()["count"] == 1
    # It comes back: the alert closes by itself
    assert SecurityAlert.objects.filter(code="ops.customer_routers_offline", acknowledged_at__isnull=True).exists()
    CustomerRouter.objects.filter(pk=router.pk).update(last_seen_at=timezone.now(), offline_alerted_at=None)
    cpe.watch()
    assert not SecurityAlert.objects.filter(code="ops.customer_routers_offline", acknowledged_at__isnull=True).exists()


def test_scripts_never_carry_injected_text(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    r = owner.post("/api/v1/network/customer-routers/register/", {"serial_number": 'AB12"; /system reset-configuration',
                                                                  "mac_address": ""}, format="json")
    assert r.status_code == 201
    assert r.json()["router"]["serial_number"] == "AB12systemreset-configuration"
    assert "reset-configuration\"" not in r.json()["bootstrap"].split("serial=")[1].split("&")[0]


def test_switched_off_router_is_not_reported_or_reconnected_as_a_stuck_paying_customer(seeded):
    from apps.core.operations import watch
    from apps.subscriptions.models import SubscriptionEvent
    from apps.subscriptions.services import enforce_cutoffs

    owner = login("owner@demo.netpilot.co.ke")
    router, _ = _ready(owner)
    Subscription.objects.filter(pk=router.subscription_id).update(status="active")
    owner.post(f"/api/v1/network/customer-routers/{router.pk}/switch/", {"on": False, "reason": "Unpaid equipment"}, format="json")
    Subscription.objects.filter(pk=router.subscription_id).update(updated_at=timezone.now() - timedelta(hours=1))
    enforce_cutoffs()
    acct = PPPoEAccount.objects.get(subscription_id=router.subscription_id)
    assert not acct.is_enabled
    assert not SubscriptionEvent.objects.filter(subscription_id=router.subscription_id, event="network_reconnected_by_check").exists()
    watch()
    assert not SecurityAlert.objects.filter(code="ops.reconnect_stuck", acknowledged_at__isnull=True).exists()
