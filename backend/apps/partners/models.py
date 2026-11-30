import secrets

from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class Partner(TimeStampedModel):
    TYPE_CHOICES = [("reseller", "Reseller"), ("referral", "Referral agent"), ("hotspot", "Hotspot venue partner"),
                    ("installer", "Installation partner"), ("content", "Content / service partner")]
    STATUS_CHOICES = [("pending", "Pending approval"), ("active", "Active"), ("suspended", "Suspended")]
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="partner", null=True, blank=True)
    partner_type = models.CharField(max_length=10, choices=TYPE_CHOICES, default="reseller")
    business_name = models.CharField(max_length=150)
    contact_name = models.CharField(max_length=120)
    phone = models.CharField(max_length=15)
    email = models.EmailField()
    kra_pin = models.CharField(max_length=20, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending")
    partner_code = models.CharField(max_length=12, unique=True)
    tier = models.ForeignKey("ResellerTier", on_delete=models.SET_NULL, null=True, blank=True)
    commission_percent = models.DecimalField(max_digits=5, decimal_places=2, default=10)
    recurring_commission_months = models.PositiveSmallIntegerField(default=12)
    payout_phone = models.CharField(max_length=15, blank=True)
    agreement_accepted_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    def save(self, *args, **kwargs):
        if not self.partner_code:
            self.partner_code = "P" + secrets.token_hex(4).upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.business_name


class ResellerTier(TimeStampedModel):
    name = models.CharField(max_length=60)
    min_active_customers = models.PositiveIntegerField(default=0)
    commission_percent = models.DecimalField(max_digits=5, decimal_places=2)
    benefits = models.JSONField(default=list, blank=True)


class Commission(TimeStampedModel):
    STATUS_CHOICES = [("pending", "Pending"), ("approved", "Approved"), ("paid", "Paid"), ("reversed", "Reversed")]
    partner = models.ForeignKey(Partner, on_delete=models.CASCADE, related_name="commissions")
    payment = models.ForeignKey("payments.Payment", on_delete=models.SET_NULL, null=True, blank=True)
    source = models.CharField(max_length=20, default="subscription")
    base_amount = models.DecimalField(max_digits=12, decimal_places=2)
    percent = models.DecimalField(max_digits=5, decimal_places=2)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending", db_index=True)
    settlement = models.ForeignKey("Settlement", on_delete=models.SET_NULL, null=True, blank=True, related_name="commissions")

    class Meta:
        unique_together = ("partner", "payment")


class Settlement(TimeStampedModel):
    STATUS_CHOICES = [("draft", "Draft"), ("approved", "Approved"), ("paid", "Paid")]
    partner = models.ForeignKey(Partner, on_delete=models.CASCADE, related_name="settlements")
    period_start = models.DateField()
    period_end = models.DateField()
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="draft")
    payout_reference = models.CharField(max_length=60, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)


class TrainingMaterial(TimeStampedModel):
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    file = models.FileField(upload_to="partner-training/", blank=True)
    video_url = models.URLField(blank=True)
    audience = models.CharField(max_length=10, choices=Partner.TYPE_CHOICES, blank=True, help_text="Blank = all partners")
    is_published = models.BooleanField(default=True)
