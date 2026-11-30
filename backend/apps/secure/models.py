from django.conf import settings
from django.db import models

from apps.core.crypto import decrypt_value, encrypt_value
from apps.core.models import TimeStampedModel


class SecuritySite(TimeStampedModel):
    """A protected premises (home or business branch)."""

    customer = models.ForeignKey("customers.Customer", on_delete=models.CASCADE, related_name="security_sites")
    business_branch = models.ForeignKey("business.Branch", on_delete=models.SET_NULL, null=True, blank=True)
    name = models.CharField(max_length=120)
    location = models.ForeignKey("customers.ServiceLocation", on_delete=models.SET_NULL, null=True, blank=True)
    plan = models.ForeignKey("subscriptions.Subscription", on_delete=models.SET_NULL, null=True, blank=True)
    recording_retention_days = models.PositiveSmallIntegerField(default=7)
    storage_quota_gb = models.PositiveIntegerField(default=0)
    recording_notice_confirmed = models.BooleanField(default=False, help_text="Customer confirmed CCTV signage / consent obligations")

    def __str__(self):
        return self.name


class Camera(TimeStampedModel):
    PROVIDER_CHOICES = [("onvif", "ONVIF / RTSP (on-premises NVR)"), ("hikconnect", "Hik-Connect"), ("dahua", "Dahua DMSS"),
                        ("reolink", "Reolink"), ("generic_cloud", "Generic cloud VMS")]
    STATUS_CHOICES = [("online", "Online"), ("offline", "Offline"), ("unknown", "Unknown")]
    site = models.ForeignKey(SecuritySite, on_delete=models.CASCADE, related_name="cameras")
    name = models.CharField(max_length=100)
    provider = models.CharField(max_length=15, choices=PROVIDER_CHOICES, default="onvif")
    external_id = models.CharField(max_length=120, blank=True)
    model = models.CharField(max_length=80, blank=True)
    serial_number = models.CharField(max_length=80, blank=True)
    _stream_url = models.TextField(blank=True, db_column="stream_url", help_text="Encrypted; never returned to clients")
    has_recording = models.BooleanField(default=True)
    motion_alerts = models.BooleanField(default=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="unknown")
    last_seen_at = models.DateTimeField(null=True, blank=True)
    installed_by_work_order = models.ForeignKey("support.WorkOrder", on_delete=models.SET_NULL, null=True, blank=True)

    @property
    def stream_url(self):
        return decrypt_value(self._stream_url)

    @stream_url.setter
    def stream_url(self, v):
        self._stream_url = encrypt_value(v)


class SecurityDevice(TimeStampedModel):
    TYPE_CHOICES = [("door_sensor", "Door / window sensor"), ("motion", "Motion sensor"), ("doorbell", "Smart doorbell"),
                    ("alarm", "Smart alarm"), ("lock", "Smart lock"), ("light", "Smart light"), ("smoke", "Smoke detector")]
    site = models.ForeignKey(SecuritySite, on_delete=models.CASCADE, related_name="devices")
    device_type = models.CharField(max_length=12, choices=TYPE_CHOICES)
    name = models.CharField(max_length=100)
    integration = models.CharField(max_length=60, blank=True, help_text="e.g. matter, tuya, zigbee2mqtt")
    external_id = models.CharField(max_length=120, blank=True)
    state = models.JSONField(default=dict, blank=True)
    battery_percent = models.PositiveSmallIntegerField(null=True, blank=True)
    is_armed = models.BooleanField(default=False)
    status = models.CharField(max_length=10, default="unknown")


class SecurityEvent(TimeStampedModel):
    KIND_CHOICES = [("motion", "Motion"), ("door_open", "Door opened"), ("alarm", "Alarm triggered"), ("doorbell", "Doorbell"),
                    ("camera_offline", "Camera offline"), ("tamper", "Tamper"), ("low_battery", "Low battery")]
    site = models.ForeignKey(SecuritySite, on_delete=models.CASCADE, related_name="events")
    camera = models.ForeignKey(Camera, on_delete=models.SET_NULL, null=True, blank=True)
    device = models.ForeignKey(SecurityDevice, on_delete=models.SET_NULL, null=True, blank=True)
    kind = models.CharField(max_length=15, choices=KIND_CHOICES)
    occurred_at = models.DateTimeField(db_index=True)
    snapshot_url = models.URLField(blank=True)
    acknowledged = models.BooleanField(default=False)


class CameraAccessGrant(TimeStampedModel):
    LEVEL_CHOICES = [("live", "Live view"), ("live_playback", "Live + recordings"), ("admin", "Administrator")]
    site = models.ForeignKey(SecuritySite, on_delete=models.CASCADE, related_name="access_grants")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="camera_grants")
    level = models.CharField(max_length=15, choices=LEVEL_CHOICES, default="live")
    cameras = models.ManyToManyField(Camera, blank=True, help_text="Empty = all cameras at the site")
    expires_at = models.DateTimeField(null=True, blank=True, help_text="Use for limited technician access")
    granted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")


class CameraAccessLog(models.Model):
    camera = models.ForeignKey(Camera, on_delete=models.CASCADE, related_name="access_logs")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    action = models.CharField(max_length=20)  # view_live, view_recording, download, delete_recording
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    at = models.DateTimeField(auto_now_add=True, db_index=True)


class Recording(TimeStampedModel):
    camera = models.ForeignKey(Camera, on_delete=models.CASCADE, related_name="recordings")
    started_at = models.DateTimeField(db_index=True)
    ended_at = models.DateTimeField()
    size_mb = models.FloatField(default=0)
    storage_location = models.CharField(max_length=20, default="nvr", choices=[("nvr", "On-premises NVR"), ("cloud", "NetPilot cloud")])
    object_key = models.CharField(max_length=255, blank=True)
    trigger = models.CharField(max_length=15, default="continuous")
    deleted_at = models.DateTimeField(null=True, blank=True)


class SecurityCheck(TimeStampedModel):
    """Router/network security configuration checks and recommendations for a customer."""

    customer = models.ForeignKey("customers.Customer", on_delete=models.CASCADE, related_name="security_checks")
    findings = models.JSONField(default=list)
    score = models.PositiveSmallIntegerField(default=0)
    dns_filtering_enabled = models.BooleanField(default=False)


class SecurityIncidentReport(TimeStampedModel):
    STATUS_CHOICES = [("submitted", "Submitted"), ("investigating", "Investigating"), ("closed", "Closed")]
    customer = models.ForeignKey("customers.Customer", on_delete=models.CASCADE, related_name="security_incidents")
    category = models.CharField(max_length=30, choices=[("phishing", "Phishing / scam"), ("account_compromise", "Account compromise"),
                                                         ("malware", "Malware"), ("unauthorized_device", "Unknown device on Wi-Fi"),
                                                         ("physical", "Physical security"), ("other", "Other")])
    description = models.TextField()
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default="submitted")
    ticket = models.ForeignKey("support.Ticket", on_delete=models.SET_NULL, null=True, blank=True)
