import secrets

from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class HotspotLocation(TimeStampedModel):
    STATUS_CHOICES = [("online", "Online"), ("offline", "Offline"), ("maintenance", "Maintenance"), ("unknown", "Unknown")]
    VENUE_CHOICES = [("mall", "Shopping centre"), ("restaurant", "Restaurant / café"), ("campus", "Campus"), ("transport", "Transport hub"),
                     ("estate", "Residential estate"), ("public", "Public space"), ("event", "Event venue"), ("other", "Other")]
    name = models.CharField(max_length=120)
    slug = models.SlugField(unique=True)
    venue_type = models.CharField(max_length=12, choices=VENUE_CHOICES, default="other")
    partner = models.ForeignKey("partners.Partner", on_delete=models.SET_NULL, null=True, blank=True, related_name="hotspot_locations")
    router = models.ForeignKey("network.Router", on_delete=models.SET_NULL, null=True, blank=True)
    address = models.CharField(max_length=255)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="unknown")
    is_public = models.BooleanField(default=True, help_text="Listed in nearby-hotspot discovery")
    packages = models.ManyToManyField("catalog.Product", blank=True, limit_choices_to={"category": "hotspot"})
    # captive portal branding
    portal_title = models.CharField(max_length=120, default="NetPilot Wi-Fi")
    portal_welcome = models.CharField(max_length=255, blank=True)
    portal_logo = models.ImageField(upload_to="hotspot/", blank=True)
    portal_color = models.CharField(max_length=9, default="#1E7BFF")
    terms_url = models.URLField(blank=True)
    free_minutes = models.PositiveSmallIntegerField(default=0, help_text="Free guest access per phone per day (0 = off)")
    max_devices_per_voucher = models.PositiveSmallIntegerField(default=1)
    commission_percent = models.DecimalField(max_digits=5, decimal_places=2, default=20)
    login_url = models.CharField(max_length=255, blank=True, help_text="MikroTik hotspot login URL, e.g. http://10.5.50.1/login")
    help_phone = models.CharField(max_length=20, blank=True, help_text="Shown on the sign-in page: where to get help")
    help_note = models.CharField(max_length=255, blank=True)
    advert_text = models.CharField(max_length=255, blank=True, help_text="A short promotion shown on the sign-in page")
    social_links = models.JSONField(default=dict, blank=True, help_text='{"facebook": "...", "instagram": "...", "tiktok": "..."}')
    allow_device_pass = models.BooleanField(default=False, help_text="Offer TV / device passes on the sign-in page")
    allowed_free_devices = models.TextField(blank=True, help_text="MAC addresses allowed online without paying (the venue's "
                                            "own till, camera or access point), one per line. Anything else that gets free "
                                            "access on the router is flagged.")

    def __str__(self):
        return self.name


class VoucherBatch(TimeStampedModel):
    name = models.CharField(max_length=120)
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT)
    location = models.ForeignKey(HotspotLocation, on_delete=models.SET_NULL, null=True, blank=True)
    quantity = models.PositiveIntegerField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    valid_until = models.DateTimeField(null=True, blank=True)
    price_override = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    # Codes only work once released by the owner or finance (never by the person who made them), so nobody can
    # print free internet for themselves or friends.
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    agent = models.ForeignKey("ops.VoucherAgent", on_delete=models.SET_NULL, null=True, blank=True, related_name="batches")
    prefix = models.CharField(max_length=6, blank=True)
    printed_at = models.DateTimeField(null=True, blank=True)


class Voucher(TimeStampedModel):
    STATUS_CHOICES = [("available", "Available"), ("sold", "Sold / issued"), ("active", "In use"), ("expired", "Expired"),
                      ("revoked", "Revoked")]
    code = models.CharField(max_length=16, unique=True)
    password = models.CharField(max_length=16)
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT)
    batch = models.ForeignKey(VoucherBatch, on_delete=models.CASCADE, null=True, blank=True, related_name="vouchers")
    location = models.ForeignKey(HotspotLocation, on_delete=models.SET_NULL, null=True, blank=True, help_text="Blank = any location")
    applied_rate = models.CharField(max_length=64, blank=True, help_text="Speed last confirmed by the router/RADIUS")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="available", db_index=True)
    phone = models.CharField(max_length=15, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    first_used_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    valid_until = models.DateTimeField(null=True, blank=True, help_text="Must be first used before this")
    provisioned = models.BooleanField(default=False)

    @staticmethod
    def new_code():
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        return "".join(secrets.choice(alphabet) for _ in range(8))

    def __str__(self):
        return self.code


class HotspotPurchase(TimeStampedModel):
    STATUS_CHOICES = [("pending", "Awaiting payment"), ("paid", "Paid"), ("failed", "Failed"), ("refunded", "Refunded")]
    location = models.ForeignKey(HotspotLocation, on_delete=models.PROTECT, related_name="purchases")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT)
    phone = models.CharField(max_length=15)
    mac_address = models.CharField(max_length=17, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending")
    voucher = models.OneToOneField(Voucher, on_delete=models.SET_NULL, null=True, blank=True)
    amount = models.DecimalField(max_digits=8, decimal_places=2)
    # Secret handed only to the phone that started the purchase: everyone at a venue shares one internet address,
    # so the address alone must never be enough to read someone's Wi-Fi code.
    access_token = models.CharField(max_length=64, blank=True, db_index=True)


class HotspotSession(TimeStampedModel):
    STATUS_CHOICES = [("active", "Active"), ("expired", "Expired"), ("terminated", "Terminated")]
    voucher = models.ForeignKey(Voucher, on_delete=models.SET_NULL, null=True, blank=True, related_name="sessions")
    location = models.ForeignKey(HotspotLocation, on_delete=models.CASCADE, related_name="sessions")
    phone = models.CharField(max_length=15, blank=True)
    mac_address = models.CharField(max_length=17, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    started_at = models.DateTimeField()
    expires_at = models.DateTimeField(db_index=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    bytes_in = models.BigIntegerField(default=0)
    bytes_out = models.BigIntegerField(default=0)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="active", db_index=True)
    is_free_access = models.BooleanField(default=False)
    END_REASONS = [("time_up", "Time used up"), ("data_cap", "Data bundle used up"), ("staff", "Disconnected by staff"),
                   ("revoked", "Voucher revoked"),
                   ("refund", "Payment refunded"), ("", "")]
    end_reason = models.CharField(max_length=10, choices=END_REASONS, blank=True)
    ended_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    usage_synced_at = models.DateTimeField(null=True, blank=True)


class HotspotGuest(TimeStampedModel):
    """Phone-verified guest (OTP). Stores consent to terms & privacy notice."""

    phone = models.CharField(max_length=15, db_index=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    accepted_terms_at = models.DateTimeField(null=True, blank=True)
    marketing_consent = models.BooleanField(default=False)
    token = models.CharField(max_length=64, unique=True)
    last_location = models.ForeignKey(HotspotLocation, on_delete=models.SET_NULL, null=True, blank=True)
