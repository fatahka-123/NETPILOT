"""Internet activation after a payment, tracked separately from the money.

A verified payment is never undone by a router problem. After fulfilment NetPilot looks at what the network actually
did for that payment's subscription and records it on the payment:

  succeeded / simulated  router (or RADIUS) confirmed the change
  retrying               router unreachable — retried with growing gaps (1, 2, 5, 10, 30, 60 min…) by the scheduler
  failed                 can't be done automatically (e.g. no managed router for the customer) — admins are alerted
"""
import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)
BACKOFF_MINUTES = (1, 2, 5, 10, 30, 60, 120, 240)
INTERNET_PURPOSES = ("subscription", "renewal", "topup", "upgrade")


def _sub_for(pay):
    if pay.subscription_id:
        return pay.subscription
    if pay.purpose == "topup" and pay.customer_id:
        from apps.subscriptions.services import home_subscription

        return home_subscription(pay.customer)
    return None


def needs_network(pay):
    sub = _sub_for(pay)
    return bool(sub and sub.package.category == "internet" and hasattr(sub.package, "internet")
                and sub.status in ("active", "grace"))


def settle(payment_id):
    """Record the network outcome for a fulfilled payment (runs after the fulfilment transaction commits)."""
    from apps.network.models import ProvisioningJob

    from .models import Payment

    pay = Payment.objects.select_related("subscription__package", "customer").get(pk=payment_id)
    if pay.purpose not in INTERNET_PURPOSES or not pay.fulfilled_at:
        return pay
    sub = _sub_for(pay)
    if not needs_network(pay):
        if pay.provisioning_status in ("pending", "retrying"):
            Payment.objects.filter(pk=pay.pk).update(provisioning_status="")
        return pay
    since = pay.verified_at or pay.fulfilled_at
    window = since - timedelta(seconds=5)
    job = ProvisioningJob.objects.filter(subscription=sub, created_at__gte=window).order_by("-created_at").first()
    failure = sub.events.filter(event__startswith="network_", event__endswith="_failed", created_at__gte=window).first()
    if failure and (job is None or failure.created_at >= job.created_at):
        _record(pay, "retrying", failure.detail.get("error", "Router step failed")[:255],
                retryable=failure.detail.get("retryable", "True") != "False")
        return pay
    if job is None:
        # Service time was extended on a line that is already provisioned and enabled: nothing to push.
        status, error = "succeeded", ""
    elif job.status in ("succeeded", "simulated"):
        status, error = job.status, ""
    else:
        status, error = "retrying", (job.error or "Router did not confirm the change")[:255]
    _record(pay, status, error)
    return pay


def _record(pay, status, error, retryable=True):
    from .models import Payment

    attempts = pay.provisioning_attempts + (1 if status in ("retrying", "failed") else 0)
    next_at = None
    if status == "retrying":
        if not retryable or attempts > len(BACKOFF_MINUTES):
            status = "failed"
        else:
            next_at = timezone.now() + timedelta(minutes=BACKOFF_MINUTES[attempts - 1])
    Payment.objects.filter(pk=pay.pk).update(provisioning_status=status, provisioning_error=error,
                                             provisioning_attempts=attempts, provisioning_next_at=next_at)
    first_problem = status in ("retrying", "failed") and pay.provisioning_status not in ("retrying", "failed")
    if first_problem or (status == "failed" and pay.provisioning_status != "failed"):
        from apps.notifications.services import notify, notify_staff

        notify_staff("network.view", "provisioning_delayed", {
            "reference": pay.reference, "account_number": pay.customer.account_number if pay.customer else "",
            "error": error, "status": "needs attention" if status == "failed" else "retrying automatically"},
            channels=("in_app", "email"))
        if pay.customer and first_problem:
            notify(pay.customer.user, "provisioning_delayed_customer", {"reference": pay.reference})
    if status in ("succeeded", "simulated") and pay.provisioning_status in ("retrying", "failed") and pay.customer:
        from apps.notifications.services import notify

        notify(pay.customer.user, "subscription_activated", {"package": _sub_for(pay).package.name, "expires_at": ""})


def retry(pay, actor=None):
    """Run the network step again for one payment (scheduler or a staff 'Retry activation' button)."""
    from apps.core.audit import audit
    from apps.core.exceptions import IntegrationError
    from apps.network import provisioning

    sub = _sub_for(pay)
    if not needs_network(pay):
        _record(pay, "succeeded", "")
        return "succeeded"
    action = "change_profile" if pay.purpose == "upgrade" else "provision"
    try:
        job = getattr(provisioning, action)(sub)
        status, error, retryable = (job.status if job.status in ("succeeded", "simulated") else "retrying"), "", True
    except IntegrationError as exc:
        status, error, retryable = "retrying", str(exc)[:255], exc.retryable
    except Exception as exc:  # noqa: BLE001 - router libraries raise many kinds of errors; never lose the payment
        logger.exception("Provisioning retry crashed for payment %s", pay.pk)
        status, error, retryable = "retrying", f"{type(exc).__name__}: {exc}"[:255], True
    pay.refresh_from_db()
    _record(pay, status, error, retryable=retryable)
    audit("payment.provisioning_retry", category="network", target=pay, actor=actor,
          metadata={"status": status, "error": error})
    return status


def retry_due():
    """Scheduler entry point: retry every payment whose activation is due for another try."""
    from .models import Payment

    done = {}
    for pay in Payment.objects.filter(provisioning_status="retrying", provisioning_next_at__lte=timezone.now())[:50]:
        with transaction.atomic():
            done[pay.reference] = retry(pay)
    return done
