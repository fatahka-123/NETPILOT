import hashlib
from datetime import timedelta

import pyotp
from django.contrib.auth.hashers import check_password, make_password
from django.utils import timezone

from apps.core.middleware import client_ip

from .models import LoginEvent, OneTimeCode

MAX_FAILED = 5
LOCK_MINUTES = 15


FAILED_EVENTS = {"login_failed", "mfa_failed", "login_locked"}


def record_login(user, event, request, email=""):
    ip = client_ip(request)
    LoginEvent.objects.create(user=user, email_attempted=email[:254], event=event, ip_address=ip,
                              user_agent=request.META.get("HTTP_USER_AGENT", "")[:255] if request else "")
    if event in FAILED_EVENTS:
        from apps.core import firewall

        firewall._safely(firewall.strike, ip, firewall.FAILED_SIGN_IN_POINTS, "repeated failed sign-ins")


def register_failure(user):
    user.failed_logins += 1
    locked = user.failed_logins >= MAX_FAILED
    if locked:
        user.locked_until = timezone.now() + timedelta(minutes=LOCK_MINUTES)
        user.failed_logins = 0
    user.save(update_fields=["failed_logins", "locked_until"])
    if locked:
        from apps.core.audit import audit

        audit("auth.account_locked", category="auth", target=user, actor=None, metadata={"role": user.role})
        if user.is_staff_member:
            from apps.core.alerts import notify_owner

            notify_owner("NetPilot: staff account locked",
                         f"{user.email} ({user.get_role_display()}) was locked for {LOCK_MINUTES} minutes after "
                         f"{MAX_FAILED} wrong passwords. If that wasn't them, someone may be guessing the password.")


# Owner/admin accounts that can change money, routers or other staff: a sign-in from a new place sends an alert.
ALERT_ROLES = {"super_admin", "isp_owner", "operations_manager", "network_admin", "finance_manager"}


def alert_if_new_place(user, request):
    """Call before recording this sign-in. 'New place' = an IP this account hasn't signed in from in 90 days."""
    if user.role not in ALERT_ROLES:
        return False
    ip = client_ip(request)
    if not ip:
        return False
    seen = LoginEvent.objects.filter(user=user, event="login_success", ip_address=ip,
                                     created_at__gte=timezone.now() - timedelta(days=90)).exists()
    if seen:
        return False
    from apps.core.alerts import notify_owner

    device = (request.META.get("HTTP_USER_AGENT", "") or "unknown device")[:120]
    return notify_owner("NetPilot: sign-in from a new place",
                        f"{user.email} ({user.get_role_display()}) signed in from {ip} ({device}). If this wasn't you "
                        f"or your staff, change that password now and revoke the session in Account > Security.")


def mfa_setup_required(user):
    """Staff must turn on 2-step sign-in before using NetPilot (when REQUIRE_STAFF_MFA is on)."""
    from django.conf import settings

    return bool(getattr(settings, "REQUIRE_STAFF_MFA", False) and user and user.is_staff_member and not user.mfa_enabled)


OTP_LIMIT_10_MIN = 3
OTP_LIMIT_DAY = 10


def issue_otp(destination, purpose, user=None, ttl_minutes=10):
    """Creates an OTP and returns the plain code (to be sent via SMS/email, never stored in plain text).

    Limited per phone/email (3 per 10 minutes, 10 per day) so nobody can flood a person with texts or run up the
    SMS bill, whatever internet address they use."""
    from rest_framework.exceptions import Throttled

    now = timezone.now()
    sent = OneTimeCode.objects.filter(destination=destination)
    if sent.filter(created_at__gte=now - timedelta(minutes=10)).count() >= OTP_LIMIT_10_MIN:
        raise Throttled(detail="Too many codes requested for this number. Please wait 10 minutes.")
    if sent.filter(created_at__gte=now - timedelta(days=1)).count() >= OTP_LIMIT_DAY:
        raise Throttled(detail="Too many codes requested for this number today. Please try again tomorrow.")
    code = OneTimeCode.generate_code()
    OneTimeCode.objects.filter(destination=destination, purpose=purpose, used_at__isnull=True).update(used_at=timezone.now())
    OneTimeCode.objects.create(user=user, destination=destination, purpose=purpose, code_hash=make_password(code),
                               expires_at=timezone.now() + timedelta(minutes=ttl_minutes))
    return code


def verify_otp(destination, purpose, code):
    otp = OneTimeCode.objects.filter(destination=destination, purpose=purpose, used_at__isnull=True,
                                     expires_at__gt=timezone.now()).order_by("-created_at").first()
    if not otp:
        return None
    otp.attempts += 1
    if otp.attempts > 5:
        otp.used_at = timezone.now()
        otp.save()
        return None
    if check_password(code, otp.code_hash):
        otp.used_at = timezone.now()
        otp.save()
        return otp
    otp.save()
    return None


def new_mfa_secret():
    return pyotp.random_base32()


def verify_totp(user, code):
    if not user.mfa_secret:
        return False
    return pyotp.TOTP(user.mfa_secret).verify(str(code), valid_window=1)


def mfa_uri(user):
    return pyotp.TOTP(user.mfa_secret).provisioning_uri(name=user.email, issuer_name="NetPilot")


def token_fingerprint(token):
    return hashlib.sha256(str(token).encode()).hexdigest()[:64]
