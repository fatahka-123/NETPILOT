"""Activation watch — runs every 15 minutes (each part has its own switch in Auto notifications):

1. Paid, not connected: a home plan started more than 6 hours ago and the customer hasn't come online since. The
   owner/office is told once per plan (usually an installation or customer-router problem).
2. Offline too long: a paying home customer who was online during this plan but hasn't been for 24 hours (setting)
   gets one "is everything OK?" WhatsApp, and a fault ticket opens for a technician (once per offline spell). Skipped
   while their router is down (that's an outage, see 3) or when NetPilot's own online check isn't up to date.
3. Outage compensation drafts: a router that was down 30 minutes or more gets a compensation prepared (its customers,
   the outage length) waiting for one-tap approval on Compensate users. Nothing is added until someone approves.
4. Automatic renew links: when a home plan ends, and again 3 days later if it still hasn't been renewed, the customer
   gets their one-tap renew link by WhatsApp (setting).
"""
import logging
import math
from datetime import timedelta

from django.db.models import Max, Q
from django.utils import timezone

from .extras import notify_settings, once, product_allowed

logger = logging.getLogger(__name__)

LIVE = ("active", "grace")
NEVER_LIST_AFTER = timedelta(hours=2)   # shown on the list
NEVER_ALERT_AFTER = timedelta(hours=6)  # owner told
OUTAGE_MIN_MINUTES = 30
OFFLINE_LOOKBACK = timedelta(days=7)    # only spells that started recently (never message someone gone for weeks)


def _presence_fresh(now=None):
    from .renewals import _presence_checked_at

    now = now or timezone.now()
    checked = _presence_checked_at()
    return bool(checked and checked >= now - timedelta(minutes=30))


def _live_home_plans():
    from apps.subscriptions.models import Subscription

    return (Subscription.objects.filter(package__category="internet", status__in=LIVE)
            .exclude(pppoe=None).select_related("customer__user", "package__internet", "pppoe__router", "router"))


def never_connected(after=NEVER_LIST_AFTER, now=None):
    """Plans that started at least `after` ago whose customer hasn't come online since (PPPoE logins NetPilot checks)."""
    from apps.network.models import UsageRecord

    now = now or timezone.now()
    subs = [s for s in _live_home_plans().filter(starts_at__lte=now - after)]
    if not subs:
        return []
    used = {r["subscription"]: r["t"] for r in UsageRecord.objects.filter(subscription__in=[s.pk for s in subs])
            .values("subscription").annotate(t=Max("period_end"))}
    out = []
    for s in subs:
        acct = s.pppoe
        seen = max([t for t in (acct.last_online_at, used.get(s.pk)) if t] or [None]) if acct else None
        if seen and s.starts_at and seen >= s.starts_at:
            continue
        out.append(s)
    return out


def _router_trouble(router, now):
    """The router is down, or came back less than 2 hours ago (customers are still reconnecting): not the customer."""
    from apps.network.models import NetworkAlert

    if router is None:
        return False
    if router.status != "online":
        return True
    return NetworkAlert.objects.filter(router=router, kind="router_offline").filter(
        Q(resolved_at__isnull=True) | Q(resolved_at__gte=now - timedelta(hours=2))).exists()


def _tell_office(title, body):
    from apps.core.alerts import notify_owner
    from apps.notifications.services import notify_staff

    try:
        notify_staff("customers.manage", "generic", {"title": title, "body": body}, channels=("in_app",))
    except Exception:  # noqa: BLE001
        logger.exception("office notice failed")
    notify_owner(title, body, priority="default", tags="satellite")


def alert_never_connected(now=None):
    now = now or timezone.now()
    new = [s for s in never_connected(NEVER_ALERT_AFTER, now)
           if not _router_trouble(s.pppoe.router or s.router, now) and once(f"never:{s.pk}:{s.starts_at:%Y%m%d%H%M}")]
    if new:
        names = ", ".join(s.customer.user.get_full_name() or str(s.customer) for s in new[:8]) + ("…" if len(new) > 8 else "")
        _tell_office(f"{len(new)} paid customer{'s' if len(new) > 1 else ''} not connected yet",
                     f"Paid but not online since their plan started: {names}. Usually the installation or the customer's "
                     f"router. See Activation → Paid, not connected.")
    return len(new)


def _send(user, channel, dest, code, body):
    from apps.notifications.models import NotificationDelivery
    from apps.notifications.services import deliver

    d = NotificationDelivery.objects.create(user=user, channel=channel, code=code, destination=dest,
                                            subject="NetPilot", body=body[:1000], status="queued")
    return deliver(d).status in ("sent", "simulated", "delivered")


def offline_too_long(cfg=None, now=None):
    """WhatsApp + fault ticket for paying customers offline longer than the setting (once per offline spell)."""
    from apps.support.models import Ticket
    from apps.support.services import open_ticket

    cfg = cfg or notify_settings()
    now = now or timezone.now()
    if not _presence_fresh(now):
        return {"skipped": "online check not up to date"}
    hours = cfg["offline_hours"]
    out = {"messaged": 0, "tickets": 0}
    qs = _live_home_plans().filter(pppoe__last_online_at__lt=now - timedelta(hours=hours),
                                   pppoe__last_online_at__gte=now - OFFLINE_LOOKBACK)
    for s in qs[:300]:
        acct, c = s.pppoe, s.customer
        if s.starts_at and acct.last_online_at < s.starts_at:
            continue  # never connected during this plan: that's list 1
        router = acct.router or s.router
        if _router_trouble(router, now):
            continue  # their router is down or just came back: an outage, not this customer
        if not product_allowed(s) or not once(f"offline:{s.pk}:{acct.last_online_at:%Y%m%d%H%M}"):
            continue
        name = c.user.first_name or c.display_name
        since = timezone.localtime(acct.last_online_at)
        if c.user.phone and cfg["channel"] != "none":
            body = (f"Hi {name}, this is NetPilot. Your internet hasn't been connected since {since:%a %d %b %H:%M}. "
                    "Is everything OK? If your router is switched off, switch it on. If it's on and still not working, "
                    "reply here and a technician will help.")
            if _send(c.user, "whatsapp", c.user.phone, "offline_check", body):
                out["messaged"] += 1
        if not Ticket.objects.filter(customer=c).exclude(status__in=("resolved", "closed")).exists():
            open_ticket(customer=c, subscription=s, category="no_internet", channel="system", notify_customer=False,
                        subject=f"Offline for over {hours} h: {c.display_name}",
                        description=(f"Automatic: {c.display_name} ({acct.username}) has a paid plan ({s.package.name}, ends "
                                     f"{timezone.localtime(s.expires_at):%d %b %H:%M}) but hasn't been online since "
                                     f"{since:%d %b %H:%M}. Router {router or '—'} is online, so it's likely the customer's "
                                     "router, power or cable. They were sent an 'is everything OK?' WhatsApp."))
            out["tickets"] += 1
    return out


def draft_outage_compensations(now=None):
    """A compensation waiting for approval for every router outage of 30+ minutes that has ended (last 2 days)."""
    from apps.network.models import NetworkAlert

    from . import services
    from .models import CompensationRun

    now = now or timezone.now()
    out = 0
    for a in (NetworkAlert.objects.filter(kind="router_offline", router__isnull=False, resolved_at__isnull=False,
                                          resolved_at__gte=now - timedelta(days=2)).select_related("router")[:100]):
        minutes = int((a.resolved_at - a.created_at).total_seconds() // 60)
        if minutes < OUTAGE_MIN_MINUTES or not once(f"outage-draft:{a.pk}"):
            continue
        start, end = timezone.localtime(a.created_at), timezone.localtime(a.resolved_at)
        run = CompensationRun.objects.create(
            outage_start=a.created_at, outage_end=a.resolved_at, router=a.router, service_type="all",
            minutes=min(4320, int(math.ceil(minutes / 5) * 5)), drafted_automatically=True, source_alert=a,
            reason=f"Router {a.router.name} was down {start:%d %b %H:%M}–{end:%H:%M} ({minutes} min), found automatically")
        services.preview_compensation(run)
        if not run.affected or services.already_compensated(run):  # nobody affected, or already done by hand
            run.delete()
            continue
        out += 1
        _tell_office(f"Compensation ready: {a.router.name} outage",
                     f"{a.router.name} was down {minutes} minutes ({start:%d %b %H:%M}–{end:%H:%M}). {len(run.affected)} customers "
                     f"would get {run.minutes} minutes back. Approve or dismiss it on Activation → Compensate users.")
    return out


def _renewed(s):
    from apps.subscriptions.models import Subscription

    return Subscription.objects.filter(customer_id=s.customer_id, package__category="internet").filter(
        Q(status__in=LIVE + ("pending", "awaiting_payment", "pending_installation")) | Q(created_at__gt=s.expires_at)).exclude(pk=s.pk).exists()


def auto_renew_links(cfg=None, now=None):
    """Renew link when a home plan ends, and again 3 days later if it still hasn't been renewed."""
    from apps.subscriptions.models import Subscription

    from .renewals import remind

    cfg = cfg or notify_settings()
    now = now or timezone.now()
    if cfg["channel"] == "none":
        return {"sent": 0}
    out = {"sent": 0, "failed": 0}
    window = timedelta(hours=6)
    for step, (lo, hi, kind) in {"0": (now - window, now, "expired"),
                                 "3": (now - timedelta(days=3) - window, now - timedelta(days=3), "winback")}.items():
        subs = (Subscription.objects.filter(package__category="internet", status="expired", expires_at__gt=lo, expires_at__lte=hi)
                .select_related("customer__user", "package__internet")[:300])
        for s in subs:
            if not product_allowed(s) or _renewed(s) or not once(f"renew{step}:{s.pk}:{s.expires_at:%Y%m%d%H%M}"):
                continue
            try:
                r = remind([s.pk], cfg["auto_renew_channel"], "", None, kind=kind)
                out["sent"] += r["sent"]
                out["failed"] += r["failed"]
            except Exception:  # noqa: BLE001 — one bad record never stops the rest
                logger.exception("automatic renew link failed for subscription %s", s.pk)
    return out


def _heavy(cfg, now):
    from .usage_insights import alert_heavy_users

    return alert_heavy_users(cfg, now)


def run():
    cfg = notify_settings()
    now = timezone.now()
    out = {}
    for key, on, fn in (("never_connected", cfg["watch_never_connected"], lambda: alert_never_connected(now)),
                        ("offline", cfg["watch_offline"], lambda: offline_too_long(cfg, now)),
                        ("outage_drafts", cfg["outage_drafts"], lambda: draft_outage_compensations(now)),
                        ("renew_links", cfg["auto_renew"], lambda: auto_renew_links(cfg, now)),
                        ("heavy_users", cfg["heavy_alert"], lambda: _heavy(cfg, now))):
        if not on:
            out[key] = "off"
            continue
        try:
            out[key] = fn()
        except Exception as exc:  # noqa: BLE001 — each part runs even if another fails
            logger.exception("activation watch: %s failed", key)
            out[key] = f"error: {exc}"[:200]
    return out
