import secrets

from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class ReferralCode(TimeStampedModel):
    customer = models.OneToOneField("customers.Customer", on_delete=models.CASCADE, related_name="referral_code")
    code = models.CharField(max_length=12, unique=True)

    @staticmethod
    def generate():
        return "NP" + "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))


class Referral(TimeStampedModel):
    STATUS_CHOICES = [("signed_up", "Signed up"), ("qualified", "Qualified (first payment)"), ("rewarded", "Rewarded"),
                      ("rejected", "Rejected (fraud check)"), ("expired", "Expired")]
    referrer = models.ForeignKey("customers.Customer", on_delete=models.CASCADE, related_name="referrals_made")
    referred = models.OneToOneField("customers.Customer", on_delete=models.CASCADE, related_name="referred_by")
    code = models.CharField(max_length=12)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="signed_up", db_index=True)
    campaign = models.ForeignKey("Campaign", on_delete=models.SET_NULL, null=True, blank=True)
    fraud_flags = models.JSONField(default=list, blank=True)
    qualified_at = models.DateTimeField(null=True, blank=True)
    rewarded_at = models.DateTimeField(null=True, blank=True)


class Campaign(TimeStampedModel):
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    multiplier = models.DecimalField(max_digits=4, decimal_places=2, default=1)
    is_active = models.BooleanField(default=True)
    max_rewards_total = models.PositiveIntegerField(null=True, blank=True)


class RewardRule(TimeStampedModel):
    EVENT_CHOICES = [("renewal", "Qualifying renewal"), ("referral_qualified", "Referral qualified (referrer)"),
                     ("referral_welcome", "Referral welcome (new customer)"), ("anniversary", "Anniversary"),
                     ("milestone", "Loyalty milestone"), ("campaign", "Campaign action")]
    REWARD_CHOICES = [("points", "Points"), ("credit", "Promotional credit (KES)"), ("days", "Free service days")]
    name = models.CharField(max_length=120)
    event = models.CharField(max_length=20, choices=EVENT_CHOICES)
    reward_type = models.CharField(max_length=10, choices=REWARD_CHOICES, default="points")
    value = models.DecimalField(max_digits=10, decimal_places=2, help_text="Points, KES or days")
    points_per_100_kes = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True,
                                             help_text="For renewal rules: points per KES 100 spent")
    min_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    max_per_customer_per_month = models.PositiveSmallIntegerField(null=True, blank=True)
    expires_after_days = models.PositiveIntegerField(null=True, blank=True)
    requires_approval = models.BooleanField(default=False)
    campaign = models.ForeignKey(Campaign, on_delete=models.SET_NULL, null=True, blank=True)
    is_active = models.BooleanField(default=True)


class PointsTransaction(TimeStampedModel):
    STATUS_CHOICES = [("posted", "Posted"), ("pending_approval", "Pending approval"), ("rejected", "Rejected")]
    customer = models.ForeignKey("customers.Customer", on_delete=models.CASCADE, related_name="points")
    points = models.IntegerField()
    reason = models.CharField(max_length=255)
    rule = models.ForeignKey(RewardRule, on_delete=models.SET_NULL, null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="posted")
    expires_at = models.DateTimeField(null=True, blank=True)
    idempotency_key = models.CharField(max_length=80, unique=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)


class RewardItem(TimeStampedModel):
    TYPE_CHOICES = [("discount", "Subscription discount"), ("credit", "Internet credit"), ("upgrade", "Package upgrade"),
                    ("partner_offer", "Partner offer"), ("marketplace", "Marketplace discount"), ("days", "Free days")]
    name = models.CharField(max_length=150)
    reward_type = models.CharField(max_length=15, choices=TYPE_CHOICES)
    points_cost = models.PositiveIntegerField()
    value = models.DecimalField(max_digits=10, decimal_places=2, help_text="KES, % or days depending on type")
    upgrade_product = models.ForeignKey("catalog.Product", on_delete=models.SET_NULL, null=True, blank=True)
    partner_name = models.CharField(max_length=120, blank=True)
    stock = models.PositiveIntegerField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    terms = models.TextField(blank=True)


class Redemption(TimeStampedModel):
    STATUS_CHOICES = [("fulfilled", "Fulfilled"), ("pending", "Pending"), ("cancelled", "Cancelled")]
    customer = models.ForeignKey("customers.Customer", on_delete=models.CASCADE, related_name="redemptions")
    item = models.ForeignKey(RewardItem, on_delete=models.PROTECT)
    points_spent = models.PositiveIntegerField()
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="fulfilled")
    voucher_code = models.CharField(max_length=20, blank=True)
    details = models.JSONField(default=dict, blank=True)
