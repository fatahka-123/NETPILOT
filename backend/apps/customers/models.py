from django.conf import settings
from django.db import models

from apps.core.models import Tenant, TimeStampedModel


class Customer(TimeStampedModel):
    TYPE_CHOICES = [("residential", "Residential"), ("business", "Business"), ("institutional", "School / Institution"),
                    ("hotspot", "Public hotspot")]
    STATUS_CHOICES = [("lead", "Lead"), ("pending_installation", "Pending installation"), ("active", "Active"),
                      ("suspended", "Suspended"), ("expired", "Expired"), ("closed", "Closed")]
    VERIFICATION_CHOICES = [("unverified", "Unverified"), ("pending", "Pending review"), ("verified", "Verified"),
                            ("rejected", "Rejected"), ("not_required", "Not required")]

    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, null=True, blank=True)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="customer")
    account_number = models.CharField(max_length=20, unique=True)
    customer_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default="residential", db_index=True)
    status = models.CharField(max_length=25, choices=STATUS_CHOICES, default="lead", db_index=True)
    verification_status = models.CharField(max_length=15, choices=VERIFICATION_CHOICES, default="unverified")
    business_name = models.CharField(max_length=150, blank=True)
    kra_pin = models.CharField("KRA PIN", max_length=20, blank=True)
    coverage_zone = models.ForeignKey("coverage.CoverageZone", on_delete=models.SET_NULL, null=True, blank=True)
    sales_agent = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="sales_customers")
    partner = models.ForeignKey("partners.Partner", on_delete=models.SET_NULL, null=True, blank=True, related_name="customers")
    account_balance = models.DecimalField(max_digits=12, decimal_places=2, default=0,
                                          help_text="Positive = credit, negative = amount owed")
    preferred_payment_method = models.CharField(max_length=20, default="mpesa")
    notes = models.TextField(blank=True)
    churn_risk = models.FloatField(null=True, blank=True)
    # Extra details an ISP wants to keep (ID number, ONU serial, contract number…): {"ID number": "…"}.
    attributes = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.account_number} — {self.business_name or self.user.get_full_name() or self.user.email}"

    @property
    def display_name(self):
        return self.business_name or self.user.get_full_name() or self.user.email

    @property
    def primary_location(self):
        # One lookup (none when the list prefetched the locations) instead of two per customer.
        locs = list(self.locations.all())
        return next((loc for loc in locs if loc.is_primary), locs[0] if locs else None)


class ServiceLocation(TimeStampedModel):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="locations")
    label = models.CharField(max_length=80, default="Home")
    address_line = models.CharField(max_length=255)
    estate = models.CharField(max_length=120, blank=True)
    town = models.CharField(max_length=80, blank=True)
    county = models.CharField(max_length=80, blank=True)
    landmark = models.CharField(max_length=255, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    gps_consent = models.BooleanField(default=False, help_text="Customer consented to GPS capture")
    coverage_zone = models.ForeignKey("coverage.CoverageZone", on_delete=models.SET_NULL, null=True, blank=True)
    access_point = models.ForeignKey("network.AccessPoint", on_delete=models.SET_NULL, null=True, blank=True)
    is_primary = models.BooleanField(default=True)

    def save(self, *args, **kwargs):
        if not self.gps_consent:
            self.latitude = self.longitude = None
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.label}: {self.address_line}"


class IdentityDocument(TimeStampedModel):
    DOC_CHOICES = [("national_id", "National ID"), ("passport", "Passport"), ("alien_id", "Alien ID"),
                   ("business_cert", "Business registration certificate"), ("kra_pin", "KRA PIN certificate")]
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="documents")
    document_type = models.CharField(max_length=20, choices=DOC_CHOICES)
    document_number_last4 = models.CharField(max_length=4, blank=True, help_text="Only the last 4 characters are stored")
    file = models.FileField(upload_to="kyc/%Y/%m/")
    status = models.CharField(max_length=15, choices=Customer.VERIFICATION_CHOICES, default="pending")
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_notes = models.CharField(max_length=255, blank=True)


class CustomerEquipment(TimeStampedModel):
    TYPE_CHOICES = [("router", "Router"), ("cpe", "CPE / outdoor unit"), ("ont", "ONT"), ("mesh", "Mesh node"),
                    ("camera", "Camera"), ("other", "Other")]
    OWNERSHIP_CHOICES = [("leased", "Leased"), ("sold", "Sold"), ("customer_owned", "Customer owned")]
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="equipment")
    location = models.ForeignKey(ServiceLocation, on_delete=models.SET_NULL, null=True, blank=True)
    equipment_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    make = models.CharField(max_length=60, blank=True)
    model = models.CharField(max_length=60, blank=True)
    serial_number = models.CharField(max_length=80, blank=True, db_index=True)
    mac_address = models.CharField(max_length=17, blank=True)
    ownership = models.CharField(max_length=20, choices=OWNERSHIP_CHOICES, default="leased")
    installed_at = models.DateField(null=True, blank=True)
    returned_at = models.DateField(null=True, blank=True)
    router = models.ForeignKey("network.Router", on_delete=models.SET_NULL, null=True, blank=True,
                               help_text="If this CPE is a managed MikroTik")

    def __str__(self):
        return f"{self.get_equipment_type_display()} {self.serial_number}"


class CustomerNote(TimeStampedModel):
    """Communication history: calls, visits, messages, internal notes."""

    KIND_CHOICES = [("note", "Internal note"), ("call", "Phone call"), ("visit", "Site visit"), ("sms", "SMS"),
                    ("email", "Email"), ("whatsapp", "WhatsApp")]
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="communications")
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default="note")
    body = models.TextField()
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
