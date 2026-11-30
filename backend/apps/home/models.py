import secrets

from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel

DAY_CHOICES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class FamilyMember(TimeStampedModel):
    ROLE_CHOICES = [("parent", "Parent / household admin"), ("adult", "Adult member"), ("child", "Child"), ("guest", "Guest")]
    customer = models.ForeignKey("customers.Customer", on_delete=models.CASCADE, related_name="family_members")
    name = models.CharField(max_length=80)
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default="adult")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                             help_text="Optional login for adult members")
    can_manage_devices = models.BooleanField(default=False)
    can_view_usage = models.BooleanField(default=False)
    filter_profile = models.ForeignKey("ContentFilterProfile", on_delete=models.SET_NULL, null=True, blank=True)
    is_paused = models.BooleanField(default=False)
    notify_on_new_device = models.BooleanField(default=False)

    def __str__(self):
        return self.name


class HouseholdDevice(TimeStampedModel):
    CATEGORY_CHOICES = [("phone", "Phone"), ("laptop", "Laptop"), ("tablet", "Tablet"), ("tv", "TV / streaming"),
                        ("console", "Game console"), ("camera", "Camera"), ("iot", "Smart home"), ("other", "Other")]
    customer = models.ForeignKey("customers.Customer", on_delete=models.CASCADE, related_name="household_devices")
    mac_address = models.CharField(max_length=17)
    detected_name = models.CharField(max_length=120, blank=True)
    custom_name = models.CharField(max_length=120, blank=True)
    category = models.CharField(max_length=10, choices=CATEGORY_CHOICES, default="other")
    member = models.ForeignKey(FamilyMember, on_delete=models.SET_NULL, null=True, blank=True, related_name="devices")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    is_online = models.BooleanField(default=False)
    is_blocked = models.BooleanField(default=False)
    is_guest = models.BooleanField(default=False)
    first_seen_at = models.DateTimeField(null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    is_simulated = models.BooleanField(default=False)

    class Meta:
        unique_together = ("customer", "mac_address")

    @property
    def display_name(self):
        return self.custom_name or self.detected_name or self.mac_address


class DeviceConnectionLog(models.Model):
    device = models.ForeignKey(HouseholdDevice, on_delete=models.CASCADE, related_name="history")
    event = models.CharField(max_length=15)
    at = models.DateTimeField(db_index=True)


class ContentFilterProfile(TimeStampedModel):
    PROVIDER_CHOICES = [("cleanbrowsing_family", "CleanBrowsing Family"), ("cloudflare_family", "Cloudflare 1.1.1.3 (Families)"),
                        ("opendns_familyshield", "OpenDNS FamilyShield"), ("custom", "Custom DNS")]
    customer = models.ForeignKey("customers.Customer", on_delete=models.CASCADE, related_name="filter_profiles")
    name = models.CharField(max_length=80)
    dns_provider = models.CharField(max_length=25, choices=PROVIDER_CHOICES, default="cloudflare_family")
    blocked_categories = models.JSONField(default=list, blank=True, help_text="adult, gambling, malware, social, gaming…")
    custom_dns = models.JSONField(default=list, blank=True)
    safe_search = models.BooleanField(default=True)

    DNS = {"cleanbrowsing_family": ["185.228.168.168", "185.228.169.168"], "cloudflare_family": ["1.1.1.3", "1.0.0.3"],
           "opendns_familyshield": ["208.67.222.123", "208.67.220.123"]}

    @property
    def resolvers(self):
        return self.custom_dns if self.dns_provider == "custom" else self.DNS.get(self.dns_provider, [])


class InternetSchedule(TimeStampedModel):
    KIND_CHOICES = [("bedtime", "Bedtime"), ("study", "Study time"), ("work", "Working hours"), ("guest", "Guest access window"),
                    ("custom", "Custom")]
    customer = models.ForeignKey("customers.Customer", on_delete=models.CASCADE, related_name="internet_schedules")
    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default="custom")
    member = models.ForeignKey(FamilyMember, on_delete=models.CASCADE, null=True, blank=True, related_name="schedules")
    devices = models.ManyToManyField(HouseholdDevice, blank=True)
    days = models.JSONField(default=list, help_text='e.g. ["mon","tue"]')
    start_time = models.TimeField()
    end_time = models.TimeField()
    action = models.CharField(max_length=10, default="block", choices=[("block", "Block internet"), ("allow", "Allow only during")])
    is_active = models.BooleanField(default=True)


class GuestPass(TimeStampedModel):
    customer = models.ForeignKey("customers.Customer", on_delete=models.CASCADE, related_name="guest_passes", null=True, blank=True)
    business_branch = models.ForeignKey("business.Branch", on_delete=models.CASCADE, null=True, blank=True)
    label = models.CharField(max_length=80, default="Guest")
    ssid = models.CharField(max_length=32, blank=True)
    password = models.CharField(max_length=64, blank=True)
    access_code = models.CharField(max_length=12, unique=True)
    valid_from = models.DateTimeField()
    valid_until = models.DateTimeField()
    data_limit_mb = models.PositiveIntegerField(null=True, blank=True)
    max_devices = models.PositiveSmallIntegerField(default=1)
    is_revoked = models.BooleanField(default=False)
    times_used = models.PositiveIntegerField(default=0)

    @staticmethod
    def new_code():
        return secrets.token_hex(4).upper()

    @property
    def wifi_qr_payload(self):
        # Standard Wi-Fi QR format understood by Android/iOS cameras.
        esc = lambda v: v.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace(":", "\\:")  # noqa: E731
        return f"WIFI:T:WPA;S:{esc(self.ssid)};P:{esc(self.password)};;" if self.ssid else ""


class WiFiSettingsRequest(TimeStampedModel):
    STATUS_CHOICES = [("applied", "Applied via router integration"), ("queued", "Queued"), ("simulated", "Simulated (demo)"),
                      ("needs_technician", "Router not managed — technician/remote support needed"), ("failed", "Failed")]
    customer = models.ForeignKey("customers.Customer", on_delete=models.CASCADE, related_name="wifi_requests")
    new_ssid = models.CharField(max_length=32, blank=True)
    new_password_set = models.BooleanField(default=False)
    band = models.CharField(max_length=10, default="both")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="queued")
    result = models.JSONField(default=dict, blank=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)


class WiFiSurvey(TimeStampedModel):
    """Room-by-room signal readings (from the PWA where the browser/OS exposes them, or entered by a technician)."""

    customer = models.ForeignKey("customers.Customer", on_delete=models.CASCADE, related_name="wifi_surveys")
    readings = models.JSONField(default=list, help_text='[{"room":"Bedroom","rssi_dbm":-72,"speed_mbps":18}]')
    analysis = models.JSONField(default=dict, blank=True)
