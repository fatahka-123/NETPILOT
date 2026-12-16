"""Demo accounts off on the real server, 2-step sign-in required for staff, phone alerts on risky sign-ins."""
from unittest import mock

import pyotp
import pytest
from django.core.management import call_command
from django.test import override_settings
from rest_framework.test import APIClient

from apps.accounts.models import User

pytestmark = pytest.mark.django_db
PW = "Verify-Hardening-2026!"
OUTSIDE = {"HTTP_X_FORWARDED_FOR": "41.90.1.10"}  # a real visitor comes through the web server


def _user(email, role, **extra):
    u = User.objects.create_user(email=email, password=PW, role=role, **extra)
    return u


def _login(email, ip="41.90.1.10", code=None):
    c = APIClient(HTTP_X_FORWARDED_FOR=ip)
    body = {"email": email, "password": PW}
    if code:
        body["mfa_code"] = code
    return c, c.post("/api/v1/accounts/login/", body, format="json")


# ---------------------------------------------------------------- demo accounts
@override_settings(DEMO_ACCOUNTS_ENABLED=False)
def test_demo_accounts_cannot_sign_in_on_the_real_server():
    _user("owner@demo.netpilot.co.ke", "isp_owner")
    _, r = _login("owner@demo.netpilot.co.ke")
    assert r.status_code == 401
    from apps.core.live import lock_demo_accounts

    assert lock_demo_accounts() == 1 and not User.objects.get(email="owner@demo.netpilot.co.ke").is_active


def test_demo_accounts_still_work_for_local_testing():
    _user("ops@demo.netpilot.co.ke", "operations_manager")
    assert _login("ops@demo.netpilot.co.ke")[1].status_code == 200


# ---------------------------------------------------------------- 2-step sign-in for staff
@override_settings(REQUIRE_STAFF_MFA=True)
def test_staff_must_set_up_2_step_sign_in_before_anything_else():
    _user("finance@example.com", "finance_manager")
    c, r = _login("finance@example.com")
    assert r.status_code == 200 and r.json()["mfa_setup_required"] is True
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.json()['access']}")
    blocked = c.get("/api/v1/payments/payments/")
    assert blocked.status_code == 403 and blocked.json()["error"] == "mfa_setup_required"
    assert c.get("/api/v1/accounts/me/").json()["mfa_setup_required"] is True
    uri = c.get("/api/v1/accounts/mfa/").json()["otpauth_uri"]
    secret = uri.split("secret=")[1].split("&")[0]
    assert c.post("/api/v1/accounts/mfa/", {"code": pyotp.TOTP(secret).now()}, format="json").status_code == 200
    assert c.get("/api/v1/payments/payments/").status_code == 200  # unlocked straight away
    # From now on signing in needs the code too.
    assert _login("finance@example.com")[1].json()["error"] == "mfa_required"
    assert _login("finance@example.com", code=pyotp.TOTP(secret).now())[1].status_code == 200


@override_settings(REQUIRE_STAFF_MFA=True)
def test_customers_are_not_asked_for_2_step_sign_in():
    _user("home@example.com", "residential_customer")
    c, r = _login("home@example.com")
    assert r.status_code == 200 and not r.json().get("mfa_setup_required")
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.json()['access']}")
    assert c.get("/api/v1/accounts/me/").json()["mfa_setup_required"] is False


@override_settings(REQUIRE_STAFF_MFA=True)
def test_server_warm_up_is_not_blocked():
    from rest_framework_simplejwt.tokens import RefreshToken

    owner = _user("owner@example.com", "isp_owner")
    c = APIClient()  # straight to the app on this machine: no forwarded address
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(owner).access_token}")
    assert c.get("/api/v1/accounts/sessions/").status_code == 200


def test_owner_can_reset_lost_2_step_sign_in(monkeypatch):
    owner = _user("boss@example.com", "super_admin", mfa_enabled=True, mfa_secret=pyotp.random_base32())
    monkeypatch.setenv("NETPILOT_ADMIN_EMAIL", "boss@example.com")
    monkeypatch.setenv("NETPILOT_ADMIN_PASSWORD", PW)
    monkeypatch.setenv("NETPILOT_ADMIN_RESET_2FA", "true")
    call_command("ensure_admin")
    owner.refresh_from_db()
    assert owner.mfa_enabled is False and owner.mfa_secret == ""


# ---------------------------------------------------------------- phone alerts
@override_settings(ALERT_TOPIC="test-topic")
def test_owner_sign_in_from_a_new_place_alerts_once():
    _user("owner2@example.com", "isp_owner")
    with mock.patch("apps.core.alerts.notify_owner", return_value=True) as alert:
        _login("owner2@example.com", ip="41.90.1.10")
        _login("owner2@example.com", ip="41.90.1.10")  # same place again: no second alert
        _login("owner2@example.com", ip="102.68.5.7")  # new place
    titles = [c.args[0] for c in alert.call_args_list]
    assert titles == ["NetPilot: sign-in from a new place"] * 2
    assert "102.68.5.7" in alert.call_args_list[1].args[1]


@override_settings(ALERT_TOPIC="test-topic")
def test_support_agent_sign_ins_do_not_alert_but_a_locked_staff_account_does():
    _user("agent@example.com", "support_agent")
    with mock.patch("apps.core.alerts.notify_owner", return_value=True) as alert:
        _login("agent@example.com")
        c = APIClient(**OUTSIDE)
        for _ in range(5):
            c.post("/api/v1/accounts/login/", {"email": "agent@example.com", "password": "wrong-password"}, format="json")
    assert [c.args[0] for c in alert.call_args_list] == ["NetPilot: staff account locked"]


def test_alert_goes_to_the_ntfy_topic():
    from apps.core.alerts import notify_owner

    with override_settings(ALERT_TOPIC="topic-x", ALERT_URL="https://ntfy.example"), \
            mock.patch("apps.core.alerts.requests.post") as send:
        assert notify_owner("Title", "Message", wait=True)
    assert send.call_args.args[0] == "https://ntfy.example/topic-x" and send.call_args.kwargs["data"] == b"Message"
    with override_settings(ALERT_TOPIC=""):
        assert notify_owner("Title", "Message") is False
