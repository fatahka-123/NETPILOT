from django.utils import timezone

from apps.core.middleware import client_ip, get_request

from .models import CameraAccessGrant, CameraAccessLog


def can_access(user, camera, level="live"):
    # Staff do NOT get blanket camera access: they need an explicit, time-limited grant from the customer.
    site = camera.site
    if site.customer.user_id == user.pk:
        return True
    order = {"live": 0, "live_playback": 1, "admin": 2}
    now = timezone.now()
    for g in CameraAccessGrant.objects.filter(site=site, user=user).prefetch_related("cameras"):
        if g.expires_at and g.expires_at < now:
            continue
        if order[g.level] < order[level]:
            continue
        cams = list(g.cameras.all())
        if not cams or camera in cams:
            return True
    return False


def log_access(user, camera, action):
    CameraAccessLog.objects.create(camera=camera, user=user, action=action, ip_address=client_ip(get_request()))


def security_check(customer):
    """Configuration checks we can actually verify, plus awareness recommendations."""
    findings, score = [], 100
    from apps.home.models import ContentFilterProfile

    if not customer.user.mfa_enabled:
        findings.append({"severity": "medium", "item": "Two-factor authentication is off for your NetPilot account.",
                         "fix": "Enable 2FA in Account → Security."})
        score -= 15
    if not ContentFilterProfile.objects.filter(customer=customer).exists():
        findings.append({"severity": "low", "item": "No DNS malicious-domain filtering profile.",
                         "fix": "Enable a security DNS profile (e.g. Cloudflare 1.1.1.2 malware blocking) in NetPilot Home."})
        score -= 10
    from apps.home.models import HouseholdDevice

    unknown = HouseholdDevice.objects.filter(customer=customer, custom_name="", member__isnull=True).count()
    if unknown:
        findings.append({"severity": "low", "item": f"{unknown} unnamed device(s) on your network.",
                         "fix": "Review devices in NetPilot Home; block any you don't recognise and change your Wi-Fi password."})
        score -= min(15, unknown * 3)
    from apps.accounts.models import LoginEvent

    from datetime import timedelta

    fails = LoginEvent.objects.filter(user=customer.user, event="login_failed",
                                      created_at__gte=timezone.now() - timedelta(days=7)).count()
    if fails >= 3:
        findings.append({"severity": "high", "item": f"{fails} failed sign-in attempts in the last 7 days.",
                         "fix": "Change your password and enable 2FA."})
        score -= 20
    findings.append({"severity": "info", "item": "Router admin password",
                     "fix": "Make sure your router's admin password isn't the default and firmware is up to date."})
    return {"score": max(0, score), "findings": findings}
