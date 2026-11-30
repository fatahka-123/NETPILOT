from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class BusinessAccount(TimeStampedModel):
    SUPPORT_CHOICES = [("standard", "Standard"), ("priority", "Priority"), ("premium", "Premium 24/7")]
    customer = models.OneToOneField("customers.Customer", on_delete=models.CASCADE, related_name="business_account")
    company_name = models.CharField(max_length=150)
    registration_number = models.CharField(max_length=60, blank=True)
    kra_pin = models.CharField(max_length=20, blank=True)
    industry = models.CharField(max_length=60, blank=True)
    billing_email = models.EmailField(blank=True)
    account_manager = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="managed_businesses")
    support_tier = models.CharField(max_length=10, choices=SUPPORT_CHOICES, default="standard")
    sla_uptime_target = models.DecimalField(max_digits=5, decimal_places=2, default=99.0)
    centralized_billing = models.BooleanField(default=True)
    is_institution = models.BooleanField(default=False, help_text="School / institutional customer")

    def __str__(self):
        return self.company_name


class BusinessAdmin(TimeStampedModel):
    """People who can manage the business account (multiple admins, branch-scoped)."""

    business = models.ForeignKey(BusinessAccount, on_delete=models.CASCADE, related_name="admins")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="business_roles")
    role = models.CharField(max_length=15, default="admin", choices=[("owner", "Owner"), ("admin", "Admin"), ("branch_manager", "Branch manager"),
                                                                     ("billing", "Billing only"), ("security", "Security administrator")])
    branches = models.ManyToManyField("Branch", blank=True, help_text="Empty = all branches")

    class Meta:
        unique_together = ("business", "user")


class Branch(TimeStampedModel):
    business = models.ForeignKey(BusinessAccount, on_delete=models.CASCADE, related_name="branches")
    name = models.CharField(max_length=120)
    location = models.ForeignKey("customers.ServiceLocation", on_delete=models.SET_NULL, null=True, blank=True)
    subscription = models.ForeignKey("subscriptions.Subscription", on_delete=models.SET_NULL, null=True, blank=True)
    contact_name = models.CharField(max_length=120, blank=True)
    contact_phone = models.CharField(max_length=15, blank=True)

    def __str__(self):
        return f"{self.business} — {self.name}"


class EmployeeAccess(TimeStampedModel):
    """Employee device access policies on the business network (applied via router address-lists / RADIUS)."""

    branch = models.ForeignKey(Branch, on_delete=models.CASCADE, related_name="employee_access")
    employee_name = models.CharField(max_length=120)
    device_label = models.CharField(max_length=80, blank=True)
    mac_address = models.CharField(max_length=17, blank=True)
    policy = models.CharField(max_length=15, default="full", choices=[("full", "Full access"), ("work_hours", "Work hours only"),
                                                                       ("restricted", "Restricted (filtered)"), ("blocked", "Blocked")])
    is_active = models.BooleanField(default=True)
    synced_to_router = models.BooleanField(default=False)


class GuestNetwork(TimeStampedModel):
    branch = models.ForeignKey(Branch, on_delete=models.CASCADE, related_name="guest_networks")
    ssid = models.CharField(max_length=32)
    bandwidth_limit_mbps = models.PositiveIntegerField(default=5)
    client_isolation = models.BooleanField(default=True)
    requires_voucher = models.BooleanField(default=False)
    is_enabled = models.BooleanField(default=True)


class ProductivityService(TimeStampedModel):
    """Business productivity marketplace entries (POS, inventory, accounting integration, email, hosting, domains…)."""

    CATEGORY_CHOICES = [("pos", "Point of sale"), ("inventory", "Inventory management"), ("accounting", "Accounting integration"),
                        ("email", "Business email"), ("hosting", "Website hosting"), ("domain", "Domain registration"),
                        ("cloud_storage", "Cloud storage"), ("backup", "Online backup"), ("communication", "Business communication")]
    name = models.CharField(max_length=120)
    category = models.CharField(max_length=15, choices=CATEGORY_CHOICES)
    provider = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    product = models.ForeignKey("catalog.Product", on_delete=models.SET_NULL, null=True, blank=True)
    signup_url = models.URLField(blank=True)
    is_partner_billed = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)


class BusinessServiceRequest(TimeStampedModel):
    STATUS_CHOICES = [("submitted", "Submitted"), ("in_progress", "In progress"), ("completed", "Completed"), ("declined", "Declined")]
    business = models.ForeignKey(BusinessAccount, on_delete=models.CASCADE, related_name="service_requests")
    branch = models.ForeignKey(Branch, on_delete=models.SET_NULL, null=True, blank=True)
    service = models.ForeignKey(ProductivityService, on_delete=models.SET_NULL, null=True, blank=True)
    request_type = models.CharField(max_length=40, default="service_activation")
    details = models.TextField()
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="submitted")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
