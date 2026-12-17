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
    allowed_free_sites = models.TextField(blank=True, help_text="Websites guests may open before paying besides NetPilot "
                                          "and M-Pesa (one per line). Anything else on the router's free list is removed.")
    trusted_links = models.TextField(blank=True, help_text="Router ports or bridges that may hand out addresses outside the "
                                     "hotspot: links to your other routers, staff or management networks (one per line).")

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
    code_format = models.CharField(max_length=8, default="upper", help_text="numbers / upper / lower / mixed")
    auto_rule = models.ForeignKey("hotspot.VoucherStockRule", on_delete=models.SET_NULL, null=True, blank=True, related_name="batches",
                                  help_text="Made automatically by this stock rule")


class Voucher(TimeStampedModel):
    STATUS_CHOICES = [("available", "Available"), ("sold", "Sold / issued"), ("active", "In use"), ("expired", "Expired"),
                      ("revoked", "Revoked")]
    fup_slowed = models.BooleanField(default=False, help_text="Hotspot FUP: running at the FUP plan's speed")
    social_only = models.BooleanField(default=False, help_text="Data used up on a social bundle: only the chosen apps "
                                      "work until the time ends")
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

    # Look-alike characters (0/O, 1/I/L) are left out so codes are easy to type and never mistaken.
    ALPHABETS = {"numbers": "23456789", "upper": "ABCDEFGHJKMNPQRSTUVWXYZ23456789",
                 "lower": "abcdefghjkmnpqrstuvwxyz23456789", "mixed": "ABCDEFGHJKMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789"}
    # Shortest code allowed per format so a code can't be guessed (≈ 10^12 combinations or more).
    MIN_LENGTH = {"numbers": 12, "upper": 8, "lower": 8, "mixed": 8}

    @staticmethod
    def new_code(fmt="upper", length=8):
        """A random code from the operating system's secure generator — no pattern, no sequence, nothing to guess
        from codes seen before."""
        alphabet = Voucher.ALPHABETS.get(fmt, Voucher.ALPHABETS["upper"])
        return "".join(secrets.choice(alphabet) for _ in range(length))

    def __str__(self):
        return self.code


class HotspotPurchase(TimeStampedModel):
    STATUS_CHOICES = [("pending", "Awaiting payment"), ("paid", "Paid"), ("failed", "Failed"), ("refunded", "Refunded")]
    location = models.ForeignKey(HotspotLocation, on_delete=models.PROTECT, related_name="purchases")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT)
    phone = models.CharField(max_length=15)
    tv_mac = models.CharField(max_length=17, blank=True, help_text="TV + phone combo: the TV connected with this purchase")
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


class VoucherStockRule(TimeStampedModel):
    """Keeps enough unused printed codes for a package (at a location) all the time: when codes are used, or unsold
    codes pass their sell-by date, new random codes are made automatically. How many to keep follows demand —
    the average sold per day over the last 7 days × the days of stock wanted — between a minimum and a maximum."""

    FORMATS = [("upper", "UPPERCASE"), ("numbers", "Numbers"), ("lower", "lowercase"), ("mixed", "RaNdoM")]
    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="voucher_stock_rules")
    location = models.ForeignKey(HotspotLocation, on_delete=models.CASCADE, null=True, blank=True, help_text="Blank = any location")
    min_stock = models.PositiveIntegerField(default=20, help_text="Never fewer unused codes than this")
    max_stock = models.PositiveIntegerField(default=500, help_text="Never more unused codes than this")
    cover_days = models.PositiveSmallIntegerField(default=3, help_text="Keep enough for this many days of sales (0 = just keep the minimum)")
    sell_by_days = models.PositiveSmallIntegerField(default=30, help_text="Unused codes older than this are retired and replaced")
    code_format = models.CharField(max_length=8, choices=FORMATS, default="upper")
    length = models.PositiveSmallIntegerField(default=10)
    prefix = models.CharField(max_length=6, blank=True)
    auto_release = models.BooleanField(default=False, help_text="Owner only: new codes work straight away. Otherwise finance releases each refill.")
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    last_run_at = models.DateTimeField(null=True, blank=True)
    last_result = models.JSONField(default=dict, blank=True)

    class Meta:
        unique_together = [("product", "location")]

    def __str__(self):
        return f"{self.product} @ {self.location or 'any location'}"


class HotspotTrial(TimeStampedModel):
    """Hotspot trial profile (free try-out): on one router, with the speed of an assigned plan, for a few minutes,
    once per device and per phone every <reset_days>. Off unless the owner switches it on."""

    name = models.CharField(max_length=80)
    router = models.ForeignKey("network.Router", on_delete=models.CASCADE, related_name="hotspot_trials")
    plan = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+")
    uptime_limit_minutes = models.PositiveSmallIntegerField(default=10)
    reset_days = models.PositiveSmallIntegerField(default=1)
    is_enabled = models.BooleanField(default=True)

    class Meta:
        ordering = ["router__name", "name"]

    def __str__(self):
        return self.name
