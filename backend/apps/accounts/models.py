import secrets

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.cache import cache
from django.db import models
from django.utils import timezone

from apps.core.models import Tenant, TimeStampedModel

from .rbac import CUSTOMER_ROLES, DEFAULT_ROLE_PERMISSIONS, ROLE_CHOICES, STAFF_ROLES, matches
from .validators import normalize_ke_phone


class Role(TimeStampedModel):
    code = models.CharField(max_length=40, unique=True, choices=ROLE_CHOICES)
    name = models.CharField(max_length=80)
    permissions = models.JSONField(default=list, blank=True)
    is_system = models.BooleanField(default=True)

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        cache.delete(f"role-perms:{self.code}")

    @classmethod
    def permissions_for(cls, code):
        key = f"role-perms:{code}"
        perms = cache.get(key)
        if perms is None:
            row = cls.objects.filter(code=code).values_list("permissions", flat=True).first()
            perms = row if row is not None else DEFAULT_ROLE_PERMISSIONS.get(code, [])
            cache.set(key, perms, 300)
        return perms


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create(self, email, password, **extra):
        if not email:
            raise ValueError("Email is required")
        email = self.normalize_email(email).lower()
        user = self.model(email=email, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("role", "residential_customer")
        return self._create(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.update(role="super_admin", is_staff=True, is_superuser=True)
        return self._create(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=15, blank=True, db_index=True)
    first_name = models.CharField(max_length=80, blank=True)
    last_name = models.CharField(max_length=80, blank=True)
    role = models.CharField(max_length=40, choices=ROLE_CHOICES, default="residential_customer", db_index=True)
    extra_permissions = models.JSONField(default=list, blank=True)
    ui_settings = models.JSONField(default=dict, blank=True, help_text="Look & layout choices (card theme, canvas, corners…)")
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, null=True, blank=True)
    language = models.CharField(max_length=5, default="en", choices=[("en", "English"), ("sw", "Kiswahili")])
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False, help_text="Django admin site access")
    phone_verified = models.BooleanField(default=False)
    email_verified = models.BooleanField(default=False)
    mfa_enabled = models.BooleanField(default=False)
    mfa_secret = models.CharField(max_length=64, blank=True)
    failed_logins = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    privacy_consent_at = models.DateTimeField(null=True, blank=True)
    marketing_consent = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)
    is_demo = models.BooleanField(default=False)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []
    objects = UserManager()

    class Meta:
        ordering = ["-date_joined"]

    def __str__(self):
        return self.get_full_name() or self.email

    def get_full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    def save(self, *args, **kwargs):
        if self.phone:
            self.phone = normalize_ke_phone(self.phone)
        super().save(*args, **kwargs)

    # ---- RBAC helpers
    @property
    def is_staff_member(self):
        return self.role in STAFF_ROLES

    @property
    def is_customer(self):
        return self.role in CUSTOMER_ROLES

    @property
    def permission_codes(self):
        return list(Role.permissions_for(self.role)) + list(self.extra_permissions or [])

    def has_code(self, code):
        if not self.is_active:
            return False
        if self.is_superuser:
            return True
        return matches(self.permission_codes, code)

    @property
    def is_locked(self):
        return bool(self.locked_until and self.locked_until > timezone.now())


class EmployeeProfile(TimeStampedModel):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="employee")
    employee_number = models.CharField(max_length=20, unique=True)
    department = models.ForeignKey("Department", on_delete=models.SET_NULL, null=True, blank=True)
    job_title = models.CharField(max_length=100, blank=True)
    hire_date = models.DateField(null=True, blank=True)
    is_on_duty = models.BooleanField(default=False)
    skills = models.JSONField(default=list, blank=True)
    service_areas = models.ManyToManyField("coverage.CoverageZone", blank=True)

    def __str__(self):
        return f"{self.employee_number} {self.user}"


class Department(TimeStampedModel):
    name = models.CharField(max_length=80, unique=True)
    head = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    def __str__(self):
        return self.name


class Shift(TimeStampedModel):
    employee = models.ForeignKey(EmployeeProfile, on_delete=models.CASCADE, related_name="shifts")
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["starts_at"]


class StaffActivity(models.Model):
    employee = models.ForeignKey(EmployeeProfile, on_delete=models.CASCADE, related_name="activities")
    activity = models.CharField(max_length=200)
    reference = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class LoginEvent(models.Model):
    """Authentication history (successful and failed logins, MFA, logouts)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, null=True, related_name="login_events")
    email_attempted = models.CharField(max_length=254, blank=True)
    event = models.CharField(max_length=30)  # login_success, login_failed, mfa_failed, logout, password_reset
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]


class UserSession(models.Model):
    """Tracks issued refresh tokens so users can view and revoke sessions."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="sessions")
    jti = models.CharField(max_length=64, unique=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class OneTimeCode(models.Model):
    PURPOSE_CHOICES = [("phone_verify", "Phone verification"), ("password_reset", "Password reset"),
                       ("hotspot_login", "Hotspot login"), ("email_verify", "Email verification")]
    user = models.ForeignKey(User, on_delete=models.CASCADE, null=True, blank=True)
    destination = models.CharField(max_length=254, db_index=True)
    purpose = models.CharField(max_length=20, choices=PURPOSE_CHOICES)
    code_hash = models.CharField(max_length=128)
    attempts = models.PositiveSmallIntegerField(default=0)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    @staticmethod
    def generate_code():
        return f"{secrets.randbelow(10**6):06d}"
