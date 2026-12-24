import secrets

from django.conf import settings
from django.db import models

from apps.core.crypto import decrypt_value, encrypt_value
from apps.core.models import Tenant, TimeStampedModel

STATUS_CHOICES = [("online", "Online"), ("offline", "Offline"), ("degraded", "Degraded"), ("unknown", "Unknown"),
                  ("maintenance", "Maintenance")]


class DistributionNode(TimeStampedModel):
    """A physical site in the network hierarchy: core/POP, tower, distribution point."""

    TYPE_CHOICES = [("core", "Core / upstream site"), ("pop", "Point of presence"), ("tower", "Tower / mast"),
                    ("distribution", "Distribution point"), ("building", "Building / MDU")]
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, null=True, blank=True)
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=20, unique=True)
    node_type = models.CharField(max_length=15, choices=TYPE_CHOICES, default="distribution")
    parent = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="children")
    coverage_zone = models.ForeignKey("coverage.CoverageZone", on_delete=models.SET_NULL, null=True, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    address = models.CharField(max_length=255, blank=True)
    power_backup = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="unknown")
    notes = models.TextField(blank=True)

    def __str__(self):
        return f"{self.code} {self.name}"


class StarlinkTerminal(TimeStampedModel):
    node = models.ForeignKey(DistributionNode, on_delete=models.SET_NULL, null=True, blank=True, related_name="starlink_terminals")
    name = models.CharField(max_length=100)
    kit_number = models.CharField(max_length=40, blank=True)
    serial_number = models.CharField(max_length=60, blank=True)
    service_plan = models.CharField(max_length=60, blank=True, help_text="e.g. Business / Priority")
    account_reference = models.CharField(max_length=60, blank=True)
    dish_ip = models.GenericIPAddressField(null=True, blank=True, default="192.168.100.1")
    is_primary_uplink = models.BooleanField(default=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="unknown")
    last_seen_at = models.DateTimeField(null=True, blank=True)
    latest_metrics = models.JSONField(default=dict, blank=True)
    unavailable_metrics = models.JSONField(default=list, blank=True,
                                           help_text="Metrics this terminal/interface does not expose")
    latency_alert_ms = models.PositiveIntegerField(default=120)
    loss_alert_percent = models.FloatField(default=5.0)
    obstruction_alert_percent = models.FloatField(default=2.0, help_text="Warn when the sky view is blocked more than this")

    def __str__(self):
        return self.name


class Router(TimeStampedModel):
    ROLE_CHOICES = [("core", "Core / gateway"), ("distribution", "Distribution"), ("access", "Access / AP controller"),
                    ("hotspot", "Hotspot gateway"), ("cpe", "Customer premises")]
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, null=True, blank=True)
    name = models.CharField(max_length=100)
    role = models.CharField(max_length=15, choices=ROLE_CHOICES, default="distribution")
    node = models.ForeignKey(DistributionNode, on_delete=models.SET_NULL, null=True, blank=True, related_name="routers")
    parent = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="children")
    uplink_terminal = models.ForeignKey(StarlinkTerminal, on_delete=models.SET_NULL, null=True, blank=True)
    MANAGEMENT_CHOICES = [("direct", "Direct (NetPilot reaches the router)"),
                          ("agent", "Through the on-site agent (router behind Starlink/CGNAT)")]
    management = models.CharField(max_length=8, choices=MANAGEMENT_CHOICES, default="direct",
                                  help_text="Behind Starlink the server can't reach the router: the site agent carries "
                                            "NetPilot's instructions to it and reports back")
    agent_snapshot = models.JSONField(default=dict, blank=True,
                                      help_text="Latest state reported by the site agent (sessions, logins, health)")
    agent_reported_at = models.DateTimeField(null=True, blank=True)
    host = models.CharField(max_length=255, help_text="IP or hostname reachable from the NetPilot server/agent")
    api_port = models.PositiveIntegerField(default=8729)
    use_ssl = models.BooleanField(default=True)
    api_username = models.CharField(max_length=64, blank=True)
    _api_password = models.TextField(blank=True, db_column="api_password")
    model = models.CharField(max_length=60, blank=True)
    serial_number = models.CharField(max_length=60, blank=True)
    routeros_version = models.CharField(max_length=30, blank=True)
    identity = models.CharField(max_length=100, blank=True)
    is_managed = models.BooleanField(default=True, help_text="NetPilot may push provisioning to this router")
    provisioning_method = models.CharField(max_length=10, default="radius",
                                           choices=[("radius", "RADIUS (recommended)"), ("api", "Local PPP secrets via API")])
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="unknown", db_index=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    last_poll_error = models.CharField(max_length=255, blank=True)
    cpu_load = models.FloatField(null=True, blank=True)
    memory_used_percent = models.FloatField(null=True, blank=True)
    uptime_seconds = models.BigIntegerField(null=True, blank=True)
    active_sessions = models.PositiveIntegerField(default=0)
    cpu_alert_percent = models.PositiveSmallIntegerField(default=85)
    memory_alert_percent = models.PositiveSmallIntegerField(default=90)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    auto_reboot_at = models.TimeField(null=True, blank=True, help_text="Restart this router every day at this time (blank = never)")
    wg_public_key = models.CharField(max_length=60, blank=True, help_text="This router's WireGuard public key (RADIUS tunnel)")
    last_auto_reboot_on = models.DateField(null=True, blank=True)

    def __str__(self):
        return self.name

    @property
    def api_password(self):
        return decrypt_value(self._api_password)

    @api_password.setter
    def api_password(self, value):
        self._api_password = encrypt_value(value)


class AccessPoint(TimeStampedModel):
    name = models.CharField(max_length=100)
    router = models.ForeignKey(Router, on_delete=models.SET_NULL, null=True, blank=True, related_name="access_points")
    node = models.ForeignKey(DistributionNode, on_delete=models.SET_NULL, null=True, blank=True, related_name="access_points")
    make_model = models.CharField(max_length=80, blank=True)
    mac_address = models.CharField(max_length=17, blank=True)
    serial_number = models.CharField(max_length=80, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    ssid = models.CharField(max_length=64, blank=True)
    frequency_mhz = models.PositiveIntegerField(null=True, blank=True)
    channel_width_mhz = models.PositiveIntegerField(null=True, blank=True)
    sector_azimuth = models.PositiveSmallIntegerField(null=True, blank=True)
    max_clients = models.PositiveIntegerField(default=50)
    connected_clients = models.PositiveIntegerField(default=0)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="unknown")
    last_seen_at = models.DateTimeField(null=True, blank=True)
    # Brand can be chosen later: until then it's watched through its MikroTik router (reachable or not).
    VENDOR_CHOICES = [("", "Not chosen yet"), ("mikrotik", "MikroTik"), ("unifi", "Ubiquiti UniFi"),
                      ("omada", "TP-Link Omada"), ("ruijie", "Ruijie / Reyee"), ("other", "Other brand")]
    PURPOSE_CHOICES = [("hotspot", "Hotspot venue"), ("home", "Home customers"), ("both", "Both")]
    vendor = models.CharField(max_length=10, choices=VENDOR_CHOICES, blank=True, default="")
    purpose = models.CharField(max_length=10, choices=PURPOSE_CHOICES, default="hotspot")
    location = models.ForeignKey("hotspot.HotspotLocation", on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="access_points")
    controller = models.ForeignKey("network.APController", on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="access_points")
    router_port = models.CharField(max_length=40, blank=True, help_text="MikroTik port powering it (PoE), e.g. ether5 — "
                                   "lets NetPilot restart it by switching the power off and on")
    radio_name = models.CharField(max_length=64, blank=True, help_text="MikroTik access points: its name/identity in the "
                                  "router's Wi-Fi (CAPsMAN) list, used to count its users")
    monitoring_enabled = models.BooleanField(default=True)
    ping_ms = models.FloatField(null=True, blank=True)
    uptime_seconds = models.BigIntegerField(null=True, blank=True)
    firmware = models.CharField(max_length=60, blank=True)
    checked_via = models.CharField(max_length=20, blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=255, blank=True)
    offline_since = models.DateTimeField(null=True, blank=True)
    restarted_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.name


class ControllerPushRun(models.Model):
    """One automatic-setup run (or preview) against a Wi-Fi controller, with every step's result."""

    controller = models.ForeignKey("network.APController", on_delete=models.CASCADE, related_name="push_runs")
    action = models.CharField(max_length=20)
    dry_run = models.BooleanField(default=True)
    status = models.CharField(max_length=10, default="ok")  # ok / failed / preview
    steps = models.JSONField(default=list, blank=True)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class APController(TimeStampedModel):
    """The management controller of an access point brand (UniFi Network, Omada), when the brand uses one."""

    VENDOR_CHOICES = [("unifi", "Ubiquiti UniFi"), ("omada", "TP-Link Omada"), ("ruijie", "Ruijie / Reyee Cloud")]
    name = models.CharField(max_length=100)
    vendor = models.CharField(max_length=10, choices=VENDOR_CHOICES)
    url = models.CharField(max_length=255, help_text="e.g. https://192.168.88.5:8443 or https://unifi.example.com")
    site = models.CharField(max_length=80, default="default", help_text="UniFi site name / Omada site ID")
    username = models.CharField(max_length=120, help_text="UniFi: a read/restart user. Omada: Open API client ID")
    _password = models.TextField(blank=True, db_column="password")
    extra = models.JSONField(default=dict, blank=True, help_text="Omada: {\"omadac_id\": \"…\"}")
    verify_tls = models.BooleanField(default=True)
    last_ok_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=255, blank=True)
    # Automatic setup (push hotspot portal, WAN PPPoE and DHCP reservations to the controller). Off until the owner
    # switches it on. The admin login and WAN password are stored encrypted and never shown again.
    admin_username = models.CharField(max_length=120, blank=True)
    _admin_password = models.TextField(blank=True, db_column="admin_password")
    _wan_password = models.TextField(blank=True, db_column="wan_password")
    push_enabled = models.BooleanField(default=False)
    push_settings = models.JSONField(default=dict, blank=True, help_text="ssid, venue, lan_network, wan_username …")
    push_steps = models.JSONField(default=dict, blank=True, help_text="Per-action API step overrides (advanced)")

    def __str__(self):
        return self.name

    @property
    def password(self):
        return decrypt_value(self._password)

    @password.setter
    def password(self, value):
        self._password = encrypt_value(value)

    @property
    def admin_password(self):
        return decrypt_value(self._admin_password)

    @admin_password.setter
    def admin_password(self, value):
        self._admin_password = encrypt_value(value)

    @property
    def wan_password(self):
        return decrypt_value(self._wan_password)

    @wan_password.setter
    def wan_password(self, value):
        self._wan_password = encrypt_value(value)


class NetworkInterface(TimeStampedModel):
    router = models.ForeignKey(Router, on_delete=models.CASCADE, related_name="interfaces")
    name = models.CharField(max_length=64)
    interface_type = models.CharField(max_length=30, blank=True)
    mac_address = models.CharField(max_length=17, blank=True)
    is_running = models.BooleanField(default=False)
    is_disabled = models.BooleanField(default=False)
    rx_bytes = models.BigIntegerField(default=0)
    tx_bytes = models.BigIntegerField(default=0)
    rx_errors = models.BigIntegerField(default=0)
    tx_errors = models.BigIntegerField(default=0)
    rx_bps = models.BigIntegerField(default=0)
    tx_bps = models.BigIntegerField(default=0)
    comment = models.CharField(max_length=255, blank=True)

    class Meta:
        unique_together = ("router", "name")


class VLAN(TimeStampedModel):
    router = models.ForeignKey(Router, on_delete=models.CASCADE, related_name="vlans")
    vlan_id = models.PositiveSmallIntegerField()
    name = models.CharField(max_length=64)
    interface = models.CharField(max_length=64, blank=True)
    purpose = models.CharField(max_length=30, default="customers",
                               choices=[("customers", "Customers"), ("hotspot", "Hotspot"), ("management", "Management"),
                                        ("business", "Business"), ("cctv", "CCTV"), ("guest", "Guest")])
    synced = models.BooleanField(default=False)

    class Meta:
        unique_together = ("router", "vlan_id")


class Subnet(TimeStampedModel):
    router = models.ForeignKey(Router, on_delete=models.CASCADE, related_name="subnets", null=True, blank=True)
    vlan = models.ForeignKey(VLAN, on_delete=models.SET_NULL, null=True, blank=True)
    cidr = models.CharField(max_length=43)
    gateway = models.GenericIPAddressField(null=True, blank=True)
    purpose = models.CharField(max_length=30, default="customers")
    pool_name = models.CharField(max_length=64, blank=True)
    pool_range = models.CharField(max_length=100, blank=True)

    def __str__(self):
        return self.cidr


class PPPoEAccount(TimeStampedModel):
    SYNC_CHOICES = [("pending", "Pending"), ("synced", "Synced"), ("failed", "Failed"), ("demo", "Demo (not on device)")]
    subscription = models.OneToOneField("subscriptions.Subscription", on_delete=models.CASCADE, related_name="pppoe")
    router = models.ForeignKey(Router, on_delete=models.SET_NULL, null=True, blank=True)
    username = models.CharField(max_length=64, unique=True)
    _password = models.TextField(db_column="password")
    profile = models.CharField(max_length=64)
    remote_address = models.GenericIPAddressField(null=True, blank=True, help_text="Static IP if assigned")
    is_enabled = models.BooleanField(default=False)
    sync_status = models.CharField(max_length=10, choices=SYNC_CHOICES, default="pending")
    # The speed the router/RADIUS last confirmed. If it differs from what the plan should have (package speed edited,
    # fair-usage change, router offline at the time), the 2-minute network check sends it again.
    applied_rate = models.CharField(max_length=64, blank=True)
    # When the 5-minute session check last saw this login online (for "Online" / "Offline since" in the lists).
    last_online_at = models.DateTimeField(null=True, blank=True)
    session_started_at = models.DateTimeField(null=True, blank=True, help_text="When its current connection started (from the router)")
    last_synced_at = models.DateTimeField(null=True, blank=True)
    last_sync_error = models.CharField(max_length=255, blank=True)

    @property
    def password(self):
        return decrypt_value(self._password)

    @password.setter
    def password(self, value):
        self._password = encrypt_value(value)

    @staticmethod
    def generate_password():
        return secrets.token_urlsafe(9)

    def __str__(self):
        return self.username


class RadiusAccount(TimeStampedModel):
    """Local mirror of what NetPilot wrote to FreeRADIUS (radcheck/radreply/radusergroup)."""

    username = models.CharField(max_length=64, unique=True)
    group = models.CharField(max_length=64)
    attributes = models.JSONField(default=dict, blank=True, help_text="radreply attributes")
    is_enabled = models.BooleanField(default=True)
    service = models.CharField(max_length=10, default="pppoe", choices=[("pppoe", "PPPoE"), ("hotspot", "Hotspot")])
    sync_status = models.CharField(max_length=10, default="pending")
    last_synced_at = models.DateTimeField(null=True, blank=True)


class MetricSample(models.Model):
    """Time-series samples. In production, Prometheus also scrapes /metrics; this table drives the UI history."""

    SOURCE_CHOICES = [("router", "Router"), ("starlink", "Starlink"), ("ap", "Access point"), ("subscriber", "Subscriber"),
                      ("interface", "Interface")]
    source_type = models.CharField(max_length=12, choices=SOURCE_CHOICES)
    source_id = models.PositiveIntegerField()
    metric = models.CharField(max_length=40)
    value = models.FloatField()
    is_simulated = models.BooleanField(default=False)
    recorded_at = models.DateTimeField(db_index=True)

    class Meta:
        indexes = [models.Index(fields=["source_type", "source_id", "metric", "recorded_at"])]
        ordering = ["-recorded_at"]


class UsageRecord(models.Model):
    subscription = models.ForeignKey("subscriptions.Subscription", on_delete=models.CASCADE, related_name="usage")
    period_start = models.DateTimeField()
    period_end = models.DateTimeField()
    bytes_in = models.BigIntegerField(default=0, help_text="Downloaded by subscriber")
    bytes_out = models.BigIntegerField(default=0, help_text="Uploaded by subscriber")
    session_seconds = models.PositiveIntegerField(default=0)
    source = models.CharField(max_length=15, default="radius_acct")
    is_simulated = models.BooleanField(default=False)

    class Meta:
        indexes = [models.Index(fields=["subscription", "period_start"])]
        ordering = ["-period_start"]


class ConnectionEvent(models.Model):
    subscription = models.ForeignKey("subscriptions.Subscription", on_delete=models.CASCADE, related_name="connection_events")
    event = models.CharField(max_length=20)  # connected, disconnected, auth_failed
    detail = models.CharField(max_length=255, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    caller_id = models.CharField(max_length=40, blank=True)
    occurred_at = models.DateTimeField(db_index=True)

    class Meta:
        ordering = ["-occurred_at"]


class AlertRule(TimeStampedModel):
    METRIC_CHOICES = [("router_offline", "Router offline"), ("cpu", "High CPU"), ("memory", "High memory"),
                      ("bandwidth", "High bandwidth utilisation"), ("packet_loss", "Packet loss"), ("latency", "Latency"),
                      ("auth_failures", "Authentication failures"), ("disconnects", "Repeated disconnections"),
                      ("upstream", "Upstream outage"), ("suspicious", "Suspicious activity")]
    name = models.CharField(max_length=100)
    metric = models.CharField(max_length=20, choices=METRIC_CHOICES)
    threshold = models.FloatField(default=0)
    window_minutes = models.PositiveSmallIntegerField(default=5)
    severity = models.CharField(max_length=10, default="warning",
                                choices=[("info", "Info"), ("warning", "Warning"), ("critical", "Critical")])
    notify_roles = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)


class NetworkAlert(TimeStampedModel):
    SEVERITY_CHOICES = [("info", "Info"), ("warning", "Warning"), ("critical", "Critical")]
    kind = models.CharField(max_length=20, choices=AlertRule.METRIC_CHOICES)
    severity = models.CharField(max_length=10, choices=SEVERITY_CHOICES, default="warning", db_index=True)
    router = models.ForeignKey(Router, on_delete=models.CASCADE, null=True, blank=True, related_name="alerts")
    terminal = models.ForeignKey(StarlinkTerminal, on_delete=models.CASCADE, null=True, blank=True, related_name="alerts")
    access_point = models.ForeignKey(AccessPoint, on_delete=models.CASCADE, null=True, blank=True)
    message = models.CharField(max_length=255)
    value = models.FloatField(null=True, blank=True)
    is_acknowledged = models.BooleanField(default=False)
    acknowledged_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True, db_index=True)
    incident = models.ForeignKey("NetworkIncident", on_delete=models.SET_NULL, null=True, blank=True, related_name="alerts")


class NetworkIncident(TimeStampedModel):
    STATUS_CHOICES = [("investigating", "Investigating"), ("identified", "Identified"), ("monitoring", "Monitoring"),
                      ("resolved", "Resolved")]
    SEVERITY_CHOICES = [("minor", "Minor"), ("major", "Major"), ("critical", "Critical")]
    reference = models.CharField(max_length=20, unique=True)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    severity = models.CharField(max_length=10, choices=SEVERITY_CHOICES, default="minor")
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default="investigating", db_index=True)
    is_planned = models.BooleanField(default=False, help_text="Planned maintenance")
    is_public = models.BooleanField(default=True, help_text="Show on public status page")
    affected_routers = models.ManyToManyField(Router, blank=True)
    affected_nodes = models.ManyToManyField(DistributionNode, blank=True)
    affected_zones = models.ManyToManyField("coverage.CoverageZone", blank=True)
    affected_customer_count = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField()
    expected_resolution_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    root_cause = models.TextField(blank=True)
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    customers_notified_at = models.DateTimeField(null=True, blank=True)
    restoration_notified_at = models.DateTimeField(null=True, blank=True)
    notify_at = models.DateTimeField(null=True, blank=True, help_text="Automatic outage: customers are told at this time unless it's back first")
    messages_held = models.BooleanField(default=False, help_text="Someone pressed Hold: no automatic messages for this incident")
    prewarned_at = models.DateTimeField(null=True, blank=True, help_text="Planned work: when customers were warned the day before")
    service_credit_applied = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.reference} {self.title}"


class IncidentUpdate(TimeStampedModel):
    incident = models.ForeignKey(NetworkIncident, on_delete=models.CASCADE, related_name="updates")
    status = models.CharField(max_length=15, choices=NetworkIncident.STATUS_CHOICES)
    message = models.TextField()
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    notify_customers = models.BooleanField(default=False)


class ConfigChange(TimeStampedModel):
    """Every configuration push to network equipment. Disruptive changes require approval + rollback plan."""

    STATUS_CHOICES = [("pending_approval", "Pending approval"), ("approved", "Approved"), ("rejected", "Rejected"),
                      ("applied", "Applied"), ("failed", "Failed"), ("rolled_back", "Rolled back")]
    router = models.ForeignKey(Router, on_delete=models.CASCADE, related_name="config_changes")
    change_type = models.CharField(max_length=40)  # e.g. ensure_profile, add_vlan, hotspot_profile, raw
    description = models.CharField(max_length=255)
    payload = models.JSONField(default=dict)
    rollback_payload = models.JSONField(default=dict, blank=True)
    is_disruptive = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending_approval", db_index=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    requested_via_ai = models.BooleanField(default=False)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    applied_at = models.DateTimeField(null=True, blank=True)
    result = models.JSONField(default=dict, blank=True)


class ProvisioningJob(TimeStampedModel):
    ACTION_CHOICES = [("provision", "Provision"), ("suspend", "Suspend"), ("restore", "Restore"),
                      ("change_profile", "Change profile"), ("deprovision", "Deprovision"), ("fup", "Apply FUP")]
    STATUS_CHOICES = [("queued", "Queued"), ("running", "Running"), ("succeeded", "Succeeded"), ("failed", "Failed"),
                      ("rolled_back", "Rolled back"), ("simulated", "Simulated (demo mode)")]
    subscription = models.ForeignKey("subscriptions.Subscription", on_delete=models.CASCADE, related_name="provisioning_jobs")
    action = models.CharField(max_length=15, choices=ACTION_CHOICES)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="queued", db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    steps = models.JSONField(default=list, blank=True)
    error = models.TextField(blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)


class AgentToken(TimeStampedModel):
    """Token used by on-site edge agents (next to a router or Starlink dish) to push metrics to NetPilot."""

    name = models.CharField(max_length=100)
    token_hash = models.CharField(max_length=128, unique=True)
    node = models.ForeignKey(DistributionNode, on_delete=models.CASCADE, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    last_heartbeat = models.JSONField(default=dict, blank=True, help_text="Agent version, host name and last errors")


class RouterCommand(TimeStampedModel):
    """An instruction for a router that NetPilot can't reach directly (behind Starlink). The site agent collects it,
    applies it to the router and reports the result. Newer instructions about the same login replace older ones
    that haven't been sent yet, so the router always ends up in the latest state."""

    STATUS_CHOICES = [("queued", "Waiting for the agent"), ("sent", "Sent to the agent"), ("done", "Applied"),
                      ("failed", "Failed"), ("superseded", "Replaced by a newer instruction")]
    ACTIONS = ("upsert_ppp_secret", "set_ppp_secret_disabled", "remove_ppp_secret", "kick_active_session",
               "ensure_ppp_profile", "ensure_hotspot_profile", "upsert_hotspot_user", "remove_hotspot_user",
               "kick_hotspot_device", "replace_policy_rules", "poe_cycle", "add_ip_binding", "remove_ip_binding",
               "set_hotspot_enabled", "reboot", "read_path", "remove_walled_garden", "replace_dns_rules", "lb_port_setup", "lb_port_restore", "lb_keep", "run_script", "check_update",
               "install_update", "routerboard_upgrade")
    router = models.ForeignKey(Router, on_delete=models.CASCADE, related_name="commands")
    action = models.CharField(max_length=40)
    args = models.JSONField(default=list, blank=True)
    kwargs = models.JSONField(default=dict, blank=True)
    key = models.CharField(max_length=120, blank=True, db_index=True, help_text="What it changes, e.g. ppp:<login>")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="queued", db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    sent_at = models.DateTimeField(null=True, blank=True)
    done_at = models.DateTimeField(null=True, blank=True)
    result = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.router} {self.action} {self.key} ({self.status})"


class CustomerRouter(TimeStampedModel):
    """A router installed at a customer's home that sets itself up and reports in (zero-touch).

    Safeguards: only routers registered here (serial + MAC) can ever get settings; each gets a one-time setup key;
    settings are only handed out when the customer's plan is paid and the router was assigned by staff or by the
    technician on that customer's open installation job; afterwards the router proves itself with its own device
    token. The admin on/off switch overrides payments and renewals until switched back on."""

    STATE_CHOICES = [("in_stock", "In stock"), ("assigned", "Assigned, waiting for setup"),
                     ("active", "Set up and working"), ("retired", "Retired")]
    serial_number = models.CharField(max_length=60, unique=True)
    mac_address = models.CharField(max_length=17, blank=True, help_text="Its WAN (ether1) MAC; checked at setup")
    model = models.CharField(max_length=60, blank=True)
    label = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=10, choices=STATE_CHOICES, default="in_stock", db_index=True)
    customer = models.ForeignKey("customers.Customer", on_delete=models.SET_NULL, null=True, blank=True, related_name="routers")
    subscription = models.ForeignKey("subscriptions.Subscription", on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name="customer_routers")
    work_order = models.ForeignKey("support.WorkOrder", on_delete=models.SET_NULL, null=True, blank=True, related_name="customer_routers")
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    assigned_at = models.DateTimeField(null=True, blank=True)
    # One-time setup key (only its hash is kept) and the device token the router uses afterwards.
    setup_key_hash = models.CharField(max_length=128, blank=True)
    setup_key_issued_at = models.DateTimeField(null=True, blank=True)
    setup_completed_at = models.DateTimeField(null=True, blank=True)
    setup_login = models.CharField(max_length=64, blank=True, help_text="Temporary login that can only reach NetPilot")
    device_token_hash = models.CharField(max_length=128, blank=True)
    # The admin switch. Off = no internet through this router whatever the payments say, until switched back on.
    admin_enabled = models.BooleanField(default=True)
    switched_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    switched_at = models.DateTimeField(null=True, blank=True)
    switch_reason = models.CharField(max_length=200, blank=True)
    pending_restart = models.BooleanField(default=False)
    # What the router last reported.
    last_seen_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_ip = models.GenericIPAddressField(null=True, blank=True)
    uptime_seconds = models.BigIntegerField(null=True, blank=True)
    cpu_load = models.FloatField(null=True, blank=True)
    free_memory_mb = models.FloatField(null=True, blank=True)
    firmware = models.CharField(max_length=40, blank=True)
    board = models.CharField(max_length=60, blank=True)
    internet_up = models.BooleanField(null=True)
    wifi_clients = models.PositiveIntegerField(null=True, blank=True)
    reported_login = models.CharField(max_length=64, blank=True)
    offline_alerted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.model or 'Router'} {self.serial_number}"

    ONLINE_WITHIN = 180  # seconds: routers report every minute

    @property
    def online(self):
        from django.utils import timezone

        return bool(self.last_seen_at and (timezone.now() - self.last_seen_at).total_seconds() < self.ONLINE_WITHIN)


class SelfHealCase(TimeStampedModel):
    """One problem NetPilot is fixing by itself: what it saw, every step it took, and how it ended.

    It only ever restarts equipment and asks technicians/customers for help. It never switches anyone's internet on:
    whether someone may get online is still decided by their payment (RADIUS / the router), and customers are only
    contacted, and their routers only touched, while their plan is paid and running."""

    KIND_CHOICES = [("router_no_internet", "Customer router online but no internet"),
                    ("router_offline", "Customer router stopped reporting"),
                    ("ap_down", "Access point down")]
    STATE_CHOICES = [("working", "Fixing it"), ("fixed", "Fixed by itself"), ("escalated", "Technician job raised"),
                     ("resolved", "Back after a technician job"), ("stopped", "Stopped (plan ended or switched off)")]
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, db_index=True)
    state = models.CharField(max_length=10, choices=STATE_CHOICES, default="working", db_index=True)
    customer_router = models.ForeignKey(CustomerRouter, on_delete=models.CASCADE, null=True, blank=True, related_name="heal_cases")
    access_point = models.ForeignKey(AccessPoint, on_delete=models.CASCADE, null=True, blank=True, related_name="heal_cases")
    attempts = models.PositiveSmallIntegerField(default=0)
    last_action_at = models.DateTimeField(null=True, blank=True)
    steps = models.JSONField(default=list, blank=True)
    customers_notified = models.JSONField(default=list, blank=True, help_text="user ids told about the problem")
    work_order = models.ForeignKey("support.WorkOrder", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    ended_at = models.DateTimeField(null=True, blank=True)
    outcome = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_kind_display()} ({self.get_state_display()})"


class LoadBalance(TimeStampedModel):
    """Two or more internet links on one router (see loadbalance.py). One per router."""

    MODE_CHOICES = [("share", "Share the load"), ("backup", "Backup only")]
    STATE_CHOICES = [("off", "Off"), ("trial", "On, waiting for confirmation"), ("on", "On"), ("pending", "Waiting for the site agent")]
    router = models.OneToOneField(Router, on_delete=models.CASCADE, related_name="load_balance")
    mode = models.CharField(max_length=8, choices=MODE_CHOICES, default="share")
    links = models.JSONField(default=list, blank=True, help_text="[{port, gateway, weight}]")
    main_port = models.CharField(max_length=60, blank=True)
    state = models.CharField(max_length=8, choices=STATE_CHOICES, default="off", db_index=True)
    confirm_by = models.DateTimeField(null=True, blank=True, help_text="turned off by itself if nobody confirms by then")
    turned_on_at = models.DateTimeField(null=True, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    changed_by = models.ForeignKey("accounts.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    last_note = models.CharField(max_length=300, blank=True)
    port_setup = models.JSONField(default=dict, blank=True, help_text="'Set up this port': {port, state, previous, expires_at}")

    def __str__(self):
        return f"Load balance on {self.router} ({self.get_state_display()})"


class SiteCommand(TimeStampedModel):
    """A job for a site's edge agent that isn't a router change: run lines on an OLT, restart or stow the Starlink
    dish. The agent (on the site's LAN) collects it, does it and reports the result, like RouterCommand."""

    STATUS_CHOICES = RouterCommand.STATUS_CHOICES
    ACTIONS = ("olt_cli", "starlink_reboot", "starlink_stow", "starlink_unstow")
    node = models.ForeignKey(DistributionNode, on_delete=models.CASCADE, null=True, blank=True, related_name="site_commands")
    action = models.CharField(max_length=30)
    args = models.JSONField(default=dict, blank=True)
    key = models.CharField(max_length=120, blank=True, db_index=True, help_text="What it is about, e.g. onu:12:authorize")
    label = models.CharField(max_length=160, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="queued", db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    sent_at = models.DateTimeField(null=True, blank=True)
    done_at = models.DateTimeField(null=True, blank=True)
    result = models.JSONField(default=dict, blank=True)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return f"{self.action} {self.key} ({self.status})"


class SnmpDevice(TimeStampedModel):
    """Equipment watched over SNMP that NetPilot doesn't otherwise manage: wireless links (point-to-point / sector
    radios), switches and UPS / battery systems. Read-only: polling never changes the device."""

    KIND_CHOICES = [("wireless_link", "Wireless link (PTP / sector)"), ("switch", "Switch"), ("ups", "UPS / battery"),
                    ("other", "Other device")]
    PROFILE_CHOICES = [("ubiquiti_airmax", "Ubiquiti airMAX (airFiber / NanoBeam / LiteBeam / PowerBeam / Rocket)"),
                       ("mikrotik_wireless", "MikroTik wireless (wAP / LHG / SXT / NetMetal)"),
                       ("generic_wireless", "Other wireless (Cambium, Mimosa, Tenda…)"),
                       ("switch", "Managed switch (any brand)"), ("ups_standard", "UPS (standard UPS-MIB)"),
                       ("ups_apc", "APC UPS (network card)"), ("generic", "Any SNMP device")]
    REACH_CHOICES = [("agent", "Through the site agent (behind Starlink)"), ("direct", "Directly from NetPilot")]
    name = models.CharField(max_length=100)
    kind = models.CharField(max_length=15, choices=KIND_CHOICES, default="wireless_link")
    profile = models.CharField(max_length=20, choices=PROFILE_CHOICES, default="generic")
    node = models.ForeignKey(DistributionNode, on_delete=models.SET_NULL, null=True, blank=True, related_name="snmp_devices",
                             help_text="Site — its agent polls the device")
    router = models.ForeignKey(Router, on_delete=models.SET_NULL, null=True, blank=True, related_name="snmp_devices",
                               help_text="Router it hangs off (optional)")
    reach = models.CharField(max_length=6, choices=REACH_CHOICES, default="agent")
    host = models.CharField(max_length=120, help_text="Device address (LAN IP for the site agent)")
    snmp_port = models.PositiveIntegerField(default=161)
    _community = models.TextField(blank=True, db_column="community")
    extra_oids = models.JSONField(default=dict, blank=True, help_text='Extra readings: {"Label": "1.3.6..."}')
    link_peer = models.CharField(max_length=100, blank=True, help_text="Wireless link: the far end (e.g. 'Tower B')")
    signal_alert_dbm = models.FloatField(default=-70, help_text="Wireless: warn when the signal is weaker than this")
    battery_alert_percent = models.FloatField(default=40, help_text="UPS: warn when charge falls below this")
    monitoring_enabled = models.BooleanField(default=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="unknown")
    readings = models.JSONField(default=dict, blank=True)
    problem = models.CharField(max_length=200, blank=True)
    last_error = models.CharField(max_length=255, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    is_demo = models.BooleanField(default=False)

    class Meta:
        ordering = ["kind", "name"]

    def __str__(self):
        return self.name

    @property
    def community(self):
        return decrypt_value(self._community)

    @community.setter
    def community(self, value):
        self._community = encrypt_value(value)


class ConfigTemplate(TimeStampedModel):
    """Standard RouterOS settings written once and sent to many routers (DNS, NTP, firewall, SNMP, queues…)."""

    name = models.CharField(max_length=100, unique=True)
    description = models.CharField(max_length=255, blank=True)
    body = models.TextField(help_text="RouterOS commands, one per line (as typed in Winbox → New Terminal)")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class DeviceStatusChange(models.Model):
    """Every time a router or Starlink dish changes status — the uptime report is worked out from these."""
    KIND_CHOICES = [("router", "MikroTik router"), ("starlink", "Starlink dish")]
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    object_id = models.PositiveIntegerField()
    name = models.CharField(max_length=100)
    status = models.CharField(max_length=20)
    is_demo = models.BooleanField(default=False)
    at = models.DateTimeField(db_index=True)

    class Meta:
        indexes = [models.Index(fields=["kind", "object_id", "at"])]
        ordering = ["at", "id"]


class PPPoEReconnect(models.Model):
    """A home customer's router started a new connection (it dropped and came back)."""
    account = models.ForeignKey(PPPoEAccount, on_delete=models.CASCADE, related_name="reconnects")
    router = models.ForeignKey(Router, on_delete=models.SET_NULL, null=True, blank=True)
    at = models.DateTimeField(db_index=True)
    was_up_seconds = models.PositiveIntegerField(null=True, blank=True, help_text="How long the previous connection lasted")

    class Meta:
        ordering = ["-at"]
