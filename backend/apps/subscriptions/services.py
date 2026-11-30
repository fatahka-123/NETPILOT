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
    return int(SystemSetting.get("subscriptions.grace_hours", 24) or 0)


def log(sub, event, actor=None, **detail):
    SubscriptionEvent.objects.create(subscription=sub, event=event, actor=actor if getattr(actor, "pk", None) else None,
                                     detail={k: str(v) for k, v in detail.items()})


def _network(sub, action):
    """Run a provisioning action; network failure never loses the billing state — it's retried by Celery."""
    if sub.package.category != "internet" or not hasattr(sub.package, "internet"):
        return None
    from apps.core.exceptions import IntegrationError
    from apps.network import provisioning

    try:
        return getattr(provisioning, action)(sub)
    except IntegrationError as exc:
        logger.warning("provisioning %s failed for sub %s: %s — queued for retry", action, sub.pk, exc)
        log(sub, f"network_{action}_failed", error=str(exc))
        if exc.retryable:
            from apps.network.tasks import provisioning_task

            transaction.on_commit(lambda: provisioning_task.apply_async((sub.pk, action), countdown=60))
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
    if not was_live:
        sub.starts_at = now
    sub.expires_at = base + timedelta(minutes=minutes)
    previous = sub.status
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
            change_package(change.subscription, change.new_package, actor=change.requested_by, prorate=False)
            change.status = "applied"
        except Exception as exc:  # noqa: BLE001
            change.status = "failed"
            change.note = str(exc)[:255]
        change.save()
    return processed


@transaction.atomic
def _expire(sub):
    sub.status = "expired"
    sub.save(update_fields=["status", "updated_at"])
    log(sub, "expired")
    audit("subscription.expired", category="subscription", target=sub)
    c = sub.customer
    if not c.subscriptions.filter(status__in=["active", "grace"]).exists():
        c.status = "expired"
        c.save(update_fields=["status"])
    transaction.on_commit(lambda: _network(sub, "suspend"))
    from apps.notifications.services import notify

    notify(c.user, "subscription_expired", {"package": sub.package.name})


def try_auto_renew(sub):
    """Renew from promotional/referral credit if the balance covers the full price."""
    from apps.payments.wallet import spend_credit, wallet_balance

    price = Decimal(sub.package.price)
    if wallet_balance(sub.customer) >= price > 0:
        spend_credit(sub.customer, price, f"Auto-renewal {sub.package.name}", reference=f"sub-{sub.pk}")
        activate_or_extend(sub)
        log(sub, "auto_renewed_from_credit", amount=price)
        return True
    return False


def send_renewal_reminders():
    from apps.notifications.services import notify

    hours_before = SystemSetting.get("subscriptions.reminder_hours", [72, 24, 2]) or [24]
    now = timezone.now()
    sent = 0
    for h in sorted(hours_before):
        window_end = now + timedelta(hours=h)
        qs = Subscription.objects.filter(status="active", expires_at__gt=now, expires_at__lte=window_end).select_related("customer__user", "package")
        for sub in qs:
            key = f"{sub.expires_at.isoformat()}:{h}"
            if sub.reminder_sent_for and str(sub.reminder_sent_for) == key[:25]:
                continue
            notify(sub.customer.user, "renewal_reminder", {"package": sub.package.name, "hours": h, "price": sub.package.price,
                                                           "expires_at": timezone.localtime(sub.expires_at).strftime("%d %b %H:%M")})
            Subscription.objects.filter(pk=sub.pk).update(reminder_sent_for=sub.expires_at - timedelta(hours=h))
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
    if sub.status == "active":
        transaction.on_commit(lambda: _network(sub, "change_profile"))
    return sub


def apply_outage_credits(incident):
    """Service protection (§23.15): credit time for qualifying outages per published policy."""
    if incident.service_credit_applied or incident.is_planned or not incident.resolved_at:
        return 0
    policy = SystemSetting.get("subscriptions.outage_credit", {"min_hours": 4, "credit_ratio": 1.0}) or {}
    duration_h = (incident.resolved_at - incident.started_at).total_seconds() / 3600
    if duration_h < policy.get("min_hours", 4):
        return 0
    from apps.network.monitoring import affected_subscriptions

    subs = affected_subscriptions(routers=list(incident.affected_routers.all()), nodes=list(incident.affected_nodes.all()),
                                  zones=list(incident.affected_zones.all()))
    credit_minutes = int(duration_h * 60 * float(policy.get("credit_ratio", 1.0)))
    n = 0
    for sub in subs:
        Subscription.objects.filter(pk=sub.pk).update(expires_at=sub.expires_at + timedelta(minutes=credit_minutes))
        log(sub, "outage_credit", incident=incident.reference, minutes=credit_minutes)
        n += 1
    incident.service_credit_applied = True
    incident.save(update_fields=["service_credit_applied"])
    audit("subscription.outage_credits", category="subscription", target=incident, metadata={"subscriptions": n,
                                                                                            "minutes": credit_minutes})
    return n


def check_fair_usage(sub):
    """Applies FUP speed when usage in the current period crosses the package threshold."""
    pkg = getattr(sub.package, "internet", None)
    if not pkg or not pkg.fup_threshold_gb or sub.fup_applied or not sub.starts_at:
        return False
    from django.db.models import Sum

    used = sub.usage.filter(period_start__gte=sub.starts_at).aggregate(b=Sum("bytes_in"))["b"] or 0
    if used / 1e9 >= pkg.fup_threshold_gb:
        sub.fup_applied = True
        sub.save(update_fields=["fup_applied"])
        from apps.network import provisioning

        provisioning.change_profile(sub, fup=True)
        log(sub, "fup_applied", used_gb=round(used / 1e9, 1))
        from apps.notifications.services import notify

        notify(sub.customer.user, "fair_usage_applied", {"threshold": pkg.fup_threshold_gb})
        return True
    return False
