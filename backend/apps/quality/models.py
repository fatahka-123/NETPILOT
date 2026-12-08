from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class TestServer(TimeStampedModel):
    name = models.CharField(max_length=100)
    location = models.CharField(max_length=100)
    base_url = models.URLField(help_text="Server exposing /download, /upload, /ping (NetPilot API or an edge test node)")
    is_on_net = models.BooleanField(default=True, help_text="Inside the ISP network (measures ISP-side performance)")
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.name


class SpeedTest(TimeStampedModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    subscription = models.ForeignKey("subscriptions.Subscription", on_delete=models.SET_NULL, null=True, blank=True, related_name="speed_tests")
    server = models.ForeignKey(TestServer, on_delete=models.SET_NULL, null=True, blank=True)
    download_mbps = models.FloatField()
    upload_mbps = models.FloatField()
    latency_ms = models.FloatField()
    jitter_ms = models.FloatField(null=True, blank=True)
    packet_loss_percent = models.FloatField(null=True, blank=True, help_text="Null when not measurable from the browser")
    connection_type = models.CharField(max_length=20, blank=True, help_text="wifi / ethernet / unknown (user-reported)")
    client_ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    package_download_mbps = models.FloatField(null=True, blank=True)
    result_interpretation = models.JSONField(default=dict, blank=True)
    SOURCE_CHOICES = [("netpilot", "NetPilot Speed Test"), ("ookla", "Speedtest by Ookla")]
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES, default="netpilot")
    ookla_result_id = models.CharField(max_length=40, blank=True, help_text="Speedtest result ID, if known")
    note = models.CharField(max_length=255, blank=True, help_text="e.g. 'At installation, next to the router'")


class DiagnosticReport(TimeStampedModel):
    subscription = models.ForeignKey("subscriptions.Subscription", on_delete=models.CASCADE, related_name="diagnostic_reports")
    overall = models.CharField(max_length=10)
    results = models.JSONField(default=list)
    is_simulated = models.BooleanField(default=False)


class HealthScoreSnapshot(models.Model):
    subscription = models.ForeignKey("subscriptions.Subscription", on_delete=models.CASCADE, related_name="health_scores")
    score = models.PositiveSmallIntegerField()
    components = models.JSONField(default=dict)
    data_quality = models.CharField(max_length=20, default="measured")
    recorded_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-recorded_at"]
