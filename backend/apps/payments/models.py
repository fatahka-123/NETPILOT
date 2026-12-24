import uuid

from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class Payment(TimeStampedModel):
    STATUS_CHOICES = [("pending", "Pending"), ("processing", "Awaiting customer"), ("completed", "Completed"),
                      ("failed", "Failed"), ("cancelled", "Cancelled by customer"), ("timeout", "Timed out"),
                      ("refunded", "Refunded"), ("partially_refunded", "Partially refunded"), ("unmatched", "Unmatched C2B"), ("review", "Reconciliation required")]
    METHOD_CHOICES = [("mpesa_stk", "M-Pesa STK Push"), ("mpesa_c2b", "M-Pesa Paybill/Till"), ("wallet", "NetPilot credit"),
                      ("cash", "Cash (recorded by staff)"), ("bank", "Bank transfer")]
    PURPOSE_CHOICES = [("subscription", "New subscription"), ("renewal", "Renewal"), ("hotspot", "Hotspot access"),
                       ("installation", "Installation fee"), ("invoice", "Invoice"), ("marketplace", "Marketplace order"),
                       ("academy", "Academy"), ("cloud", "Cloud storage"), ("security", "Security service"),
                       ("topup", "Account top-up"), ("upgrade", "Package upgrade"), ("other", "Other")]

    customer = models.ForeignKey("customers.Customer", on_delete=models.PROTECT, null=True, blank=True, related_name="payments")
    purpose = models.CharField(max_length=15, choices=PURPOSE_CHOICES, default="subscription")
    subscription = models.ForeignKey("subscriptions.Subscription", on_delete=models.SET_NULL, null=True, blank=True, related_name="payments")
    product = models.ForeignKey("catalog.Product", on_delete=models.SET_NULL, null=True, blank=True)
    invoice = models.ForeignKey("Invoice", on_delete=models.SET_NULL, null=True, blank=True, related_name="payments")
    hotspot_purchase = models.ForeignKey("hotspot.HotspotPurchase", on_delete=models.SET_NULL, null=True, blank=True, related_name="payments")
    market_order = models.ForeignKey("market.Order", on_delete=models.SET_NULL, null=True, blank=True, related_name="payments")
    method = models.CharField(max_length=10, choices=METHOD_CHOICES, default="mpesa_stk")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending", db_index=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    gross_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, help_text="Before discount")
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    promo_code = models.CharField(max_length=30, blank=True)
    extra_days = models.PositiveSmallIntegerField(default=0)
    currency = models.CharField(max_length=3, default="KES")
    phone = models.CharField(max_length=15, blank=True, db_index=True)
    reference = models.CharField(max_length=20, unique=True, help_text="Our reference / M-Pesa AccountReference")
    idempotency_key = models.CharField(max_length=64, unique=True, default=uuid.uuid4)
    merchant_request_id = models.CharField(max_length=64, blank=True)
    checkout_request_id = models.CharField(max_length=64, blank=True, null=True, unique=True)
    mpesa_receipt = models.CharField(max_length=20, blank=True, null=True, unique=True)
    result_code = models.CharField(max_length=10, blank=True)
    result_description = models.CharField(max_length=255, blank=True)
    payer_name = models.CharField(max_length=120, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    verification_method = models.CharField(max_length=30, blank=True, help_text="callback, stk_query, staff_recorded")
    fulfilled_at = models.DateTimeField(null=True, blank=True)
    fulfilment_error = models.CharField(max_length=255, blank=True)
    initiated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    refunded_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    # Which Daraja environment handled this payment, so later checks always use the same environment's keys.
    environment = models.CharField(max_length=8, blank=True, choices=[("demo", "Demo"), ("sandbox", "Sandbox"),
                                                                     ("live", "Live")], db_index=True)
    payer_phone = models.CharField(max_length=15, blank=True, help_text="Phone M-Pesa reports as the payer")
    paid_at = models.DateTimeField(null=True, blank=True, help_text="M-Pesa transaction time")
    # Internet activation is tracked separately from the money: a paid payment can still be waiting on a router.
    PROVISIONING_CHOICES = [("", "Not applicable"), ("pending", "Pending"), ("succeeded", "Activated"),
                            ("simulated", "Activated (demo)"), ("retrying", "Retrying"), ("failed", "Needs attention")]
    provisioning_status = models.CharField(max_length=10, blank=True, choices=PROVISIONING_CHOICES, db_index=True)
    provisioning_attempts = models.PositiveSmallIntegerField(default=0)
    provisioning_next_at = models.DateTimeField(null=True, blank=True)
    provisioning_error = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "created_at"]), models.Index(fields=["purpose", "status"])]

    def __str__(self):
        return f"{self.reference} {self.amount} {self.status}"


class PaymentCallback(models.Model):
    """Raw record of every callback received — kept for audit and replay protection."""

    KIND_CHOICES = [("stk", "STK callback"), ("c2b_validation", "C2B validation"), ("c2b_confirmation", "C2B confirmation"),
                    ("reversal", "Reversal result"), ("demo", "Demo simulation")]
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    payload = models.JSONField()
    source_ip = models.GenericIPAddressField(null=True, blank=True)
    token_valid = models.BooleanField(default=False)
    ip_allowed = models.BooleanField(default=True)
    payment = models.ForeignKey(Payment, on_delete=models.SET_NULL, null=True, blank=True, related_name="callbacks")
    is_duplicate = models.BooleanField(default=False)
    processed = models.BooleanField(default=False)
    processing_error = models.CharField(max_length=255, blank=True)
    payload_hash = models.CharField(max_length=64, blank=True, db_index=True, help_text="SHA-256 of the body, for replays")
    received_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-received_at"]


class Invoice(TimeStampedModel):
    STATUS_CHOICES = [("draft", "Draft"), ("issued", "Issued"), ("partially_paid", "Partially paid"), ("paid", "Paid"),
                      ("overdue", "Overdue"), ("void", "Void")]
    number = models.CharField(max_length=20, unique=True)
    customer = models.ForeignKey("customers.Customer", on_delete=models.PROTECT, related_name="invoices")
    business_account = models.ForeignKey("business.BusinessAccount", on_delete=models.SET_NULL, null=True, blank=True)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default="draft", db_index=True)
    issue_date = models.DateField()
    due_date = models.DateField()
    last_reminded_at = models.DateTimeField(null=True, blank=True)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    tax_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    amount_paid = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    currency = models.CharField(max_length=3, default="KES")
    notes = models.TextField(blank=True)
    is_recurring = models.BooleanField(default=False)
    recurrence = models.CharField(max_length=10, blank=True, choices=[("month", "Monthly"), ("quarter", "Quarterly"), ("year", "Yearly")])
    next_issue_date = models.DateField(null=True, blank=True)

    @property
    def balance(self):
        return self.total - self.amount_paid

    def __str__(self):
        return self.number


class InvoiceLine(models.Model):
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="lines")
    description = models.CharField(max_length=255)
    product = models.ForeignKey("catalog.Product", on_delete=models.SET_NULL, null=True, blank=True)
    quantity = models.DecimalField(max_digits=10, decimal_places=2, default=1)
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=16)

    @property
    def line_total(self):
        return self.quantity * self.unit_price


class Receipt(TimeStampedModel):
    number = models.CharField(max_length=20, unique=True)
    payment = models.OneToOneField(Payment, on_delete=models.PROTECT, related_name="receipt")
    customer = models.ForeignKey("customers.Customer", on_delete=models.PROTECT, null=True, blank=True, related_name="receipts")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    tax_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    description = models.CharField(max_length=255)
    pdf = models.FileField(upload_to="receipts/%Y/%m/", blank=True)


class Refund(TimeStampedModel):
    STATUS_CHOICES = [("requested", "Requested"), ("approved", "Approved"), ("rejected", "Rejected"),
                      ("processing", "Processing"), ("completed", "Completed"), ("failed", "Failed")]
    METHOD_CHOICES = [("mpesa_reversal", "M-Pesa reversal"), ("mpesa_b2c", "M-Pesa B2C"), ("wallet_credit", "NetPilot credit"),
                      ("manual", "Manual (cash/bank)")]
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="refunds")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reason = models.TextField()
    method = models.CharField(max_length=15, choices=METHOD_CHOICES, default="wallet_credit")
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="requested", db_index=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    processed_at = models.DateTimeField(null=True, blank=True)
    provider_reference = models.CharField(max_length=64, blank=True)
    notes = models.TextField(blank=True)


class WalletTransaction(TimeStampedModel):
    """Promotional-credit wallet ledger (NOT a stored-value e-money wallet).

    Credits come only from promotions, referrals, loyalty, service credits or audited
    administrative adjustments; they can be spent only on NetPilot services and can expire.
    """

    SOURCE_CHOICES = [("promotion", "Promotional credit"), ("referral", "Referral credit"), ("loyalty", "Loyalty reward"),
                      ("service_credit", "Service credit"), ("refund", "Refund as credit"), ("adjustment", "Admin adjustment"),
                      ("spend", "Spent on service"), ("expiry", "Expired")]
    customer = models.ForeignKey("customers.Customer", on_delete=models.CASCADE, related_name="wallet_transactions")
    source = models.CharField(max_length=15, choices=SOURCE_CHOICES)
    amount = models.DecimalField(max_digits=10, decimal_places=2, help_text="+ credit / − debit")
    description = models.CharField(max_length=255)
    reference = models.CharField(max_length=64, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    remaining = models.DecimalField(max_digits=10, decimal_places=2, default=0, help_text="Unspent part of a credit")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    idempotency_key = models.CharField(max_length=80, unique=True, null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class Supplier(TimeStampedModel):
    name = models.CharField(max_length=150)
    category = models.CharField(max_length=60, blank=True, help_text="e.g. Starlink, equipment, power, rent")
    contact_name = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    kra_pin = models.CharField(max_length=20, blank=True)
    payment_terms = models.CharField(max_length=100, blank=True)

    def __str__(self):
        return self.name


class Expense(TimeStampedModel):
    CATEGORY_CHOICES = [("upstream", "Upstream internet (Starlink)"), ("equipment", "Equipment"), ("power", "Power / fuel"),
                        ("rent", "Site rent"), ("salaries", "Salaries"), ("transport", "Transport"), ("marketing", "Marketing"),
                        ("licensing", "Licensing / regulatory"), ("software", "Software"), ("maintenance", "Maintenance"),
                        ("other", "Other")]
    category = models.CharField(max_length=15, choices=CATEGORY_CHOICES)
    supplier = models.ForeignKey(Supplier, on_delete=models.SET_NULL, null=True, blank=True)
    description = models.CharField(max_length=255)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    tax_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    expense_date = models.DateField(db_index=True)
    is_capital = models.BooleanField(default=False, help_text="Capital expenditure (equipment) vs operating cost")
    receipt_file = models.FileField(upload_to="expenses/%Y/%m/", blank=True)
    node = models.ForeignKey("network.DistributionNode", on_delete=models.SET_NULL, null=True, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    # Receipt photo kept in the database (the server's disk is wiped on every update), shrunk on the phone first.
    receipt_image = models.BinaryField(null=True, blank=True, editable=False)
    receipt_type = models.CharField(max_length=30, blank=True, editable=False)

    @property
    def has_receipt(self):
        return bool(self.receipt_type)


class CashCount(TimeStampedModel):
    """End-of-day cash-up: what a staff member handed in, against the cash NetPilot says they took that day."""
    day = models.DateField(db_index=True)
    staff = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="cash_counts")
    expected = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    counted = models.DecimalField(max_digits=12, decimal_places=2)
    note = models.CharField(max_length=255, blank=True)
    counted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["day", "staff"], name="one_cash_count_per_staff_day")]

    @property
    def difference(self):
        return self.counted - self.expected


class ReconciliationRun(TimeStampedModel):
    started_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    period_start = models.DateTimeField()
    period_end = models.DateTimeField()
    checked = models.PositiveIntegerField(default=0)
    matched = models.PositiveIntegerField(default=0)
    resolved = models.PositiveIntegerField(default=0)
    unmatched = models.PositiveIntegerField(default=0)
    discrepancies = models.JSONField(default=list, blank=True)
    statement_file = models.FileField(upload_to="reconciliation/", blank=True, help_text="Optional M-Pesa statement CSV")
    statement_rows = models.JSONField(default=list, blank=True, help_text="M-Pesa statement check: each money-in line and what NetPilot has for it")
