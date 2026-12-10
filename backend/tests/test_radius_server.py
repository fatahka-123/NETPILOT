"""End-to-end against a real FreeRADIUS server (the one in infra/freeradius), playing the part of a MikroTik.

M-Pesa sandbox payment -> NetPilot -> RADIUS database -> FreeRADIUS answers the router: accept with the right speed,
time and data limits; refuse a second device, another venue, an expired code and a suspended home account.

Runs only where a test FreeRADIUS server is available:
    NETPILOT_RADIUS_TEST=1 RADIUS_TEST_DB=postgres://np:np@localhost:5432/radius RADIUS_TEST_SECRET=... pytest tests/test_radius_server.py
"""
import os
import shutil
import subprocess
import uuid
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import IntegrationConfig
from apps.hotspot import services as hs
from apps.hotspot.models import HotspotLocation, Voucher
from apps.payments.models import Payment

from .conftest import guest_token
from .test_mpesa_integration import callback, daraja  # noqa: F401 (fixture)

pytestmark = [pytest.mark.django_db,
              pytest.mark.skipif(not (os.environ.get("NETPILOT_RADIUS_TEST") and shutil.which("radclient")),
                                 reason="needs a FreeRADIUS test server")]
SECRET = os.environ.get("RADIUS_TEST_SECRET", "testing-secret-123")


def radius(kind, **attrs):
    """Send one request the way a MikroTik does. Returns (reply code, reply text)."""
    body = ", ".join(f'{k.replace("_", "-")} = "{v}"' for k, v in attrs.items())
    port = "auth" if kind == "auth" else "acct"
    out = subprocess.run(["radclient", "-x", "-r", "1", "-t", "3", "127.0.0.1", port, SECRET], input=body,
                         capture_output=True, text=True, timeout=15).stdout
    for code in ("Access-Accept", "Access-Reject", "Accounting-Response"):
        if f"Received {code}" in out:
            return code, out
    return "no answer", out


def login(user, password, nas="", mac="AA:BB:CC:00:00:01"):
    return radius("auth", User_Name=user, User_Password=password, NAS_Identifier=nas, Calling_Station_Id=mac)


def start_session(user, nas, mac):
    sid = uuid.uuid4().hex[:16]
    radius("acct", User_Name=user, Acct_Status_Type="Start", Acct_Session_Id=sid, NAS_Identifier=nas,
           NAS_IP_Address="127.0.0.1", NAS_Port="1", Calling_Station_Id=mac, Framed_IP_Address="10.5.50.20")
    return sid


@pytest.fixture
def radius_live(settings):
    settings.RADIUS = {**settings.RADIUS, "MODE": "live",
                       "DATABASE_URL": os.environ.get("RADIUS_TEST_DB", "postgres://np:np@localhost:5432/radius")}
    IntegrationConfig.objects.filter(kind="freeradius").update(mode="live")
    import psycopg

    with psycopg.connect(settings.RADIUS["DATABASE_URL"]) as conn, conn.cursor() as cur:
        for t in ("radcheck", "radreply", "radusergroup", "radacct", "radpostauth"):
            cur.execute(f"DELETE FROM {t}")  # noqa: S608
        conn.commit()
    return settings.RADIUS["DATABASE_URL"]


def _live_mpesa(daraja):
    """With RADIUS connected only real (live M-Pesa) money may give internet, so pay through live mode (simulated)."""
    from apps.payments.mpesa_config import get_config

    r = daraja.fin.put("/api/v1/payments/mpesa-settings/", {"mode": "live", "environments": {"live": {
        "shortcode": "4123456", "consumer_key": "live-key", "consumer_secret": "live-secret", "passkey": "live-pass"}}},
        format="json")
    assert r.status_code == 200, r.content
    daraja.token = get_config().secrets["callback_token"]


def test_paid_wifi_code_gets_online_and_cannot_be_shared_moved_or_reused(daraja, radius_live):  # noqa: F811
    _live_mpesa(daraja)
    loc = HotspotLocation.objects.select_related("router").get(slug="kitengela-mall")
    loc.router.provisioning_method = "radius"
    loc.router.identity = "venue-kitengela"
    loc.router.save(update_fields=["provisioning_method", "identity"])
    pkg = loc.packages.order_by("price").first()
    pkg.internet.max_devices = 1
    pkg.internet.save(update_fields=["max_devices"])

    # 1. guest buys, Safaricom confirms the payment
    c = APIClient()
    r = c.post("/api/v1/hotspot/portal/purchase/", {"location": loc.slug, "package": pkg.id, "phone": "0711222444",
                                                    "mac": "AA:BB:CC:00:00:01", "guest_token": guest_token("0711222444")},
               format="json")
    assert r.status_code == 201, r.content
    pay = Payment.objects.get(pk=r.json()["payment_id"])
    code_before, _ = login("guess", "guess", "venue-kitengela")
    assert code_before == "Access-Reject"                       # nothing works before payment
    assert callback(daraja, pay, phone=254711222444, receipt="SBXRAD0001").status_code == 200
    from apps.hotspot.models import HotspotPurchase

    v = HotspotPurchase.objects.get(pk=r.json()["purchase_id"]).voucher
    assert v is not None

    # 2. the router asks RADIUS: accepted, with the package speed, time and data limit
    code, out = login(v.code, v.password, "venue-kitengela")
    assert code == "Access-Accept", out
    assert "Mikrotik-Rate-Limit" in out and pkg.internet.rate_limit() in out
    assert "Session-Timeout" in out
    start_session(v.code, "venue-kitengela", "AA:BB:CC:00:00:01")

    # 3. wrong password, a second phone, another venue: all refused
    assert login(v.code, "wrong", "venue-kitengela")[0] == "Access-Reject"
    assert login(v.code, v.password, "venue-kitengela", mac="AA:BB:CC:00:00:02")[0] == "Access-Reject"
    assert login(v.code, v.password, "venue-elsewhere")[0] == "Access-Reject"

    # 4. replaying Safaricom's message doesn't give a second code
    callback(daraja, pay, phone=254711222444, receipt="SBXRAD0001")
    assert Voucher.objects.filter(phone=v.phone).count() == 1

    # 5. time runs out: the login is removed and the code no longer works anywhere
    Voucher.objects.filter(pk=v.pk).update(status="active", first_used_at=timezone.now() - timedelta(days=2),
                                           expires_at=timezone.now() - timedelta(minutes=1))
    hs.expire_vouchers()
    radius("acct", User_Name=v.code, Acct_Status_Type="Stop", Acct_Session_Id="x", NAS_Identifier="venue-kitengela",
           NAS_IP_Address="127.0.0.1")
    assert login(v.code, v.password, "venue-kitengela")[0] == "Access-Reject"


def test_home_pppoe_follows_payment_and_expiry(daraja, radius_live):  # noqa: F811
    from apps.subscriptions.models import Subscription
    from apps.subscriptions.services import enforce_cutoffs, process_expirations

    from .test_mpesa_integration import john, renew

    _live_mpesa(daraja)
    _, sub = john()
    router = sub.router or getattr(getattr(sub, "pppoe", None), "router", None)
    if not router or not hasattr(sub, "pppoe"):
        pytest.skip("demo home customer has no router")
    router.provisioning_method = "radius"
    router.save(update_fields=["provisioning_method"])
    # Paid time and grace hours both used up, not paid: the account must not log in.
    Subscription.objects.filter(pk=sub.pk).update(status="active", expires_at=timezone.now() - timedelta(days=3))
    process_expirations()
    process_expirations()
    enforce_cutoffs()
    sub.refresh_from_db()
    user, pw = sub.pppoe.username, sub.pppoe.password
    code, out = login(user, pw)
    assert code == "Access-Reject", out

    # Customer renews through M-Pesa: access comes back without anyone touching it.
    r = renew()
    assert r.status_code == 201, r.content
    pay = Payment.objects.get(pk=r.json()["id"])
    assert callback(daraja, pay, receipt="SBXRAD0002").status_code == 200
    sub.refresh_from_db()
    assert sub.status == "active" and sub.expires_at > timezone.now()
    enforce_cutoffs()
    code, out = login(user, pw)
    assert code == "Access-Accept", out
    assert "Mikrotik-Rate-Limit" in out
    start_session(user, "", "AA:BB:CC:00:00:09")
    # Same account from a second place at the same time: refused.
    assert login(user, pw, mac="AA:BB:CC:00:00:10")[0] == "Access-Reject"


def test_radius_alone_ends_access_on_time_and_never_logs_passwords(radius_live):
    """Even if NetPilot can't be reached at the moment a plan ends, RADIUS refuses the login after the paid time."""
    import time

    import psycopg

    from apps.network import radius as rad

    rad.upsert_user("np-expiry-check", "pw-12345", "home-10m", "10M/10M", access_until=timezone.now() + timedelta(seconds=4))
    code, out = login("np-expiry-check", "pw-12345")
    assert code == "Access-Accept", out
    assert "Session-Timeout" in out  # the router ends the session at the paid-until time
    time.sleep(5)
    assert login("np-expiry-check", "pw-12345")[0] == "Access-Reject"
    with psycopg.connect(radius_live) as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM radpostauth WHERE pass <> ''")
        assert cur.fetchone()[0] == 0


def test_wifi_code_is_refused_by_radius_itself_once_its_time_is_up(seeded, radius_live):
    """A Wi-Fi code can't be used past its time even if NetPilot never gets to remove it (router unreachable)."""
    import time

    loc = HotspotLocation.objects.select_related("router").get(slug="kitengela-mall")
    loc.router.provisioning_method = "radius"
    loc.router.identity = "venue-kitengela"
    loc.router.save(update_fields=["provisioning_method", "identity"])
    v = Voucher.objects.create(code=Voucher.new_code(), password="pw1234", product=loc.packages.order_by("price").first(),
                               location=loc, status="active", phone="254711000555",
                               first_used_at=timezone.now(), expires_at=timezone.now() + timedelta(seconds=4))
    hs.provision_voucher(v, loc, seconds=3600)  # even if a long session time were sent, the end moment wins
    nas = loc.router.identity or ""
    code, out = login(v.code, "pw1234", nas=nas)
    assert code == "Access-Accept", out
    time.sleep(5)
    assert login(v.code, "pw1234", nas=nas)[0] == "Access-Reject"
