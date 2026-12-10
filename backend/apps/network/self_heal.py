"""The network fixes itself — for paying customers only.

Every 2 minutes, after the customer-router and access-point checks:

Customer router online but its internet is down
  1. ask the site router to drop and redo the customer's login (RADIUS still checks the plan is paid),
  2. still down → the router restarts itself at its next check-in,
  3. still down → technician job + a message to the customer.
Customer router stopped reporting (it can't take commands while it's off)
  1. drop its login on the site router (helps a stuck connection), 2. message the customer with simple steps
  (power, unplug 10 seconds), 3. still off after an hour → technician job.
Access point down
  1. restart it (controller or PoE power-cycle), at most twice, 10 minutes apart,
  2. still down → technician job + a message to the paying home customers it serves.
When it comes back, the case closes by itself and anyone told about the problem is told it's fixed.

What it never does: switch anyone's internet on. Restarts and messages only. A customer whose plan isn't paid and
running (or whose router an admin switched off) is left alone: no restarts, no messages, no jobs. Whether anyone can
get online is still decided by their payment, exactly as before. Big outages (the site router itself is down, or
many routers at one site lose internet together — e.g. Starlink) aren't "fixed" by restarting customers' routers.
"""
import logging
from datetime import datetime, timedelta

from django.db.models import Q
from django.utils import timezone

from apps.core.audit import audit

from . import mikrotik
from .models import AccessPoint, CustomerRouter, SelfHealCase

logger = logging.getLogger("netpilot.selfheal")

NO_INTERNET_AFTER = timedelta(minutes=4)      # online but no internet this long → first step
STEP_GAP = timedelta(minutes=6)               # time each step gets to work before the next
OFFLINE_TELL_AFTER = timedelta(minutes=20)    # router silent → message the customer
AP_RESTART_GAP = timedelta(minutes=10)
AP_MAX_RESTARTS = 2
SITE_OUTAGE_ROUTERS = 3                       # this many routers at one site without internet = site problem


def enabled():
    from apps.core.models import SystemSetting

    v = SystemSetting.get("selfheal.enabled", True)
    return v not in (False, 0, "0", "false", "off", None) if not isinstance(v, dict) else bool(v.get("on", True))


def job_after():
    from apps.core.models import SystemSetting

    try:
        return timedelta(minutes=max(15, int(SystemSetting.get("selfheal.job_after_minutes", 60) or 60)))
    except (TypeError, ValueError):
        return timedelta(minutes=60)


# ------------------------------------------------------------------------------------------------ paid-only guard
def paid_now(sub):
    """The plan is running right now AND there's a payment (or recorded authorisation) behind it."""
    from apps.core.operations import _paid_for

    from .cpe import switched_off

    if sub is None or sub.status not in ("active", "grace"):
        return False
    if sub.expires_at and sub.expires_at <= timezone.now():
        return False
    if switched_off(sub):
        return False
    return _paid_for(sub)


def _paying_users_of_ap(ap):
    from apps.subscriptions.models import Subscription

    users = []
    for sub in (Subscription.objects.filter(location__access_point=ap, status__in=("active", "grace"))
                .select_related("customer__user", "package")[:500]):
        if paid_now(sub) and sub.customer.user_id and sub.customer.user_id not in [u.pk for u in users]:
            users.append(sub.customer.user)
    return users


# ------------------------------------------------------------------------------------------------ helpers
def _step(case, action, result=""):
    now = timezone.now()
    case.steps = (case.steps or []) + [{"at": now.isoformat(), "action": action, "result": str(result)[:200]}]
    case.last_action_at = now
    case.save(update_fields=["steps", "last_action_at", "attempts", "updated_at"])
    target = case.customer_router or case.access_point
    audit("network.self_heal", category="network", target=target, metadata={"case": case.pk, "action": action,
                                                                            "result": str(result)[:200]})


def _tell(users, case, title, body):
    from apps.notifications.services import notify

    told = list(case.customers_notified or [])
    for u in users:
        if u is None or u.pk in told:
            continue
        try:
            notify(u, "generic", {"title": title, "body": body}, channels=["in_app", "sms", "push"])
            told.append(u.pk)
        except Exception:  # noqa: BLE001 — a message failing never stops the repair
            logger.exception("self-heal message to %s failed", u.pk)
    case.customers_notified = told
    case.save(update_fields=["customers_notified", "updated_at"])


def _tell_fixed(case, what):
    from apps.accounts.models import User
    from apps.notifications.services import notify

    for u in User.objects.filter(pk__in=case.customers_notified or []):
        try:
            notify(u, "generic", {"title": "Internet is back", "body": f"{what} is working again. Thanks for your patience."},
                   channels=["in_app", "sms", "push"])
        except Exception:  # noqa: BLE001
            logger.exception("self-heal 'fixed' message to %s failed", u.pk)


def _close(case, state, outcome):
    if not case.steps and not case.work_order_id:
        case.delete()  # a blip that cleared before NetPilot did anything: not worth a record
        return
    case.state, case.ended_at, case.outcome = state, timezone.now(), outcome[:200]
    case.save(update_fields=["state", "ended_at", "outcome", "updated_at"])
    if state in ("fixed", "resolved"):
        _tell_fixed(case, "Your internet" if case.customer_router_id else "Wi-Fi in your area")


def _job(case, title, description, customer=None, location=None, router=None, priority="high"):
    if case.work_order_id:
        return case.work_order
    from apps.support.services import create_work_order

    wo = create_work_order(work_type="repair", title=title[:200], customer=customer, location=location,
                           priority=priority, router=router,
                           description=description + "\n\nRaised automatically after NetPilot's own fixes didn't work:\n"
                           + "\n".join(f"- {timezone.localtime(datetime.fromisoformat(s['at'])):%H:%M} "
                                       f"{s['action']}{(': ' + s['result']) if s.get('result') else ''}"
                                       for s in case.steps or []))
    case.work_order, case.state = wo, "escalated"
    case.save(update_fields=["work_order", "state", "updated_at"])
    from apps.notifications.services import notify_staff

    notify_staff("fieldops.manage", "generic", {"title": f"New repair job {wo.number}", "body": title})
    return wo


def _kick_login(router):
    """Ask the site router to drop the customer's internet login so it reconnects (RADIUS re-checks payment)."""
    acct = getattr(router.subscription, "pppoe", None) if router.subscription_id else None
    if acct is None or acct.router is None:
        return "no site router on record"
    try:
        r = mikrotik.call(acct.router, "kick_active_session", acct.username)
        return "reconnect requested" if (r or {}).get("kicked", True) else "login wasn't connected"
    except Exception as exc:  # noqa: BLE001
        return f"site router not reachable ({str(exc)[:80]})"


def _open(kind, **target):
    case = SelfHealCase.objects.filter(kind=kind, state__in=("working", "escalated"), **target).first()
    return case or SelfHealCase.objects.create(kind=kind, **target)


# ------------------------------------------------------------------------------------------------ customer routers
def _site_outage_routers():
    """Site routers where many customer routers lost internet at once, or that are down themselves."""
    from collections import Counter

    now = timezone.now()
    online = Q(last_seen_at__gte=now - timedelta(seconds=CustomerRouter.ONLINE_WITHIN))
    counts = Counter(CustomerRouter.objects.filter(online, state="active", internet_up=False)
                     .values_list("subscription__pppoe__router_id", flat=True))
    return {rid for rid, n in counts.items() if rid and n >= SITE_OUTAGE_ROUTERS}


def heal_customer_routers():
    now = timezone.now()
    out = {"acted": 0, "fixed": 0, "jobs": 0, "skipped_unpaid": 0}
    outage_sites = _site_outage_routers()

    # Close cases that came good, or whose plan stopped being paid (never keep acting for them).
    for case in SelfHealCase.objects.filter(state__in=("working", "escalated"), customer_router__isnull=False).select_related(
            "customer_router__subscription"):
        r = case.customer_router
        if r.state != "active" or not r.admin_enabled or not paid_now(r.subscription):
            _close(case, "stopped", "Plan not paid/running, router switched off or retired: nothing more done")
            continue
        good = r.online and (case.kind == "router_offline" or r.internet_up is not False)
        if good:
            _close(case, "resolved" if case.state == "escalated" else "fixed",
                   f"Back after {case.steps[-1]['action'] if case.steps else 'coming back by itself'}")
            out["fixed"] += 1

    for r in (CustomerRouter.objects.filter(state="active", admin_enabled=True, subscription__status__in=("active", "grace"))
              .select_related("customer__user", "subscription__pppoe__router")[:2000]):
        if not paid_now(r.subscription):
            out["skipped_unpaid"] += 1
            continue
        site = getattr(getattr(r.subscription, "pppoe", None), "router", None)
        if r.online and r.internet_up is False:
            if site is not None and (site.pk in outage_sites or site.status == "offline"):
                continue  # whole site is down: restarting customers' routers won't help
            case = _open("router_no_internet", customer_router=r)
            age = now - case.created_at
            last = case.last_action_at
            if case.attempts == 0 and age >= NO_INTERNET_AFTER:
                case.attempts = 1
                _step(case, "Asked the site router to reconnect the customer's login", _kick_login(r))
                out["acted"] += 1
            elif case.attempts == 1 and last and now - last >= STEP_GAP:
                r.pending_restart = True
                r.save(update_fields=["pending_restart", "updated_at"])
                case.attempts = 2
                _step(case, "Told the router to restart itself", "it restarts within a minute")
                out["acted"] += 1
            elif case.attempts == 2 and last and now - last >= STEP_GAP and not case.work_order_id:
                case.attempts = 3
                _step(case, "Raised a technician job", "reconnect and restart didn't bring the internet back")
                _job(case, f"No internet at {r.customer} — router {r.serial_number}",
                     f"The customer's router is on and reporting, but has no internet. Login "
                     f"'{getattr(r.subscription.pppoe, 'username', '')}'. Check the cable/radio link to the site.",
                     customer=r.customer, location=r.subscription.location, router=site)
                _tell([r.customer.user], case, "We're fixing your internet",
                      "Your router is on but can't reach the internet. We tried fixing it remotely and have now sent "
                      "a technician. We'll let you know when it's back.")
                out["jobs"] += 1
        elif not r.online and r.last_seen_at:
            if site is not None and site.status == "offline":
                continue
            down_for = now - r.last_seen_at
            if down_for < timedelta(minutes=10):
                continue
            ap = getattr(r.subscription.location, "access_point", None) if r.subscription.location_id else None
            if ap is not None and ap.status == "offline":
                continue  # its access point is down: the access-point case handles (and messages) it
            case = _open("router_offline", customer_router=r)
            if case.attempts == 0:
                case.attempts = 1
                _step(case, "Asked the site router to drop the stuck login", _kick_login(r))
                out["acted"] += 1
            elif case.attempts == 1 and down_for >= OFFLINE_TELL_AFTER:
                case.attempts = 2
                _step(case, "Sent the customer simple steps", "power on / unplug for 10 seconds")
                _tell([r.customer.user], case, "Your NetPilot router is offline",
                      "We can't reach your router. Please check it's switched on; if its lights are on, unplug it "
                      "for 10 seconds and plug it back in. If it doesn't come back we'll send a technician.")
                out["acted"] += 1
            elif case.attempts == 2 and down_for >= job_after() and not case.work_order_id:
                case.attempts = 3
                _step(case, "Raised a technician job", f"router silent for {int(down_for.total_seconds() // 60)} minutes")
                _job(case, f"Router offline at {r.customer} — {r.serial_number}",
                     "The customer's router stopped reporting and didn't come back after the customer was asked to "
                     "check power. Check power, cabling and the router itself.",
                     customer=r.customer, location=r.subscription.location, router=site, priority="normal")
                out["jobs"] += 1
    return out


# ------------------------------------------------------------------------------------------------ access points
def heal_access_points():
    from .ap_monitor import DOWN_ALERT_AFTER, can_restart, restart

    now = timezone.now()
    out = {"restarted": 0, "fixed": 0, "jobs": 0}
    for case in SelfHealCase.objects.filter(state__in=("working", "escalated"), access_point__isnull=False).select_related("access_point"):
        ap = case.access_point
        if not ap.monitoring_enabled:
            _close(case, "stopped", "Monitoring switched off")
        elif ap.status == "online":
            _close(case, "resolved" if case.state == "escalated" else "fixed",
                   f"Back after {case.steps[-1]['action'] if case.steps else 'coming back by itself'}")
            out["fixed"] += 1

    for ap in (AccessPoint.objects.filter(monitoring_enabled=True, status="offline", offline_since__lt=now - DOWN_ALERT_AFTER)
               .select_related("router", "controller", "location")):
        if ap.router_id and ap.router.status == "offline":
            continue  # its router is down: nothing can reach the access point; the router alert covers it
        case = _open("ap_down", access_point=ap)
        how = can_restart(ap)
        last = case.last_action_at
        if how and case.attempts < AP_MAX_RESTARTS and (last is None or now - last >= AP_RESTART_GAP):
            case.attempts += 1
            try:
                restart(ap, None)
                result = f"restarted through the {'controller' if how == 'controller' else 'PoE port ' + ap.router_port}"
            except Exception as exc:  # noqa: BLE001
                result = f"restart failed: {str(exc)[:100]}"
            _step(case, f"Restart attempt {case.attempts}", result)
            out["restarted"] += 1
        elif not case.work_order_id and ((case.attempts >= AP_MAX_RESTARTS and last and now - last >= AP_RESTART_GAP)
                                         or (not how and now - ap.offline_since >= AP_RESTART_GAP + DOWN_ALERT_AFTER)):
            users = _paying_users_of_ap(ap)
            _step(case, "Raised a technician job",
                  "restarts didn't fix it" if how else "NetPilot can't restart this access point remotely")
            where = ap.location.name if ap.location_id else (ap.router.name if ap.router_id else "")
            _job(case, f"Access point down: {ap.name}" + (f" ({where})" if where else ""),
                 f"Access point {ap.name} ({ap.ip_address or ap.mac_address or 'no address'}) has been down since "
                 f"{timezone.localtime(ap.offline_since):%d %b %H:%M}. {len(users)} paying home customer(s) affected. "
                 "Check power, the cable/PoE injector and the unit.", router=ap.router, priority="urgent" if users else "high")
            _tell(users, case, "Internet outage in your area",
                  "The equipment serving your area is down. We tried restarting it remotely and have sent a technician. "
                  "We'll let you know as soon as it's back.")
            out["jobs"] += 1
    return out


def run():
    if not enabled():
        return {"enabled": False}
    out = {"enabled": True}
    for name, fn in (("routers", heal_customer_routers), ("access_points", heal_access_points)):
        try:
            out[name] = fn()
        except Exception:  # noqa: BLE001 — one half never stops the other
            logger.exception("self-heal %s failed", name)
    return out
