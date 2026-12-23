"""Shared product catalog — every sellable service in NetPilot lives here."""
from decimal import Decimal

from django.db import models
from django.utils import timezone

from apps.core.models import Tenant, TimeStampedModel


class Product(TimeStampedModel):
    CATEGORY_CHOICES = [
        ("internet", "Internet package"), ("hotspot", "Hotspot voucher/package"), ("cloud", "Cloud storage plan"),
        ("academy", "Academy subscription"), ("business_service", "Business service"), ("security", "Security subscription"),
        ("marketplace_service", "Marketplace service"), ("smart_living", "Smart living package"),
        ("installation", "Installation fee"), ("equipment", "Equipment"), ("entertainment", "Entertainment partner plan"),
        ("vendor_plan", "Marketplace vendor plan"), ("community_ad", "Community advertising"),
    ]
    BILLING_CHOICES = [("one_time", "One-time"), ("recurring", "Recurring"), ("usage", "Usage-based"),
                       ("partner_billed", "Partner-billed")]
    PERIOD_CHOICES = [("hour", "Hourly"), ("day", "Daily"), ("week", "Weekly"), ("month", "Monthly"),
                      ("quarter", "Quarterly"), ("year", "Yearly"), ("once", "Once")]
    AUDIENCE_CHOICES = [("all", "Everyone"), ("residential", "Residential"), ("business", "Business"),
                        ("institutional", "Institutional"), ("student", "Student"), ("gaming", "Gaming")]

    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, null=True, blank=True)
    code = models.SlugField(max_length=60, unique=True)
    name = models.CharField(max_length=120)
    category = models.CharField(max_length=25, choices=CATEGORY_CHOICES, db_index=True)
    audience = models.CharField(max_length=20, choices=AUDIENCE_CHOICES, default="all")
    description = models.TextField(blank=True)
    features = models.JSONField(default=list, blank=True)
    billing_type = models.CharField(max_length=20, choices=BILLING_CHOICES, default="recurring")
    billing_period = models.CharField(max_length=10, choices=PERIOD_CHOICES, default="month")
    duration_minutes = models.PositiveIntegerField(default=0, help_text="Service time granted per purchase; 0 = derive from period")
    price = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=3, default="KES")
    setup_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    trial_days = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    is_public = models.BooleanField(default=True, help_text="Shown on public websites")
    # When a Wi-Fi package is offered on the sign-in page (e.g. night plans): blank = always.
    visible_from = models.TimeField(null=True, blank=True)
    visible_until = models.TimeField(null=True, blank=True)
    visible_days = models.CharField(max_length=7, blank=True, help_text="Days it's offered, 0=Mon … 6=Sun (blank = every day)")
    # Happy hour (Wi-Fi plans): a lower price at quiet times, set by the owner. Only new purchases made inside the
    # window pay it; plans already running are never touched. Off while happy_price is empty.
    happy_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    happy_from = models.TimeField(null=True, blank=True)
    happy_until = models.TimeField(null=True, blank=True)
    happy_days = models.CharField(max_length=7, blank=True, help_text="Days, 0=Mon … 6=Sun (blank = every day)")
    device_pass = models.BooleanField(default=False, help_text="TV / device pass: lets one device (smart TV, decoder) "
                                      "through the hotspot without the sign-in page until the time is up")
    is_featured = models.BooleanField(default=False, help_text="Popular: a ribbon on the sign-in page / price list")
    popular_label = models.CharField(max_length=30, blank=True, help_text='Ribbon text (blank = "Most popular")')
    self_purchase = models.BooleanField(default=True, help_text="Customers can buy it themselves (sign-in page, portal). "
                                        "Off = only staff, agents and vouchers can sell it")
    tv_combo = models.BooleanField(default=False, help_text="TV + phone combo: the buyer can add a TV (by its MAC) to "
                                   "the same payment; the phone and the TV end at the same time")
    sort_order = models.PositiveSmallIntegerField(default=100)
    available_zones = models.ManyToManyField("coverage.CoverageZone", blank=True, help_text="Empty = everywhere")
    available_from = models.DateTimeField(null=True, blank=True)
    available_until = models.DateTimeField(null=True, blank=True)
    partner = models.ForeignKey("partners.Partner", on_delete=models.SET_NULL, null=True, blank=True,
                                help_text="For partner-billed services")

    class Meta:
        ordering = ["category", "sort_order", "price"]

    def __str__(self):
        return f"{self.name} ({self.price} {self.currency}/{self.billing_period})"

    PERIOD_MINUTES = {"hour": 60, "day": 1440, "week": 10080, "month": 43200, "quarter": 129600, "year": 525600, "once": 0}

    @property
    def service_minutes(self):
        return self.duration_minutes or self.PERIOD_MINUTES.get(self.billing_period, 0)

    def is_available(self, zone=None, at=None):
        at = at or timezone.now()
        if not self.is_active:
            return False
        if self.available_from and at < self.available_from:
            return False
        if self.available_until and at > self.available_until:
            return False
        if zone is not None and self.pk and self.available_zones.exists():
            return self.available_zones.filter(pk=zone.pk).exists()
        return True


class InternetPackage(TimeStampedModel):
    SERVICE_CHOICES = [("pppoe", "PPPoE"), ("hotspot", "Hotspot"), ("static", "Static IP"), ("dhcp", "DHCP/IPoE")]
    product = models.OneToOneField(Product, on_delete=models.CASCADE, related_name="internet")
    service_type = models.CharField(max_length=10, choices=SERVICE_CHOICES, default="pppoe")
    download_mbps = models.DecimalField(max_digits=7, decimal_places=2)
    upload_mbps = models.DecimalField(max_digits=7, decimal_places=2)
    burst_download_mbps = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    burst_upload_mbps = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    data_cap_gb = models.PositiveIntegerField(null=True, blank=True, help_text="Hard cap; blank = unlimited")
    data_cap_mb = models.PositiveIntegerField(null=True, blank=True,
                                              help_text="Hotspot data bundle in MB (e.g. 500); blank = unlimited within the time")
    fup_threshold_gb = models.PositiveIntegerField(null=True, blank=True, help_text="Fair usage threshold")
    fup_download_mbps = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    fup_upload_mbps = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    max_devices = models.PositiveSmallIntegerField(null=True, blank=True)
    allowed_apps = models.JSONField(default=list, blank=True, help_text="App-only / social bundle: the apps this package "
                                    "can open (whatsapp, facebook, instagram, tiktok, youtube, x, telegram, snapchat, netflix). Blank = everything")
    mikrotik_profile = models.CharField(max_length=64, blank=True, help_text="PPP/hotspot profile name on routers")
    priority = models.PositiveSmallIntegerField(default=8, help_text="Queue priority 1 (highest)–8")
    is_trial = models.BooleanField(default=False)
    grace_hours = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Overrides global grace period")
    # Bandwidth plans (named speeds reused by many packages) and burst
    bandwidth_profile = models.ForeignKey("catalog.BandwidthProfile", on_delete=models.SET_NULL, null=True, blank=True,
                                          related_name="packages", help_text="Speeds come from this bandwidth plan")
    burst_threshold_download_mbps = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    burst_threshold_upload_mbps = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    burst_seconds = models.PositiveSmallIntegerField(null=True, blank=True)
    # Advanced bandwidth: everyone on the plan shares one pool equally (PCQ) under their own ceiling
    shared_pool = models.ForeignKey("catalog.SharedPool", on_delete=models.SET_NULL, null=True, blank=True, related_name="packages")
    # PPPoE / static plans: router address pools
    active_pool = models.CharField(max_length=64, blank=True, help_text="IP pool customers get while paid (PPPoE)")
    expired_pool = models.CharField(max_length=64, blank=True, help_text="IP pool for expired customers (they only see "
                                    "the payment page)")
    static_ip_range = models.CharField(max_length=64, blank=True, help_text="IP pool static customers are given addresses from")
    # Fast Hotspot plan form: the router the plan is on, RADIUS or router logins, plan type / limit type
    router = models.ForeignKey("network.Router", on_delete=models.SET_NULL, null=True, blank=True, related_name="plans",
                               help_text="Router this plan is on (blank = every router)")
    radius_plan = models.BooleanField(default=True, help_text="Logins checked by the RADIUS server (on routers set up "
                                      "for RADIUS). Off = the router's own hotspot/PPP users")
    limit_type = models.CharField(max_length=5, blank=True, choices=[("", "Unlimited"), ("time", "Time limit"),
                                                                     ("data", "Data limit"), ("both", "Both")])
    time_limit_minutes = models.PositiveIntegerField(null=True, blank=True, help_text="Online time allowed (uptime), "
                                                     "within the plan validity")
    # Social media bundle: when the data runs out, these apps keep working until the package time ends
    social_apps = models.JSONField(default=list, blank=True)
    fup_profile = models.ForeignKey("ops.FupProfile", on_delete=models.SET_NULL, null=True, blank=True, related_name="plans",
                                    help_text="Plans under FUP: this fair-usage rule applies to everyone on the plan")

    def cap_bytes(self):
        """Hard data limit in bytes, or None. MB cap (hotspot bundles) wins over the GB cap."""
        if self.data_cap_mb:
            return int(self.data_cap_mb) * 1024 * 1024
        if self.data_cap_gb:
            return int(self.data_cap_gb) * 1024 ** 3
        return None

    def rate_limit(self, fup=False):
        """MikroTik rate-limit string: rx/tx from the router's view = upload/download for the client.

        Full form: rate [burst-rate [burst-threshold [burst-time [priority]]]]; a 0/0 burst means no burst."""
        up = self.fup_upload_mbps if fup and self.fup_upload_mbps else self.upload_mbps
        down = self.fup_download_mbps if fup and self.fup_download_mbps else self.download_mbps
        base = f"{_m(up)}/{_m(down)}"
        burst = bool(self.burst_download_mbps and self.burst_upload_mbps and not fup)
        prio = self.priority if (self.priority and self.priority != 8 and priority_tiers_on()) else None
        thr = burst and self.burst_threshold_download_mbps and self.burst_threshold_upload_mbps
        if not burst and not prio:
            return base
        parts = [base, f"{_m(self.burst_upload_mbps)}/{_m(self.burst_download_mbps)}" if burst else "0/0"]
        if thr or self.burst_seconds or prio:
            parts.append(f"{_m(self.burst_threshold_upload_mbps)}/{_m(self.burst_threshold_download_mbps)}" if thr else "0/0")
            secs = self.burst_seconds if burst and self.burst_seconds else 0
            parts.append(f"{secs}/{secs}" if secs else "0/0")
        if prio:
            parts.append(str(prio))
        return " ".join(parts)

    @property
    def app_only(self):
        return bool(self.allowed_apps)

    @property
    def profile_name(self):
        return self.mikrotik_profile or f"np-{self.product.code}"[:64]

    def __str__(self):
        return f"{self.product.name}: {self.download_mbps}/{self.upload_mbps} Mbps"


def priority_tiers_on():
    """Quality of service → Priority tiers (on unless the owner switched it off)."""
    from apps.core.models import SystemSetting

    try:
        return (SystemSetting.get("plans.qos", {}) or {}).get("priority_tiers", True) is not False
    except Exception:  # noqa: BLE001 — before migrations
        return True


def _m(v):
    v = Decimal(v)
    return f"{int(v)}M" if v == int(v) else f"{int(v * 1000)}k"


class BandwidthProfile(TimeStampedModel):
    """A named speed (e.g. "5 Mbps home") reused by many plans: change it here and every plan using it follows."""

    name = models.CharField(max_length=60, unique=True)
    download_mbps = models.DecimalField(max_digits=7, decimal_places=2)
    upload_mbps = models.DecimalField(max_digits=7, decimal_places=2)
    burst = models.BooleanField(default=False)
    burst_download_mbps = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    burst_upload_mbps = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    threshold_download_mbps = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    threshold_upload_mbps = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    burst_seconds = models.PositiveSmallIntegerField(null=True, blank=True)
    priority = models.PositiveSmallIntegerField(null=True, blank=True, help_text="1 (highest) – 8")

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def apply_to(self, pkg):
        pkg.download_mbps, pkg.upload_mbps = self.download_mbps, self.upload_mbps
        on = self.burst
        pkg.burst_download_mbps = self.burst_download_mbps if on else None
        pkg.burst_upload_mbps = self.burst_upload_mbps if on else None
        pkg.burst_threshold_download_mbps = self.threshold_download_mbps if on else None
        pkg.burst_threshold_upload_mbps = self.threshold_upload_mbps if on else None
        pkg.burst_seconds = self.burst_seconds if on else None
        if self.priority:
            pkg.priority = self.priority


class SharedPool(TimeStampedModel):
    """Advanced bandwidth: one shared pipe the whole plan splits equally (PCQ) while each user keeps their ceiling."""

    name = models.CharField(max_length=60, unique=True)
    download_kbps = models.PositiveIntegerField()
    upload_kbps = models.PositiveIntegerField()
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def queue_name(self):
        from django.utils.text import slugify

        return f"np-pool-{slugify(self.name)}"[:60]


class Bundle(TimeStampedModel):
    code = models.SlugField(unique=True)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    products = models.ManyToManyField(Product, related_name="bundles")
    price = models.DecimalField(max_digits=10, decimal_places=2)
    billing_period = models.CharField(max_length=10, choices=Product.PERIOD_CHOICES, default="month")
    is_active = models.BooleanField(default=True)
    is_public = models.BooleanField(default=True)

    @property
    def savings(self):
        return sum(p.price for p in self.products.all()) - self.price

    def __str__(self):
        return self.name


class Promotion(TimeStampedModel):
    DISCOUNT_CHOICES = [("percent", "Percentage"), ("fixed", "Fixed amount"), ("extra_days", "Extra service days"),
                        ("free_upgrade", "Free upgrade")]
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    discount_type = models.CharField(max_length=15, choices=DISCOUNT_CHOICES)
    value = models.DecimalField(max_digits=10, decimal_places=2)
    products = models.ManyToManyField(Product, blank=True, help_text="Empty = all products")
    upgrade_to = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    max_redemptions = models.PositiveIntegerField(null=True, blank=True)
    per_customer_limit = models.PositiveSmallIntegerField(default=1)
    new_customers_only = models.BooleanField(default=False)
    redemptions = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.code} — {self.name}"

    def is_valid_now(self):
        now = timezone.now()
        return (self.is_active and self.starts_at <= now <= self.ends_at
                and (self.max_redemptions is None or self.redemptions < self.max_redemptions))

    def apply(self, price):
        price = Decimal(price)
        if self.discount_type == "percent":
            return max(Decimal(0), (price * (100 - self.value) / 100).quantize(Decimal("0.01")))
        if self.discount_type == "fixed":
            return max(Decimal(0), price - self.value)
        return price


class PromotionRedemption(TimeStampedModel):
    promotion = models.ForeignKey(Promotion, on_delete=models.PROTECT, related_name="uses")
    customer = models.ForeignKey("customers.Customer", on_delete=models.CASCADE)
    order_reference = models.CharField(max_length=64, blank=True)
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)



class PriceChange(TimeStampedModel):
    """Every change to a plan's price (by hand, in bulk or an undo): who, old, new, when. Undo puts the old price back
    — only when someone presses it. Customers' running plans are never changed by a price change."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="price_changes")
    field = models.CharField(max_length=12, default="price")
    old = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    new = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    by = models.ForeignKey("accounts.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    reason = models.CharField(max_length=120, blank=True)
    undone_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
