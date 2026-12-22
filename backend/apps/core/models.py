"""Shared base models and platform-wide records (audit, settings, integrations)."""
import uuid

from django.conf import settings
from django.db import models

from .crypto import decrypt_value, encrypt_value


class TimeStampedModel(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    # Demo records are seeded for demonstrations and are always labelled as such in the UI.
    is_demo = models.BooleanField(default=False, db_index=True)

    class Meta:
        abstract = True
        ordering = ["-created_at"]


class Tenant(TimeStampedModel):
    """An ISP operator. NetPilot runs single-tenant by default but every
    customer-facing record can be scoped to a tenant for white-label use."""

    name = models.CharField(max_length=150)
    slug = models.SlugField(unique=True)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.name


class CompanyProfile(TimeStampedModel):
    tenant = models.OneToOneField(Tenant, on_delete=models.CASCADE, null=True, blank=True)
    name = models.CharField(max_length=150, default="NetPilot")
    tagline = models.CharField(max_length=200, default="Intelligent Connectivity. Smarter Living.")
    logo = models.ImageField(upload_to="branding/", blank=True)
    primary_color = models.CharField(max_length=9, default="#0B1F4D")
    accent_color = models.CharField(max_length=9, default="#1E7BFF")
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=20, blank=True)
    address = models.TextField(blank=True)
    kra_pin = models.CharField("KRA PIN", max_length=20, blank=True)
    currency = models.CharField(max_length=3, default="KES")
    vat_rate = models.DecimalField(max_digits=5, decimal_places=2, default=16)
    prices_include_vat = models.BooleanField(default=True)
    excise_duty_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)

    def __str__(self):
        return self.name


class SystemSetting(TimeStampedModel):
    """Key/value settings grouped by category (subscription rules, security, backups…)."""

    CATEGORY_CHOICES = [
        (c, c.title())
        for c in ("general", "subscriptions", "security", "notifications", "backup", "network", "payments", "ai")
    ]
    category = models.CharField(max_length=30, choices=CATEGORY_CHOICES, default="general")
    key = models.CharField(max_length=100, unique=True)
    value = models.JSONField(default=dict, blank=True)
    description = models.CharField(max_length=255, blank=True)

    @classmethod
    def get(cls, key, default=None):
        obj = cls.objects.filter(key=key).first()
        return obj.value if obj else default

    def __str__(self):
        return self.key


class IntegrationConfig(TimeStampedModel):
    """Central integration layer: status, configuration and health for every external system."""

    KIND_CHOICES = [
        ("mikrotik", "MikroTik RouterOS"),
        ("starlink", "Starlink"),
        ("mpesa", "M-Pesa Daraja"),
        ("freeradius", "FreeRADIUS"),
        ("sms", "SMS gateway"),
        ("email", "Email provider"),
        ("whatsapp", "WhatsApp Business"),
        ("maps", "Mapping service"),
        ("storage", "Cloud/object storage"),
        ("ai", "AI provider"),
        ("cctv", "CCTV provider"),
        ("smarthome", "Smart home platform"),
        ("education", "Education provider"),
        ("entertainment", "Entertainment provider"),
        ("conferencing", "Live class conferencing"),
        ("dns_filter", "DNS filtering"),
        ("telegram", "Telegram bot"),
    ]
    MODE_CHOICES = [("disabled", "Disabled"), ("demo", "Demo (simulated)"), ("sandbox", "Sandbox"), ("live", "Live")]
    STATUS_CHOICES = [("unconfigured", "Not configured"), ("ok", "Connected"), ("degraded", "Degraded"), ("error", "Error")]

    kind = models.CharField(max_length=30, choices=KIND_CHOICES)
    name = models.CharField(max_length=100)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, null=True, blank=True, related_name="integrations",
                               help_text="ISP this configuration belongs to; empty = the platform default")
    mode = models.CharField(max_length=10, choices=MODE_CHOICES, default="demo")
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default="unconfigured")
    config = models.JSONField(default=dict, blank=True, help_text="Non-secret settings")
    _secrets = models.TextField(blank=True, db_column="secrets", help_text="Encrypted JSON")
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_error_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    setup_instructions = models.TextField(blank=True)

    class Meta:
        unique_together = ("kind", "name")
        ordering = ["kind", "name"]

    @property
    def secrets(self):
        import json

        return json.loads(decrypt_value(self._secrets)) if self._secrets else {}

    @secrets.setter
    def secrets(self, value):
        import json

        self._secrets = encrypt_value(json.dumps(value or {}))

    def __str__(self):
        return f"{self.get_kind_display()} — {self.name}"


class IntegrationLog(models.Model):
    integration = models.ForeignKey(IntegrationConfig, on_delete=models.CASCADE, related_name="logs", null=True)
    kind = models.CharField(max_length=30, db_index=True)
    action = models.CharField(max_length=100)
    success = models.BooleanField(default=True)
    mode = models.CharField(max_length=10, default="demo")
    request_summary = models.JSONField(default=dict, blank=True)
    response_summary = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True)
    duration_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]


class AuditLog(models.Model):
    """Immutable record of important actions across every module."""

    CATEGORY_CHOICES = [
        ("auth", "Authentication"),
        ("customer", "Customer"),
        ("subscription", "Subscription"),
        ("payment", "Payment / financial"),
        ("network", "Network change"),
        ("permission", "Permission change"),
        ("data_access", "Data access"),
        ("ai", "AI action"),
        ("settings", "Settings"),
        ("general", "General"),
    ]
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    actor_label = models.CharField(max_length=150, blank=True)
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, default="general", db_index=True)
    action = models.CharField(max_length=100, db_index=True)
    target_type = models.CharField(max_length=100, blank=True)
    target_id = models.CharField(max_length=64, blank=True)
    target_repr = models.CharField(max_length=255, blank=True)
    changes = models.JSONField(default=dict, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["target_type", "target_id"])]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValueError("Audit log entries are immutable")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Audit log entries are immutable")


class Announcement(TimeStampedModel):
    AUDIENCE_CHOICES = [("all", "Everyone"), ("customers", "Customers"), ("staff", "Staff"), ("business", "Business"), ("partners", "Partners")]
    title = models.CharField(max_length=200)
    body = models.TextField()
    audience = models.CharField(max_length=20, choices=AUDIENCE_CHOICES, default="all")
    is_published = models.BooleanField(default=False)
    publish_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)

    def __str__(self):
        return self.title


class DataRetentionPolicy(TimeStampedModel):
    data_type = models.CharField(max_length=60, unique=True)
    retention_days = models.PositiveIntegerField()
    legal_basis = models.CharField(max_length=255, blank=True)
    description = models.TextField(blank=True)

    def __str__(self):
        return f"{self.data_type}: {self.retention_days}d"


class PrivacyRequest(TimeStampedModel):
    """Kenya Data Protection Act, 2019 data-subject requests (access/export, correction, deletion)."""

    TYPE_CHOICES = [("export", "Data export"), ("deletion", "Deletion"), ("correction", "Correction"), ("objection", "Objection")]
    STATUS_CHOICES = [("pending", "Pending"), ("in_review", "In review"), ("completed", "Completed"), ("rejected", "Rejected")]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="privacy_requests")
    request_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    details = models.TextField(blank=True)
    resolution_notes = models.TextField(blank=True)
    export_file = models.FileField(upload_to="privacy_exports/", blank=True)
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    completed_at = models.DateTimeField(null=True, blank=True)


class Attachment(TimeStampedModel):
    """Validated file upload shared by tickets, work orders, listings etc."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    file = models.FileField(upload_to="attachments/%Y/%m/")
    original_name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100)
    size = models.PositiveIntegerField()
    purpose = models.CharField(max_length=50, blank=True)


class Testimonial(TimeStampedModel):
    """Customer testimonials shown on public sites. Only published with the customer's recorded consent —
    never fabricated (spec: no fake data presented as real)."""

    customer = models.ForeignKey("customers.Customer", on_delete=models.SET_NULL, null=True, blank=True)
    display_name = models.CharField(max_length=80)
    location = models.CharField(max_length=80, blank=True)
    quote = models.TextField(max_length=600)
    rating = models.PositiveSmallIntegerField(default=5)
    consent_recorded_at = models.DateTimeField(null=True, blank=True)
    is_published = models.BooleanField(default=False)


class SecurityAlert(models.Model):
    """Something the owner should know about: money moved by hand, free service given, access changed, or a likely
    attack. Raised automatically from the audit trail (see core.security_alerts); repeats are grouped."""

    SEVERITY_CHOICES = [("info", "For information"), ("warning", "Review"), ("critical", "Act now")]
    KIND_CHOICES = [("money", "Money & free service"), ("access", "Staff access & permissions"),
                    ("settings", "Payment & system settings"), ("attack", "Possible attack"), ("data", "Customer data"),
                    ("operations", "Operations & network")]
    severity = models.CharField(max_length=10, choices=SEVERITY_CHOICES, default="warning", db_index=True)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default="money", db_index=True)
    code = models.CharField(max_length=60, db_index=True)
    title = models.CharField(max_length=200)
    detail = models.TextField(blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    actor_label = models.CharField(max_length=150, blank=True)
    target_repr = models.CharField(max_length=255, blank=True)
    audit = models.ForeignKey(AuditLog, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    group_key = models.CharField(max_length=160, blank=True, db_index=True)
    count = models.PositiveIntegerField(default=1)
    last_seen_at = models.DateTimeField(auto_now_add=True, db_index=True)
    acknowledged_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                        related_name="+")
    acknowledged_at = models.DateTimeField(null=True, blank=True, db_index=True)
    note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-last_seen_at"]

    def __str__(self):
        return self.title


class InboxState(TimeStampedModel):
    """The owner's oversight inbox: what was done about a message or enquiry from anywhere in NetPilot.

    key is "<kind>:<id>" (e.g. "ticket:12"). An item marked handled reappears if something new arrives after that."""

    key = models.CharField(max_length=60, unique=True)
    handled_at = models.DateTimeField(null=True, blank=True)
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    note = models.TextField(blank=True)
    last_escalated_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.key


class FirewallBan(models.Model):
    """An internet address NetPilot's own firewall is blocking for a while (scanning for weak spots, repeated failed
    sign-ins, request floods) or that the owner blocked by hand. Signed-in users are never blocked by it."""

    ip_address = models.GenericIPAddressField(db_index=True)
    reason = models.CharField(max_length=200)
    expires_at = models.DateTimeField(db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")  # empty = automatic
    lifted_at = models.DateTimeField(null=True, blank=True)
    lifted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="+")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.ip_address} until {self.expires_at:%Y-%m-%d %H:%M}"
