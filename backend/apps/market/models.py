from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class Vendor(TimeStampedModel):
    TYPE_CHOICES = [("retailer", "Product seller"), ("professional", "Service professional"), ("digital", "Digital products"),
                    ("software", "Software / hosting provider")]
    STATUS_CHOICES = [("pending", "Pending verification"), ("verified", "Verified"), ("rejected", "Rejected"), ("suspended", "Suspended")]
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="vendor")
    business_name = models.CharField(max_length=150)
    slug = models.SlugField(unique=True)
    vendor_type = models.CharField(max_length=12, choices=TYPE_CHOICES, default="retailer")
    description = models.TextField(blank=True)
    logo = models.ImageField(upload_to="market/vendors/", blank=True)
    phone = models.CharField(max_length=15)
    email = models.EmailField()
    location = models.CharField(max_length=150, blank=True)
    kra_pin = models.CharField(max_length=20, blank=True)
    business_registration = models.CharField(max_length=60, blank=True)
    verification_documents = models.ManyToManyField("core.Attachment", blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending", db_index=True)
    plan = models.CharField(max_length=10, default="free", choices=[("free", "Free"), ("standard", "Standard"), ("premium", "Premium business profile")])
    plan_expires_at = models.DateTimeField(null=True, blank=True)
    commission_percent = models.DecimalField(max_digits=5, decimal_places=2, default=8)
    terms_accepted_at = models.DateTimeField(null=True, blank=True)
    payout_phone = models.CharField(max_length=15, blank=True)
    rating = models.FloatField(default=0)
    review_count = models.PositiveIntegerField(default=0)

    def __str__(self):
        return self.business_name


class MarketCategory(TimeStampedModel):
    name = models.CharField(max_length=100)
    slug = models.SlugField(unique=True)
    parent = models.ForeignKey("self", on_delete=models.CASCADE, null=True, blank=True, related_name="children")
    kind = models.CharField(max_length=10, default="product", choices=[("product", "Products"), ("service", "Services"), ("digital", "Digital")])
    commission_percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)

    def __str__(self):
        return self.name


class Listing(TimeStampedModel):
    TYPE_CHOICES = [("product", "Physical product"), ("service", "Service"), ("digital", "Digital product / subscription")]
    STATUS_CHOICES = [("draft", "Draft"), ("pending", "Pending review"), ("approved", "Approved"), ("rejected", "Rejected"),
                      ("archived", "Archived")]
    vendor = models.ForeignKey(Vendor, on_delete=models.CASCADE, related_name="listings")
    category = models.ForeignKey(MarketCategory, on_delete=models.PROTECT, related_name="listings")
    listing_type = models.CharField(max_length=10, choices=TYPE_CHOICES, default="product")
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True)
    sku = models.CharField(max_length=60, blank=True)
    description = models.TextField()
    specifications = models.JSONField(default=dict, blank=True)
    price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, help_text="Blank = request a quote")
    compare_at_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    stock = models.PositiveIntegerField(null=True, blank=True, help_text="Blank = not tracked (services)")
    images = models.JSONField(default=list, blank=True)
    service_area = models.CharField(max_length=150, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending", db_index=True)
    is_featured = models.BooleanField(default=False)
    featured_until = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=255, blank=True)
    rating = models.FloatField(default=0)
    review_count = models.PositiveIntegerField(default=0)
    warranty = models.CharField(max_length=120, blank=True)

    def __str__(self):
        return self.name


class Favorite(TimeStampedModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="market_favorites")
    listing = models.ForeignKey(Listing, on_delete=models.CASCADE)

    class Meta:
        unique_together = ("user", "listing")


class QuoteRequest(TimeStampedModel):
    STATUS_CHOICES = [("open", "Open"), ("quoted", "Quoted"), ("accepted", "Accepted"), ("declined", "Declined"), ("expired", "Expired")]
    buyer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="quote_requests")
    vendor = models.ForeignKey(Vendor, on_delete=models.CASCADE, related_name="quote_requests")
    listing = models.ForeignKey(Listing, on_delete=models.SET_NULL, null=True, blank=True)
    details = models.TextField()
    quantity = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="open")
    quoted_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    vendor_notes = models.TextField(blank=True)
    valid_until = models.DateField(null=True, blank=True)


class Inquiry(TimeStampedModel):
    buyer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="market_inquiries")
    vendor = models.ForeignKey(Vendor, on_delete=models.CASCADE, related_name="inquiries")
    listing = models.ForeignKey(Listing, on_delete=models.SET_NULL, null=True, blank=True)
    subject = models.CharField(max_length=200)


class InquiryMessage(TimeStampedModel):
    inquiry = models.ForeignKey(Inquiry, on_delete=models.CASCADE, related_name="messages")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    body = models.TextField()

    class Meta:
        ordering = ["created_at"]


class Order(TimeStampedModel):
    STATUS_CHOICES = [("pending_payment", "Pending payment"), ("paid", "Paid"), ("processing", "Processing"), ("shipped", "Shipped / dispatched"),
                      ("delivered", "Delivered / completed"), ("cancelled", "Cancelled"), ("refunded", "Refunded"), ("disputed", "Disputed")]
    number = models.CharField(max_length=20, unique=True)
    buyer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="market_orders")
    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT, related_name="orders")
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="pending_payment", db_index=True)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2)
    discount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=12, decimal_places=2)
    commission_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    promo_code = models.CharField(max_length=30, blank=True)
    delivery_address = models.CharField(max_length=255, blank=True)
    delivery_phone = models.CharField(max_length=15, blank=True)
    tracking_reference = models.CharField(max_length=80, blank=True)
    quote = models.ForeignKey(QuoteRequest, on_delete=models.SET_NULL, null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    payout_released = models.BooleanField(default=False, help_text="Vendor payout released after delivery confirmation")

    def __str__(self):
        return self.number


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    listing = models.ForeignKey(Listing, on_delete=models.PROTECT)
    name = models.CharField(max_length=200)
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    quantity = models.PositiveIntegerField(default=1)

    @property
    def line_total(self):
        return self.unit_price * self.quantity


class Review(TimeStampedModel):
    STATUS_CHOICES = [("pending", "Pending moderation"), ("published", "Published"), ("hidden", "Hidden")]
    listing = models.ForeignKey(Listing, on_delete=models.CASCADE, related_name="reviews", null=True, blank=True)
    vendor = models.ForeignKey(Vendor, on_delete=models.CASCADE, related_name="reviews")
    order = models.ForeignKey(Order, on_delete=models.SET_NULL, null=True, blank=True)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    rating = models.PositiveSmallIntegerField()
    title = models.CharField(max_length=150, blank=True)
    body = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending")
    is_verified_purchase = models.BooleanField(default=False)
    vendor_response = models.TextField(blank=True)


class Dispute(TimeStampedModel):
    STATUS_CHOICES = [("open", "Open"), ("vendor_response", "Awaiting vendor"), ("under_review", "Under review"),
                      ("resolved_buyer", "Resolved for buyer"), ("resolved_vendor", "Resolved for vendor"), ("closed", "Closed")]
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="disputes")
    raised_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    reason = models.CharField(max_length=30, choices=[("not_delivered", "Not delivered"), ("not_as_described", "Not as described"),
                                                       ("damaged", "Damaged"), ("service_quality", "Service quality"), ("other", "Other")])
    description = models.TextField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="open")
    resolution = models.TextField(blank=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")


class VendorPayout(TimeStampedModel):
    vendor = models.ForeignKey(Vendor, on_delete=models.CASCADE, related_name="payouts")
    orders = models.ManyToManyField(Order)
    gross = models.DecimalField(max_digits=12, decimal_places=2)
    commission = models.DecimalField(max_digits=12, decimal_places=2)
    net = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=10, default="pending", choices=[("pending", "Pending"), ("paid", "Paid")])
    reference = models.CharField(max_length=60, blank=True)


class Advertisement(TimeStampedModel):
    vendor = models.ForeignKey(Vendor, on_delete=models.CASCADE, related_name="ads")
    listing = models.ForeignKey(Listing, on_delete=models.CASCADE, null=True, blank=True)
    placement = models.CharField(max_length=20, default="homepage", choices=[("homepage", "Market homepage"), ("category", "Category page"),
                                                                              ("portal", "Customer portal banner")])
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    price = models.DecimalField(max_digits=10, decimal_places=2)
    is_approved = models.BooleanField(default=False)
    impressions = models.PositiveIntegerField(default=0)
    clicks = models.PositiveIntegerField(default=0)
