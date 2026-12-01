from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class Subscription(TimeStampedModel):
    # awaiting_payment: a package the customer chose but hasn't paid for yet. It is an order, not their service:
    # nothing is scheduled or activated until Safaricom confirms the payment, and it lapses after 24 hours.
    STATUS_CHOICES = [("awaiting_payment", "Awaiting payment"), ("pending", "Pending activation"),
                      ("pending_installation", "Pending installation"),
                      ("active", "Active"), ("grace", "Grace period"), ("suspended", "Suspended"),
                      ("expired", "Expired"), ("cancelled", "Cancelled")]
    customer = models.ForeignKey("customers.Customer", on_delete=models.CASCADE, related_name="subscriptions")
    package = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="subscriptions")
    location = models.ForeignKey("customers.ServiceLocation", on_delete=models.SET_NULL, null=True, blank=True)
    router = models.ForeignKey("network.Router", on_delete=models.SET_NULL, null=True, blank=True)
    status = models.CharField(max_length=25, choices=STATUS_CHOICES, default="pending", db_index=True)
    starts_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    grace_until = models.DateTimeField(null=True, blank=True)
    auto_renew = models.BooleanField(default=True, help_text="Use wallet/credit balance automatically on expiry")
    is_trial = models.BooleanField(default=False)
    fup_applied = models.BooleanField(default=False)
    suspended_reason = models.CharField(max_length=255, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    reminder_sent_for = models.DateTimeField(null=True, blank=True, help_text="expires_at value the last reminder was sent for")
    bundle = models.ForeignKey("catalog.Bundle", on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "expires_at"])]

    def __str__(self):
        return f"{self.customer.account_number} · {self.package.name} · {self.status}"

    @property
    def pppoe_username(self):
        acct = getattr(self, "pppoe", None)
        return acct.username if acct else None

    @property
    def remaining_seconds(self):
        from django.utils import timezone

        if not self.expires_at:
            return 0
        return max(0, int((self.expires_at - timezone.now()).total_seconds()))


class SubscriptionEvent(models.Model):
    subscription = models.ForeignKey(Subscription, on_delete=models.CASCADE, related_name="events")
    event = models.CharField(max_length=40)
    detail = models.JSONField(default=dict, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]


class ScheduledChange(TimeStampedModel):
    STATUS_CHOICES = [("scheduled", "Scheduled"), ("applied", "Applied"), ("cancelled", "Cancelled"), ("failed", "Failed")]
    subscription = models.ForeignKey(Subscription, on_delete=models.CASCADE, related_name="scheduled_changes")
    new_package = models.ForeignKey("catalog.Product", on_delete=models.PROTECT)
    effective_at = models.DateTimeField(db_index=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="scheduled")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    note = models.CharField(max_length=255, blank=True)


class CancellationRequest(TimeStampedModel):
    STATUS_CHOICES = [("pending", "Pending"), ("retained", "Retained with offer"), ("approved", "Approved"),
                      ("withdrawn", "Withdrawn")]
    subscription = models.ForeignKey(Subscription, on_delete=models.CASCADE, related_name="cancellations")
    reason = models.CharField(max_length=60, choices=[("price", "Price"), ("speed", "Speed / quality"),
                                                      ("moving", "Moving house"), ("competitor", "Switching provider"),
                                                      ("support", "Customer service"), ("other", "Other")])
    details = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending")
    retention_offer = models.CharField(max_length=255, blank=True)
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    effective_at = models.DateTimeField(null=True, blank=True)
