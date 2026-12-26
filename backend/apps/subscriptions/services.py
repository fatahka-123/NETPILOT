"""Subscription lifecycle. Network changes are delegated to apps.network.provisioning."""
import logging
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.core.audit import audit
from apps.core.models import SystemSetting

from .models import Subscription, SubscriptionEvent

logger = logging.getLogger("netpilot.subscriptions")


def grace_hours(sub):
    pkg = getattr(sub.package, "internet", None)
    if pkg and pkg.grace_hours is not None:
        return pkg.grace_hours
    return int(SystemSetting.get("subscriptions.grace_hours", 0) or 0)


def log(sub, event, actor=None, **detail):
    SubscriptionEvent.objects.create(subscription=sub, event=event, actor=actor if getattr(actor, "pk", None) else None,
                                     detail={k: str(v) for k, v in detail.items()})


def _network(sub, action):
    """Run a provisioning action; network failure never loses the billing state — it's retried by Celery."""
    if sub.package.category != "internet" or not hasattr(sub.package, "internet"):
        return None
    from apps.core.exceptions import IntegrationError
    from apps.network import provisioning

    from django.conf import settings

    try:
        return getattr(provisioning, action)(sub)
    except Exception as exc:  # noqa: BLE001 - a router problem must never undo billing state
        retryable = getattr(exc, "retryable", True) if isinstance(exc, IntegrationError) else True
        logger.warning("provisioning %s failed for sub %s: %s — queued for retry", action, sub.pk, exc)
        log(sub, f"network_{action}_failed", error=str(exc)[:255], retryable=retryable)
        if retryable and not getattr(settings, "CELERY_TASK_ALWAYS_EAGER", False):
            from apps.network.tasks import provisioning_task

            transaction.on_commit(lambda: provisioning_task.apply_async((sub.pk, action), countdown=60))
        # Without a background worker, payments' activation is retried by the scheduler (payments.provisioning_state).
        return None


@transaction.atomic
def activate_or_extend(sub: Subscription, *, minutes=None, payment=None, actor=None, extra_days=0):
    """Called ONLY after a verified payment (or an authorised staff/credit action).

    New/expired subscriptions start now; active ones are extended from their current expiry.
    """
    sub = Subscription.objects.select_for_update().get(pk=sub.pk)
    now = timezone.now()
    minutes = minutes if minutes is not None else sub.package.service_minutes
    minutes += extra_days * 1440
    was_live = sub.status in ("active", "grace")
    base = sub.expires_at if (was_live and sub.expires_at and sub.expires_at > now) else now
    if sub.status == "grace" and sub.expires_at and sub.expires_at <= now:
        # The grace hours were used: the new period starts where the old one ended, so they are paid for, not free.
        base = sub.expires_at
    if not was_live:
        sub.starts_at = now
    sub.expires_at = base + timedelta(minutes=minutes)
    previous = sub.status
    had_fup = sub.fup_applied
    sub.status = "active"
    sub.grace_until = None
    sub.suspended_reason = ""
    sub.fup_applied = False
    sub.save()
    customer = sub.customer
    if customer.status != "active":
        customer.status = "active"
        customer.save(update_fields=["status"])
    log(sub, "extended" if was_live else "activated", actor, minutes=minutes, payment=getattr(payment, "pk", ""),
        expires_at=sub.expires_at)
    audit("subscription.activated" if not was_live else "subscription.extended", category="subscription", target=sub,
          actor=actor, metadata={"payment": getattr(payment, "pk", None), "expires_at": str(sub.expires_at)})
    if previous in ("suspended", "grace") and hasattr(sub, "pppoe"):
        transaction.on_commit(lambda: _network(sub, "restore"))
    elif not was_live or not hasattr(sub, "pppoe"):
        transaction.on_commit(lambda: _network(sub, "provision"))
    else:
        # Renewed while still running: RADIUS gets the new paid-until time straight away (no disconnect).
        transaction.on_commit(lambda: _network(sub, "refresh_paid_time"))
    if had_fup and hasattr(sub, "pppoe"):
        # A new period starts with the full package speed again (fair-usage slowdown lifted).
        transaction.on_commit(lambda: _network(sub, "change_profile"))
    from apps.notifications.services import notify

    notify(customer.user, "subscription_activated" if not was_live else "subscription_renewed",
           {"package": sub.package.name, "expires_at": timezone.localtime(sub.expires_at).strftime("%d %b %Y %H:%M")})
    from apps.rewards.services import award_for_renewal

    if payment is not None:
        award_for_renewal(customer, payment)
    return sub


@transaction.atomic
def suspend_subscription(sub, *, reason="", actor=None):
    sub.status = "suspended"
    sub.suspended_reason = reason[:255]
    sub.save(update_fields=["status", "suspended_reason", "updated_at"])
    log(sub, "suspended", actor, reason=reason)
    audit("subscription.suspend", category="subscription", target=sub, actor=actor, metadata={"reason": reason})
    transaction.on_commit(lambda: _network(sub, "suspend"))
    return sub


@transaction.atomic
def restore_subscription(sub, *, actor=None):
    if sub.expires_at and sub.expires_at <= timezone.now():
        from rest_framework.exceptions import ValidationError

        raise ValidationError("Subscription has expired — a renewal payment is required.")
    sub.status = "active"
    sub.suspended_reason = ""
    sub.save(update_fields=["status", "suspended_reason", "updated_at"])
    log(sub, "restored", actor)
    audit("subscription.restore", category="subscription", target=sub, actor=actor)
    transaction.on_commit(lambda: _network(sub, "restore"))
    return sub


def process_expirations():
    """Expiry policy: active → grace (if configured) → suspended/expired. Auto-renews from wallet credit first."""
    now = timezone.now()
    processed = {"grace": 0, "expired": 0, "auto_renewed": 0}
    for sub in Subscription.objects.filter(status="active", expires_at__lte=now).select_related("package", "customer__user"):
        if sub.cancelled_at:
            # The customer asked to leave: the plan simply ends, with no free grace hours.
            _expire(sub, final_status="cancelled")
            processed["expired"] += 1
            continue
        if sub.auto_renew and try_auto_renew(sub):
            processed["auto_renewed"] += 1
            continue
        hours = grace_hours(sub)
        if hours:
            sub.status = "grace"
            sub.grace_until = sub.expires_at + timedelta(hours=hours)
            sub.save(update_fields=["status", "grace_until", "updated_at"])
            log(sub, "grace_started", until=sub.grace_until)
            from apps.notifications.services import notify

            notify(sub.customer.user, "subscription_expired_grace", {"package": sub.package.name, "hours": hours})
            processed["grace"] += 1
        else:
            _expire(sub)
            processed["expired"] += 1
    for sub in Subscription.objects.filter(status="grace", grace_until__lte=now).select_related("package", "customer__user"):
        _expire(sub)
        processed["expired"] += 1
    from .models import ScheduledChange

    for change in ScheduledChange.objects.filter(status="scheduled", effective_at__lte=now).select_related("subscription"):
        try:
            # Fair either way: at renewal there's (almost) no paid time left; earlier, the remaining paid value is converted
            # to time on the new package — a faster plan never comes free.
            # Only a dearer plan converts the time left (it shrinks: a faster plan never comes free). A cheaper plan keeps
            # the time as it is: that time may already be the renewal paid at the cheaper price, and valuing it at the
            # dearer plan's price would stretch it (e.g. a 30-day cheap renewal turning into 45 days).
            sub_ = change.subscription
            dearer = _per_minute(change.new_package) > _per_minute(sub_.package)
            change_package(sub_, change.new_package, actor=change.requested_by, prorate=dearer)
            change.status = "applied"
        except Exception as exc:  # noqa: BLE001
            change.status = "failed"
            change.note = str(exc)[:255]
        change.save()
    return processed


NO_ACCESS = ("expired", "suspended", "cancelled")


def enforce_cutoffs(limit=200):
    """Every couple of minutes: make sure the network matches what NetPilot says, in both directions.

    1. Plans that ended (expired/suspended/cancelled) but whose login is still enabled — because the router or RADIUS
       couldn't be reached at the time — are blocked again and the live session disconnected.
    2. Running plans (active/grace) whose login is still blocked — e.g. a staff restore, auto-renewal or outage credit
       while the router was offline — are switched back on, so a paying customer is never left off.
    3. Running plans whose speed on the network differs from what they should have — package speed edited by staff,
       fair-usage slowdown applied or lifted while the router was offline — get the right speed sent again.
    """
    from apps.network import provisioning

    n = 0
    for sub in (Subscription.objects.filter(status__in=NO_ACCESS, pppoe__is_enabled=True)
                .select_related("package", "pppoe__router")[:limit]):
        if _network(sub, "suspend") is not None:
            n += 1
    for sub in (Subscription.objects.filter(status__in=("active", "grace"), pppoe__is_enabled=False,
                                            package__category="internet")
                .exclude(customer_routers__admin_enabled=False)  # an admin switched their router off on purpose
                .select_related("package", "pppoe__router")[:limit]):
        if _network(sub, "restore") is not None:
            log(sub, "network_reconnected_by_check")
            n += 1
    for sub in (Subscription.objects.filter(status__in=("active", "grace"), pppoe__is_enabled=True, package__category="internet")
                .select_related("package__internet", "pppoe__router")[:limit * 10]):
        pkg = getattr(sub.package, "internet", None)
        if not pkg:
            continue
        router = sub.pppoe.router
        if router is not None and router.provisioning_method == "radius" and provisioning.radius_paid_time_stale(sub):
            try:
                provisioning.refresh_paid_time(sub)
                log(sub, "network_paid_time_resent")
                n += 1
            except Exception as exc:  # noqa: BLE001 — RADIUS unreachable: next run tries again
                logger.info("paid-time re-send for sub %s waiting: %s", sub.pk, exc)
        from apps.ops.fup import speed_package

        spkg, sfup = speed_package(sub)
        if sub.pppoe.applied_rate == spkg.rate_limit(fup=sfup):
            continue
        try:
            provisioning.change_profile(sub)
            log(sub, "network_speed_resent", rate=spkg.rate_limit(fup=sfup))
            n += 1
        except Exception as exc:  # noqa: BLE001 — router offline: next run tries again
            logger.info("speed re-send for sub %s waiting: %s", sub.pk, exc)
    return n


@transaction.atomic
def _expire(sub, final_status="expired"):
    sub.status = final_status
    sub.save(update_fields=["status", "updated_at"])
    log(sub, "expired")
    audit("subscription.expired", category="subscription", target=sub)
    c = sub.customer
    if not c.subscriptions.filter(status__in=["active", "grace"]).exists():
        c.status = "expired"
        c.save(update_fields=["status"])
    transaction.on_commit(lambda: _network(sub, "suspend"))
    from apps.notifications.services import notify

    from apps.ops.extras import product_allowed, with_renew

    if product_allowed(sub):
        notify(c.user, "subscription_expired", with_renew(sub, {"package": sub.package.name, "name": c.user.first_name,
                                                               "price": sub.package.price, "account": c.account_number}))


def try_auto_renew(sub):
    """Renew from promotional/referral credit if the balance covers the full price."""
    from apps.payments.wallet import spend_credit, wallet_balance

    price = Decimal(sub.package.price)
    if wallet_balance(sub.customer) >= price > 0:
        # Both or neither: credit is never taken without the time being added.
        with transaction.atomic():
            spend_credit(sub.customer, price, f"Auto-renewal {sub.package.name}", reference=f"sub-{sub.pk}-{sub.expires_at:%Y%m%d%H%M}")
            activate_or_extend(sub)
            log(sub, "auto_renewed_from_credit", amount=price)
        return True
    return False


def send_renewal_reminders():
    """One reminder per window (e.g. 3 days, 1 day and 2 hours before expiry) — never repeated every hour.

    reminder_sent_for remembers which window was last sent for the current expiry date; renewing moves the expiry
    date, so the next period gets its own reminders."""
    from apps.notifications.services import notify

    windows = sorted({int(h) for h in (SystemSetting.get("subscriptions.reminder_hours", [72, 24, 2]) or [24]) if int(h) > 0})
    if not windows:
        return 0
    now = timezone.now()
    sent = 0
    qs = Subscription.objects.filter(status="active", expires_at__gt=now, expires_at__lte=now + timedelta(hours=windows[-1]),
                                     cancelled_at__isnull=True).select_related("customer__user", "package")
    for sub in qs:
        hours_left = (sub.expires_at - now).total_seconds() / 3600
        window = next(h for h in windows if hours_left <= h)  # the tightest window we're in
        marker = sub.expires_at - timedelta(hours=window)
        last = sub.reminder_sent_for
        if last and last >= marker:
            continue  # this window (or a tighter one) was already sent for this expiry date
        from apps.ops.extras import product_allowed, with_renew

        if product_allowed(sub):
            notify(sub.customer.user, "renewal_reminder", with_renew(sub, {
                "package": sub.package.name, "hours": max(1, round(hours_left)), "price": sub.package.price, "name": sub.customer.user.first_name,
                "expires_at": timezone.localtime(sub.expires_at).strftime("%d %b %H:%M")}))
        Subscription.objects.filter(pk=sub.pk).update(reminder_sent_for=marker)
        sent += 1
    return sent


@transaction.atomic
def change_package(sub, new_package, *, actor=None, prorate=True):
    """Upgrade/downgrade. Upgrades with proration convert remaining value to time on the new package."""
    from rest_framework.exceptions import ValidationError

    if new_package.category != sub.package.category:
        raise ValidationError("You can only switch between packages of the same type.")
    if not new_package.is_available(sub.customer.coverage_zone):
        raise ValidationError("This package isn't available in your area.")
    old = sub.package
    if prorate and sub.status == "active" and sub.expires_at and old.price and new_package.price:
        remaining = sub.remaining_seconds
        value = Decimal(remaining) / Decimal(old.service_minutes * 60 or 1) * Decimal(old.price)
        new_seconds = int(value / Decimal(new_package.price) * Decimal(new_package.service_minutes * 60))
        sub.expires_at = timezone.now() + timedelta(seconds=new_seconds)
    sub.package = new_package
    sub.fup_applied = False
    sub.save()
    log(sub, "package_changed", actor, old=old.code, new=new_package.code, expires_at=sub.expires_at)
    audit("subscription.package_change", category="subscription", target=sub, actor=actor,
          changes={"from": old.code, "to": new_package.code})
    if sub.status in ("active", "grace"):
        transaction.on_commit(lambda: _network(sub, "change_profile"))
    return sub


def apply_outage_credits(incident):
    """Service protection (§23.15): credit time for qualifying outages per published policy."""
    if incident.service_credit_applied or incident.is_planned or not incident.resolved_at:
        return 0
    from apps.ops.models import BulkChange

    if BulkChange.objects.filter(kind="makegood", filters__incident=incident.pk, undone_at__isnull=True).exists():
        return 0  # the owner already gave make-good days for this outage: never time twice
    from apps.ops.services import outage_already_paid

    if outage_already_paid(incident.started_at, incident.resolved_at, list(incident.affected_routers.values_list("id", flat=True)),
                           skip_incident=incident.pk):
        return 0  # a compensation run or another credit already paid this outage back
    policy = SystemSetting.get("subscriptions.outage_credit", {"min_hours": 4, "credit_ratio": 1.0}) or {}
    duration_h = (incident.resolved_at - incident.started_at).total_seconds() / 3600
    if duration_h < policy.get("min_hours", 4):
        return 0
    from apps.network.monitoring import affected_subscriptions

    subs = affected_subscriptions(routers=list(incident.affected_routers.all()), nodes=list(incident.affected_nodes.all()),
                                  zones=list(incident.affected_zones.all()))
    credit_minutes = int(duration_h * 60 * float(policy.get("credit_ratio", 1.0)))
    n = 0
    now = timezone.now()
    for sub in subs:
        new_expiry = sub.expires_at + timedelta(minutes=credit_minutes)
        fields = {"expires_at": new_expiry}
        if sub.status == "grace" and new_expiry > now:
            fields.update(status="active", grace_until=None)  # the credit covers them again: back to a normal plan
        Subscription.objects.filter(pk=sub.pk).update(**fields)
        log(sub, "outage_credit", incident=incident.reference, minutes=credit_minutes)
        n += 1
    incident.service_credit_applied = True
    incident.save(update_fields=["service_credit_applied"])
    audit("subscription.outage_credits", category="subscription", target=incident, metadata={"subscriptions": n,
                                                                                            "minutes": credit_minutes})
    return n


def check_fair_usage(sub):
    """Slows a customer to the fair-usage speed once they use up their limit (the plan's rule, a FUP profile or a
    custom limit set for them), and gives full speed back when a daily/7-day/30-day period starts afresh."""
    if not sub.starts_at or not getattr(sub.package, "internet", None):
        return False
    from apps.ops import fup as fupmod

    p = fupmod.policy(sub)
    if not p:
        if sub.fup_applied:  # the rule was removed: full speed again
            return _fup_set(sub, False, "fup_removed")
        return False
    used = fupmod.used_bytes(sub, fupmod.period_start(sub, p["period"]))
    if not sub.fup_applied and used >= p["limit"]:
        _fup_set(sub, True, "fup_applied", used_gb=round(used / 1e9, 2), rule=p["source"])
        from apps.notifications.services import notify

        notify(sub.customer.user, "fair_usage_applied", {"threshold": round(p["limit"] / 1e9, 2)})
        return True
    if sub.fup_applied and p["period"] != "billing" and used < p["limit"]:
        return _fup_set(sub, False, "fup_reset", rule=p["source"])  # a new day / 7 / 30 days: full speed again
    return False


def _fup_set(sub, on, event, **detail):
    sub.fup_applied = on
    sub.save(update_fields=["fup_applied"])
    from apps.network import provisioning

    if getattr(sub, "pppoe", None) is not None and sub.status in ("active", "grace"):
        provisioning.change_profile(sub, fup=on)
    log(sub, event, **detail)
    return True


def check_all_fair_usage(limit=2000):
    """Every 15 minutes: apply the fair-usage speed to anyone who passed their limit, and lift it when a new period
    starts (daily / 7-day / 30-day rules)."""
    from django.db.models import Q

    n = 0
    custom = Q(customer__fup_policy__mode__in=("profile", "custom"))
    qs = (Subscription.objects.filter(status="active").filter(
        Q(fup_applied=False, package__internet__fup_threshold_gb__gt=0) | custom | Q(fup_applied=True)
        | Q(package__internet__fup_profile__isnull=False))
        .select_related("package__internet", "customer__user").distinct()[:limit])
    for sub in qs:
        try:
            n += bool(check_fair_usage(sub))
        except Exception as exc:  # noqa: BLE001 — one router problem shouldn't stop the rest
            logger.warning("fair-usage check failed for sub %s: %s", sub.pk, exc)
    return n


@transaction.atomic
def take_back_paid_time(sub, pay):
    """A renewal was fully refunded: remove the time it added. If nothing is left, the plan ends and the line is cut."""
    sub = Subscription.objects.select_for_update().get(pk=sub.pk)
    minutes = (pay.product.service_minutes if pay.product_id else sub.package.service_minutes) + int(pay.extra_days or 0) * 1440
    now = timezone.now()
    if not sub.expires_at:
        return sub
    sub.expires_at = sub.expires_at - timedelta(minutes=minutes)
    sub.save(update_fields=["expires_at", "updated_at"])
    log(sub, "refund_time_removed", payment=pay.reference, minutes=minutes)
    if sub.expires_at <= now and sub.status in ("active", "grace"):
        _expire(sub)
    return sub


def booked_change(sub):
    """A package change booked for this plan's next renewal (e.g. a downgrade), if any."""
    from .models import ScheduledChange

    limit = (sub.expires_at or timezone.now()) + timedelta(minutes=1)
    return (ScheduledChange.objects.filter(subscription=sub, status="scheduled", effective_at__lte=limit)
            .select_related("new_package").order_by("-created_at").first())


def paid_for_change(change):
    """A renewal at this booked change's price has been paid (or is being paid): the booking is now part of what the
    customer bought, so it can't be dropped — otherwise "book the cheap plan, renew cheap, cancel the booking" keeps
    the dearer plan for the cheaper price."""
    from apps.payments.models import Payment

    return Payment.objects.filter(subscription=change.subscription_id, product=change.new_package_id,
                                  purpose__in=("renewal", "subscription"),
                                  status__in=("completed", "processing", "pending", "review"),
                                  created_at__gte=change.created_at).exists()


def _set_paid_package(sub, pay):
    """Make the plan the one this payment bought (a package switched while the payment was waiting doesn't count)."""
    if pay is not None and pay.product_id and pay.product_id != sub.package_id and pay.product.category == sub.package.category:
        change_package(sub, pay.product, prorate=False)
        log(sub, "package_set_to_paid_package", payment=pay.pk, package=pay.product.code)
        sub.refresh_from_db()
    return sub


def start_paid_plan(sub, pay):
    """Start a prepaid order (after payment, or when its installation is finished) on exactly the plan that was paid for."""
    _set_paid_package(sub, pay)
    return activate_or_extend(sub, payment=pay, extra_days=getattr(pay, "extra_days", 0) or 0)


def apply_renewal_payment(sub, pay):
    """A renewal/subscription payment arrived for a running or lapsed plan: give exactly what was paid for.

    If the package was switched after the payment started (e.g. renew the cheap plan, switch to an expensive one,
    then let the cheap payment complete), the customer gets the package they paid for, not the one switched to.
    A downgrade already booked for this renewal keeps its timing: the time is added now and the package switches
    at the booked date."""
    from .models import ScheduledChange

    paid = pay.product if pay.product_id and pay.product.category == sub.package.category else sub.package
    minutes = paid.service_minutes
    if paid.pk != sub.package_id:
        booked = ScheduledChange.objects.filter(subscription=sub, status="scheduled", new_package=paid).exists()
        if not booked:
            change_package(sub, paid, prorate=False)
            log(sub, "package_set_to_paid_package", payment=pay.pk, package=paid.code)
    return activate_or_extend(sub, minutes=minutes, payment=pay, extra_days=pay.extra_days)


# --------------------------------------------------------------------------------------------------------------
# Account-number (Paybill) payments and paid upgrades
# --------------------------------------------------------------------------------------------------------------
_HOME_ORDER = ["active", "grace", "suspended", "expired", "pending", "pending_installation"]
UNPAID_ORDER_HOURS = 24


def needs_installation(customer, product):
    """A first home-internet package for a customer who has never been installed needs a technician visit."""
    return (product.category == "internet" and customer.customer_type != "hotspot"
            and not customer.installation_requests.filter(status="completed").exists()
            and not customer.subscriptions.filter(starts_at__isnull=False).exists())


def confirm_paid_order(sub, payment):
    """Payment for an order was verified: now (and only now) it becomes the customer's service."""
    from apps.notifications.services import notify

    _set_paid_package(sub, payment)
    if needs_installation(sub.customer, sub.package):
        sub.status = "pending_installation"
        sub.save(update_fields=["status", "updated_at"])
        log(sub, "paid_order_awaiting_installation", payment=payment.pk)
        req = ensure_installation_request(sub)
        notify(sub.customer.user, "generic", {"title": "Payment received — let's get you installed",
                                              "body": f"Thank you! {sub.package.name} is paid and installation request "
                                                      f"{req.number} is open. Our team will call you to agree a date; you can "
                                                      "also confirm your address in the portal under Installation. Your "
                                                      "service time starts when it's installed."})
        return sub
    sub.status = "pending"
    sub.save(update_fields=["status", "updated_at"])
    return start_paid_plan(sub, payment)


def ensure_installation_request(sub):
    """A paid order that needs installing always has an installation request the field team can see and schedule —
    the customer doesn't have to remember to book it."""
    from apps.support.models import InstallationRequest
    from apps.support.services import submit_installation

    open_req = (InstallationRequest.objects.filter(customer=sub.customer)
                .exclude(status__in=("completed", "not_feasible", "cancelled")).order_by("-created_at").first())
    if open_req:
        if not open_req.subscription_id or not open_req.package_id:
            open_req.subscription, open_req.package = open_req.subscription or sub, open_req.package or sub.package
            open_req.save(update_fields=["subscription", "package"])
        return open_req
    loc = sub.customer.primary_location
    if loc is not None:
        req = submit_installation(sub.customer, loc, package=sub.package, notes="Paid order — schedule installation.")
        req.subscription = sub
        req.save(update_fields=["subscription"])
    else:
        from apps.notifications.services import notify_staff
        from apps.support.services import _seq

        req = InstallationRequest.objects.create(number=_seq(InstallationRequest, "IN"), customer=sub.customer,
                                                 package=sub.package, subscription=sub, status="submitted",
                                                 notes="Paid order — no address yet: call the customer to confirm it.")
        notify_staff("fieldops.manage", "generic", {"title": f"Paid installation {req.number} — needs an address",
                                                    "body": f"{sub.customer} paid for {sub.package.name}. Call "
                                                            f"{sub.customer.user.phone or 'them'} to confirm the address and date."})
    log(sub, "installation_request_opened", request=req.number)
    return req


def cancel_unpaid_orders(hours=UNPAID_ORDER_HOURS):
    """Orders with no successful payment after `hours` lapse (nothing was charged)."""
    from django.db.models import Exists, OuterRef

    from apps.payments.models import Payment

    open_pay = Payment.objects.filter(subscription=OuterRef("pk"), status__in=["processing", "pending", "completed", "review"])
    stale = Subscription.objects.filter(status="awaiting_payment", created_at__lt=timezone.now() - timedelta(hours=hours)) \
        .annotate(has_pay=Exists(open_pay)).filter(has_pay=False)
    n = 0
    for sub in stale:
        sub.status = "cancelled"
        sub.save(update_fields=["status", "updated_at"])
        log(sub, "unpaid_order_lapsed")
        n += 1
    return n


def home_subscription(customer):
    """The customer's home internet subscription that account-number payments renew (live ones first)."""
    from django.db.models import Case, IntegerField, Value, When

    rank = Case(*[When(status=s, then=Value(i)) for i, s in enumerate(_HOME_ORDER)], default=Value(99), output_field=IntegerField())
    return (customer.subscriptions.filter(package__category="internet", status__in=_HOME_ORDER)
            .select_related("package").annotate(_rank=rank).order_by("_rank", "-expires_at").first())


def apply_account_balance(customer, *, payment=None, max_periods=12):
    """Turn prepaid account balance (e.g. Paybill payments to the account number) into service time.

    Renews the home subscription one full period at a time while the balance covers the price, so a customer can pay
    exactly, pay in instalments (balance accumulates), or pay ahead (several periods). Leftover stays as balance.
    Returns the number of periods applied.
    """
    from apps.customers.models import Customer

    with transaction.atomic():
        customer = Customer.objects.select_for_update().get(pk=customer.pk)
        sub = home_subscription(customer)
        if not sub or sub.status == "pending_installation":
            return 0  # held until the installation is completed
        price = Decimal(sub.package.price)
        if price <= 0:
            return 0
        periods = min(int(Decimal(customer.account_balance) // price), max_periods)
        if periods <= 0:
            return 0
        customer.account_balance = Decimal(customer.account_balance) - price * periods
        customer.save(update_fields=["account_balance"])
        activate_or_extend(sub, payment=payment, minutes=sub.package.service_minutes * periods)
        log(sub, "renewed_from_account_balance", periods=periods, amount=str(price * periods),
            payment=getattr(payment, "pk", None), balance_left=str(customer.account_balance))
        return periods


def _price_label(pkg):
    per = {"hour": "an hour", "day": "a day", "week": "a week", "month": "a month", "quarter": "a quarter",
           "year": "a year"}.get(pkg.billing_period, "")
    return f"KES {Decimal(pkg.price):,.0f}" + (f" {per}" if per else "")


def audience_fits(pkg, customer):
    """Business and institution packages are for those customers; home-type packages (student, gaming…) for homes."""
    a = pkg.audience or "all"
    if a == "all":
        return True
    if a in ("business", "institutional"):
        return customer.customer_type == a
    return customer.customer_type in ("residential", "hotspot") and a in ("residential", "student", "gaming")


def _per_minute(pkg):
    return Decimal(pkg.price) / Decimal(pkg.service_minutes or 1)


def quote_package_change(sub, new_package):
    """Price a package change. Upgrades on a live subscription cost the difference for the time left (rounded UP to
    whole shillings, M-Pesa only takes whole amounts); the expiry date does not change. Downgrades are free and take
    effect at the next renewal. Changes on a non-live subscription simply switch the package before renewing."""
    import math

    from rest_framework.exceptions import ValidationError

    old = sub.package
    if new_package.pk == old.pk:
        raise ValidationError({"package": "You're already on this package."})
    if new_package.category != old.category:
        raise ValidationError({"package": "You can only switch between packages of the same type."})
    if not new_package.is_active or not new_package.is_available(sub.customer.coverage_zone) \
            or not audience_fits(new_package, sub.customer):
        raise ValidationError({"package": "This package isn't available in your area."})
    now = timezone.now()
    live = sub.status in ("active", "grace") and sub.expires_at and sub.expires_at > now
    remaining_min = Decimal((sub.expires_at - now).total_seconds() / 60) if live else Decimal(0)
    unused = (_per_minute(old) * remaining_min).quantize(Decimal("0.01"))
    new_cost = (_per_minute(new_package) * remaining_min).quantize(Decimal("0.01"))
    if new_package.billing_period == old.billing_period and new_package.billing_period not in ("once", ""):
        diff, period = (Decimal(new_package.price) - Decimal(old.price)).quantize(Decimal("1")), new_package.billing_period
    else:  # different billing periods (e.g. weekly vs monthly): compare what each costs over a 30-day month
        month = Decimal(30 * 24 * 60)
        diff, period = ((_per_minute(new_package) - _per_minute(old)) * month).quantize(Decimal("1")), "month"
    renew_on = timezone.localtime(sub.expires_at).strftime("%d %b %Y") if sub.expires_at else ""
    q = {"subscription": sub.pk, "current_package": {"id": old.pk, "name": old.name, "price": str(old.price),
                                                  "price_label": _price_label(old)},
         "new_package": {"id": new_package.pk, "name": new_package.name, "price": str(new_package.price),
                         "price_label": _price_label(new_package)},
         "days_remaining": round(float(remaining_min) / 1440, 2), "expires_at": sub.expires_at,
         "credit_for_unused_time": str(unused), "cost_of_new_package_for_remaining_time": str(new_cost),
         # Price difference every billing period: positive = pay more, negative = save.
         "price_difference": str(diff), "saving_per_period": str(max(Decimal(0), -diff)),
         "extra_per_period": str(max(Decimal(0), diff)), "period": period,
         "next_renewal_amount": str(new_package.price), "next_renewal_date": sub.expires_at if live else None}
    if not live:
        more = (f"KES {diff:,.0f} more than" if diff > 0 else f"KES {-diff:,.0f} less than" if diff < 0 else "the same as")
        q.update(kind="switch", amount_due="0", applies="now",
                 explanation=f"Your service isn't running, so we'll switch you to {new_package.name} now. Renew at "
                             f"KES {Decimal(new_package.price):,.0f} to start using it — {more} {old.name}.")
    elif new_cost > unused:
        due = max(1, math.ceil(new_cost - unused))
        q.update(kind="upgrade", amount_due=str(due), applies="after_payment",
                 explanation=f"You have {q['days_remaining']} days left on {old.name} (worth KES {unused}). The same time on "
                             f"{new_package.name} costs KES {new_cost}, so you top up the difference of KES {due} now. "
                             f"Your renewal date stays {renew_on}; after that you pay {_price_label(new_package)} "
                             f"(KES {diff:,.0f} more a {period}).")
    else:
        q.update(kind="downgrade", amount_due="0", applies="next_renewal",
                 explanation=f"Nothing to pay now. You keep {old.name} until {renew_on}, then renew on {new_package.name} "
                             f"at {_price_label(new_package)} instead of {_price_label(old)} — you save KES {-diff:,.0f} a {period}.")
    return q


def package_change_options(sub, customer_view=False):
    """Quotes for every package the customer could move to, cheapest first — what to top up or what they'd save."""
    from rest_framework.exceptions import ValidationError

    from apps.catalog.models import Product

    out = []
    qs = Product.objects.filter(is_active=True, category=sub.package.category).exclude(pk=sub.package_id)
    if customer_view:
        qs = qs.filter(self_purchase=True)  # "Client Can Purchase: No" plans are set up by staff only
    for p in qs.order_by("price"):
        try:
            out.append(quote_package_change(sub, p))
        except ValidationError:
            continue  # not available in this area
    return out


def apply_paid_upgrade(sub, new_package, payment):
    """Called from payment fulfilment once the upgrade difference is verified. Idempotent."""
    with transaction.atomic():
        sub = Subscription.objects.select_for_update().select_related("package", "customer").get(pk=sub.pk)
        if sub.package_id == new_package.pk:
            return sub  # already applied (duplicate delivery)
        live = sub.status in ("active", "grace") and sub.expires_at and sub.expires_at > timezone.now()
        if live:
            # Price it again now: the quote may be old (an upgrade started with an hour left, the plan renewed for a
            # month, then the small amount paid by Paybill). If the money no longer covers the time left, nothing
            # switches — the money waits as balance and the customer is told.
            try:
                due_now = Decimal(quote_package_change(sub, new_package).get("amount_due") or 0)
            except Exception:  # noqa: BLE001 — package no longer available here
                due_now = None
            if due_now is None or due_now > Decimal(payment.amount):
                customer = sub.customer
                customer.account_balance = Decimal(customer.account_balance) + Decimal(payment.amount)
                customer.save(update_fields=["account_balance"])
                log(sub, "upgrade_price_changed", payment=payment.pk, paid=str(payment.amount),
                    needed=str(due_now) if due_now is not None else "unavailable", to=new_package.code)
                audit("subscription.upgrade_refused_stale_price", category="payment", target=sub,
                      metadata={"payment": payment.pk, "paid": str(payment.amount), "needed": str(due_now)})
                from apps.notifications.services import notify

                notify(customer.user, "generic", {
                    "title": "Upgrade not applied yet",
                    "body": f"Your KES {Decimal(payment.amount):,.0f} arrived, but the upgrade to {new_package.name} now costs "
                            f"{'more' if due_now is not None else 'something different'} because your plan changed since you "
                            "started it. The money is saved on your account — open Change plan to finish the upgrade."},
                       channels=["in_app", "whatsapp", "push"])
                return sub
        change_package(sub, new_package, prorate=False)  # keeps the expiry date; pushes the new speed to the network
        log(sub, "upgrade_paid", payment=payment.pk, amount=str(payment.amount), to=new_package.code)
        if not live:
            # Service lapsed between quote and payment: keep the money as balance and use it towards the new package.
            customer = sub.customer
            customer.account_balance = Decimal(customer.account_balance) + Decimal(payment.amount)
            customer.save(update_fields=["account_balance"])
            transaction.on_commit(lambda: apply_account_balance(customer, payment=payment))
    from apps.notifications.services import notify

    notify(sub.customer.user, "package_changed", {"package": new_package.name,
                                                   "expires_at": timezone.localtime(sub.expires_at).strftime("%d %b %Y %H:%M") if sub.expires_at else ""})
    return sub
