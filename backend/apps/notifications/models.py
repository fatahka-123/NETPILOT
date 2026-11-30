from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel

CHANNEL_CHOICES = [("in_app", "In-app"), ("email", "Email"), ("sms", "SMS"), ("whatsapp", "WhatsApp"), ("push", "Push")]


class NotificationTemplate(TimeStampedModel):
    code = models.CharField(max_length=60, db_index=True)
    channel = models.CharField(max_length=10, choices=CHANNEL_CHOICES)
    language = models.CharField(max_length=5, default="en")
    subject = models.CharField(max_length=200, blank=True)
    body = models.TextField(help_text="Use {placeholders}, e.g. {name}, {package}, {expires_at}")
    whatsapp_template_name = models.CharField(max_length=100, blank=True, help_text="Approved WhatsApp template")
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = ("code", "channel", "language")

    def __str__(self):
        return f"{self.code}/{self.channel}/{self.language}"


class NotificationPreference(TimeStampedModel):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notification_prefs")
    email_enabled = models.BooleanField(default=True)
    sms_enabled = models.BooleanField(default=True)
    whatsapp_enabled = models.BooleanField(default=False)
    push_enabled = models.BooleanField(default=True)
    marketing_enabled = models.BooleanField(default=False)
    quiet_hours_start = models.TimeField(null=True, blank=True)
    quiet_hours_end = models.TimeField(null=True, blank=True)
    muted_categories = models.JSONField(default=list, blank=True)


class Notification(TimeStampedModel):
    """In-app notification centre entry."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    code = models.CharField(max_length=60)
    category = models.CharField(max_length=30, default="account")
    title = models.CharField(max_length=200)
    body = models.TextField()
    link = models.CharField(max_length=255, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)


class NotificationDelivery(TimeStampedModel):
    """One row per outbound message — doubles as the email / SMS / WhatsApp / push log."""

    STATUS_CHOICES = [("queued", "Queued"), ("sent", "Sent"), ("delivered", "Delivered"), ("failed", "Failed"),
                      ("simulated", "Simulated (demo)"), ("skipped", "Skipped (preferences)")]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    channel = models.CharField(max_length=10, choices=CHANNEL_CHOICES, db_index=True)
    code = models.CharField(max_length=60)
    destination = models.CharField(max_length=254)
    subject = models.CharField(max_length=200, blank=True)
    body = models.TextField()
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="queued", db_index=True)
    provider_message_id = models.CharField(max_length=120, blank=True)
    error = models.CharField(max_length=255, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    sent_at = models.DateTimeField(null=True, blank=True)


class PushSubscription(TimeStampedModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="push_subscriptions")
    endpoint = models.URLField(max_length=500, unique=True)
    p256dh = models.CharField(max_length=255)
    auth = models.CharField(max_length=255)
    user_agent = models.CharField(max_length=255, blank=True)


class Broadcast(TimeStampedModel):
    """Bulk message to a segment. Marketing broadcasts require approval before sending (spec §23.12)."""

    STATUS_CHOICES = [("draft", "Draft"), ("pending_approval", "Pending approval"), ("approved", "Approved"),
                      ("sending", "Sending"), ("sent", "Sent"), ("rejected", "Rejected")]
    SEGMENT_CHOICES = [("all_customers", "All customers"), ("active", "Active subscribers"), ("expired", "Expired"),
                       ("residential", "Residential"), ("business", "Business"), ("zone", "Coverage zone"),
                       ("expiring_soon", "Expiring in 3 days")]
    title = models.CharField(max_length=200)
    body = models.TextField()
    channels = models.JSONField(default=list)
    segment = models.CharField(max_length=20, choices=SEGMENT_CHOICES)
    zone = models.ForeignKey("coverage.CoverageZone", on_delete=models.SET_NULL, null=True, blank=True)
    is_marketing = models.BooleanField(default=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="draft")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    ai_generated = models.BooleanField(default=False)
    recipients = models.PositiveIntegerField(default=0)
    sent_at = models.DateTimeField(null=True, blank=True)
