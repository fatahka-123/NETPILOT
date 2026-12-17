"""NetPilot's own firewall: probes and repeated failures get an address blocked for a while, without ever blocking
signed-in users, M-Pesa confirmations, routers, the hotspot sign-in page or internal addresses."""
from datetime import timedelta
from unittest import mock

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import LoginEvent, User
from apps.core import firewall
from apps.core.models import FirewallBan

pytestmark = pytest.mark.django_db
ATTACKER = "41.90.66.6"
PW = "Verify-Firewall-2026!"


@pytest.fixture(autouse=True)
def _fresh():
    cache.clear()
    yield
    cache.clear()


def _client(ip=ATTACKER, user=None):
    c = APIClient(HTTP_X_FORWARDED_FOR=ip)
    if user:
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(user).access_token}")
    return c


def test_probes_for_weak_spots_get_the_address_blocked():
    c = _client()
    for path in ("/wp-login.php", "/.env", "/phpmyadmin/index.php"):
        assert c.get(path).status_code == 404
    entry = FirewallBan.objects.get(ip_address=ATTACKER)
    assert entry.created_by is None and entry.expires_at - entry.created_at <= timedelta(hours=1, minutes=1)
    r = c.post("/api/v1/accounts/login/", {"email": "x@example.com", "password": "nope"}, format="json")
    assert r.status_code == 403 and r.json()["error"] == "blocked"
    assert _client("102.68.1.1").post("/api/v1/accounts/login/", {"email": "x@example.com", "password": "nope"},
                                      format="json").status_code == 401  # other addresses unaffected


def test_ordinary_pages_are_not_probes():
    for path in ("/api/v1/accounts/me/", "/api/v1/hotspot/portal/otp/", "/health/", "/api/v1/core/settings/",
                 "/admin/customers/1", "/portal/payments"):
        assert not firewall.is_scan(path), path


def test_signed_in_users_machines_and_the_hotspot_page_are_never_blocked():
    firewall.ban(ATTACKER, "test")
    user = User.objects.create_user(email="home@example.com", password=PW, role="residential_customer")
    assert _client(user=user).get("/api/v1/accounts/me/").status_code == 200  # shared address, signed in
    c = _client()
    assert c.get("/health/").status_code == 200
    callback = c.post("/api/v1/payments/pay/notify/stk/wrong-token/", {}, format="json")  # refuses the wrong key itself
    assert "blocked" not in callback.content.decode()
    assert c.post("/api/v1/network/ingest/", {}, format="json").status_code == 401  # router agents check their key
    assert c.post("/api/v1/hotspot/portal/otp/", {}, format="json").status_code != 403
    assert c.get("/api/v1/accounts/me/").status_code == 403


def test_repeated_failed_sign_ins_block_the_address():
    User.objects.create_user(email="victim@example.com", password=PW, role="residential_customer")
    c = _client()
    for i in range(firewall.BAN_POINTS):
        c.post("/api/v1/accounts/login/", {"email": f"guess{i}@example.com", "password": "wrong"}, format="json")
    # The first 10 fail, then the per-minute sign-in limit answers "too many requests": both count.
    assert FirewallBan.objects.filter(ip_address=ATTACKER).exists()
    assert c.post("/api/v1/accounts/login/", {"email": "victim@example.com", "password": PW},
                  format="json").json()["error"] == "blocked"


def test_staff_office_and_internal_addresses_are_never_banned():
    staff = User.objects.create_user(email="ops@example.com", password=PW, role="operations_manager")
    LoginEvent.objects.create(user=staff, event="login_success", ip_address="102.0.0.9")
    for _ in range(5):
        firewall.strike("102.0.0.9", firewall.SCAN_POINTS, "test")
        firewall.strike("10.1.2.3", firewall.SCAN_POINTS, "test")
        firewall.strike("127.0.0.1", firewall.SCAN_POINTS, "test")
    assert not FirewallBan.objects.exists()


def test_repeat_offenders_are_blocked_longer_and_the_owner_is_alerted_once_a_day():
    with mock.patch("apps.core.alerts.notify_owner", return_value=True) as alert:
        first = firewall.ban(ATTACKER, "probing")
        second = firewall.ban(ATTACKER, "probing again")
    assert first.expires_at - first.created_at < timedelta(hours=2)
    assert timedelta(hours=5) < second.expires_at - second.created_at < timedelta(hours=7)
    assert alert.call_count == 1 and ATTACKER in alert.call_args.args[1]


def test_owner_sees_unblocks_and_blocks_addresses():
    owner = User.objects.create_user(email="owner@example.com", password=PW, role="isp_owner")
    support = User.objects.create_user(email="support@example.com", password=PW, role="support_agent")
    entry = firewall.ban(ATTACKER, "probing")
    c = _client("102.68.9.9", owner)
    rows = c.get("/api/v1/core/firewall/?state=active").json()
    rows = rows.get("results", rows)
    assert [r["ip_address"] for r in rows] == [ATTACKER] and rows[0]["automatic"] is True
    assert _client("102.68.9.10", support).post(f"/api/v1/core/firewall/{entry.pk}/lift/").status_code == 403
    assert c.post(f"/api/v1/core/firewall/{entry.pk}/lift/").status_code == 200
    assert not firewall.is_banned(ATTACKER)
    assert _client().get("/api/v1/accounts/me/").status_code == 401  # back to normal (not signed in)
    r = c.post("/api/v1/core/firewall/", {"ip_address": "45.9.9.9", "reason": "Spam", "days": 3}, format="json")
    assert r.status_code == 201 and firewall.is_banned("45.9.9.9")
    assert c.post("/api/v1/core/firewall/", {"ip_address": "102.68.9.9", "reason": "me"}, format="json").status_code == 400


def test_expired_bans_stop_blocking():
    FirewallBan.objects.create(ip_address=ATTACKER, reason="old", expires_at=timezone.now() - timedelta(minutes=1))
    assert not firewall.is_banned(ATTACKER)
    assert _client().get("/api/v1/accounts/me/").status_code == 401


def test_a_broken_firewall_never_takes_the_site_down():
    with mock.patch("apps.core.firewall.active_bans", side_effect=RuntimeError("database busy")), \
            mock.patch("apps.core.firewall.ban", side_effect=RuntimeError("database busy")):
        c = _client()
        assert c.get("/wp-login.php").status_code == 404
        assert c.post("/api/v1/accounts/login/", {"email": "x@example.com", "password": "nope"},
                      format="json").status_code == 401
