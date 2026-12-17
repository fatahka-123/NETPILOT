"""NetPilot's own firewall, in front of every API request (Render already filters floods/DDoS at its Cloudflare edge).

- Probes for weak spots that NetPilot doesn't have (WordPress logins, .env files, phpMyAdmin, path tricks…) answer
  "not found" straight away and count heavily against the address.
- Failed sign-ins and "too many requests" answers count a little.
- An address that reaches BAN_POINTS within an hour is blocked for 1 hour; repeat offenders 6 hours, then 1 day, then
  7 days. The owner gets a phone alert (at most one per address per day).
- Many people share one internet address in Kenya (mobile networks, everyone on a hotspot), so: signed-in users are
  never blocked, staff addresses used to sign in during the last week are never banned, and the machine endpoints
  (M-Pesa confirmations, routers, the RADIUS server, webhooks: they check their own secret keys) and the hotspot
  sign-in page are never blocked.
"""
import ipaddress
import logging
import re
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from django.urls import Resolver404, resolve
from django.utils import timezone

from .middleware import client_ip

logger = logging.getLogger(__name__)

BAN_POINTS = 30          # points within an hour that get an address blocked
SCAN_POINTS = 10         # one probe for a weak spot (3 probes = blocked)
FAILED_SIGN_IN_POINTS = 1
THROTTLED_POINTS = 1
BAN_STEPS = [timedelta(hours=1), timedelta(hours=6), timedelta(days=1), timedelta(days=7)]

# Things only attack tools ask for: NetPilot has none of them.
SCANNER = re.compile(
    r"(?:^|/)(?:wp-admin|wp-login|wp-content|wp-includes|wordpress|xmlrpc\.php|phpmyadmin|pma|myadmin|adminer"
    r"|\.env|\.git|\.svn|\.hg|\.aws|\.ssh|\.htaccess|\.htpasswd|\.DS_Store|cgi-bin|vendor/phpunit|actuator"
    r"|server-status|boaform|HNAP1|owa|autodiscover|telescope|solr|druid|jenkins|manager/html)(?:$|[/._?])"
    r"|\.(?:php\d?|asp|aspx|jsp|cgi|sql|bak|old|swp|tar|tgz|rar|7z)$|\.\./|%2e%2e|/etc/passwd|win\.ini",
    re.I)
ALWAYS_OPEN = ("/health/", "/api/v1/hotspot/portal/")
TRUST_CACHE = "fw:trusted"
BANS_CACHE = "fw:bans"


def is_scan(path):
    return bool(SCANNER.search(path))


def _trusted():
    """Addresses staff signed in from in the last 7 days: never banned (a shared office or mobile address)."""
    ips = cache.get(TRUST_CACHE)
    if ips is None:
        from apps.accounts.models import LoginEvent

        ips = set(LoginEvent.objects.filter(event="login_success", created_at__gte=timezone.now() - timedelta(days=7),
                                            user__role__in=_staff_roles())
                  .exclude(ip_address=None).values_list("ip_address", flat=True).distinct())
        cache.set(TRUST_CACHE, ips, 600)
    return ips


def _staff_roles():
    from apps.accounts.rbac import STAFF_ROLES

    return list(STAFF_ROLES)


def active_bans():
    """{ip: expires_at} of current bans, kept in memory for 30 s."""
    bans = cache.get(BANS_CACHE)
    if bans is None:
        from .models import FirewallBan

        bans = dict(FirewallBan.objects.filter(lifted_at=None, expires_at__gt=timezone.now())
                    .values_list("ip_address", "expires_at"))
        cache.set(BANS_CACHE, bans, 30)
    return bans


def is_banned(ip):
    expires = active_bans().get(ip)
    return bool(expires and expires > timezone.now())


def _internal(ip):
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return True
    return a.is_private or a.is_loopback or a.is_link_local  # this server, Render's own network


def strike(ip, points, reason):
    """Count something suspicious from `ip`; block it once it reaches BAN_POINTS within an hour."""
    if not ip or not getattr(settings, "FIREWALL_ENABLED", True) or _internal(ip) or ip in _trusted() or is_banned(ip):
        return False
    key = f"fw:pts:{ip}"
    cache.add(key, 0, 3600)
    try:
        total = cache.incr(key, points)
    except ValueError:  # expired between add and incr
        cache.set(key, points, 3600)
        total = points
    if total >= BAN_POINTS:
        cache.delete(key)
        ban(ip, reason)
        return True
    return False


def ban(ip, reason, by=None, duration=None):
    from .audit import audit
    from .models import FirewallBan

    earlier = FirewallBan.objects.filter(ip_address=ip, created_at__gte=timezone.now() - timedelta(days=30)).count()
    duration = duration or BAN_STEPS[min(earlier, len(BAN_STEPS) - 1)]
    entry = FirewallBan.objects.create(ip_address=ip, reason=reason[:200], expires_at=timezone.now() + duration,
                                       created_by=by)
    cache.delete(BANS_CACHE)
    audit("security.ip_blocked", category="security", actor=by,
          metadata={"ip": ip, "reason": reason, "hours": round(duration.total_seconds() / 3600, 1), "automatic": not by})
    if not by and cache.add(f"fw:alerted:{ip}", 1, 86400):
        from .alerts import notify_owner

        when = f"{int(duration.total_seconds() // 3600)} hour(s)" if duration < timedelta(days=1) else f"{duration.days} day(s)"
        notify_owner("NetPilot blocked an attacker",
                     f"Address {ip} was blocked for {when}: {reason}. Signed-in users aren't affected. "
                     f"You can unblock it in Security > Blocked addresses.", priority="default", tags="shield")
    logger.warning("firewall: blocked %s for %s (%s)", ip, duration, reason)
    return entry


def lift(entry, by):
    entry.lifted_at, entry.lifted_by = timezone.now(), by
    entry.save(update_fields=["lifted_at", "lifted_by"])
    cache.delete(BANS_CACHE)
    cache.delete(f"fw:pts:{entry.ip_address}")
    from .audit import audit

    audit("security.ip_unblocked", category="security", actor=by, metadata={"ip": entry.ip_address})


def _always_open(request):
    path = request.path
    if path.startswith(ALWAYS_OPEN):
        return True
    try:
        view = getattr(resolve(path).func, "view_class", None)
    except Resolver404:
        return False
    # Machine endpoints (M-Pesa, routers, RADIUS server, webhooks) check their own secret key instead of a sign-in.
    return view is not None and getattr(view, "authentication_classes", None) == []


def _signed_in(request):
    if not request.META.get("HTTP_AUTHORIZATION", "").startswith("Bearer "):
        return False
    try:
        from rest_framework_simplejwt.authentication import JWTAuthentication

        auth = JWTAuthentication()
        user = auth.get_user(auth.get_validated_token(auth.get_raw_token(auth.get_header(request))))
        return bool(user and user.is_active)
    except Exception:
        return False


BLOCKED = {"error": "blocked", "detail": "Too many suspicious requests came from your network. Please try again later."}


def _safely(fn, *args, default=False):
    """The firewall must never take NetPilot down: if it can't check (database busy, table missing), let the request
    through and log why."""
    try:
        return fn(*args)
    except Exception:  # noqa: BLE001 - deliberately broad: fail open
        logger.exception("firewall: %s failed, letting the request through", getattr(fn, "__name__", fn))
        return default


class FirewallMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not getattr(settings, "FIREWALL_ENABLED", True):
            return self.get_response(request)
        ip = client_ip(request)
        if is_scan(request.path):
            _safely(strike, ip, SCAN_POINTS, f"probing for weak spots ({request.path[:60]})")
            return JsonResponse({"detail": "Not found."}, status=404)
        if ip and _safely(is_banned, ip) and not _always_open(request) and not _signed_in(request):
            return JsonResponse(BLOCKED, status=403)
        response = self.get_response(request)
        if response.status_code == 429:
            _safely(strike, ip, THROTTLED_POINTS, "too many requests")
        return response
