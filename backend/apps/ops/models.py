"""Operations tools: everything an ISP runs day to day that isn't billing or the network core.

Selling (block list, voucher agents, paid device passes, loyalty), keeping customers whole (outage compensation,
bulk changes), messaging (groups, schedules), routers (config backups), fibre (map, OLT, TR-069 devices), field
work (technician tracking), the back office (stock, shop till, quotes, payroll, budgets, assets), and housekeeping
(notebook, recycle bin, site pages, M-Pesa backup phones).
"""
from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel

USER = settings.AUTH_USER_MODEL


# ------------------------------------------------------------------------------------------------ selling
class BlockedBuyer(TimeStampedModel):
    KIND_CHOICES = [("phone", "Phone number"), ("mac", "Device (MAC address)")]
    kind = models.CharField(max_length=5, choices=KIND_CHOICES)
    value = models.CharField(max_length=20, db_index=True)
    name = models.CharField(max_length=120, blank=True)
    reason = models.CharField(max_length=255)
    blocked_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        unique_together = [("kind", "value")]
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_kind_display()} {self.value}"


class VoucherAgent(TimeStampedModel):
    """A seller who buys Wi-Fi codes from a prepaid float (paid to you first) and keeps a commission."""

    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=15)
    user = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="voucher_agents")
    float_balance = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    commission_percent = models.DecimalField(max_digits=5, decimal_places=2, default=10)
    location = models.ForeignKey("hotspot.HotspotLocation", on_delete=models.SET_NULL, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    def __str__(self):
        return self.name


class AgentFloatEntry(TimeStampedModel):
    KIND_CHOICES = [("topup", "Float paid in"), ("codes", "Codes taken"), ("refund", "Float refunded"), ("adjust", "Correction")]
    agent = models.ForeignKey(VoucherAgent, on_delete=models.CASCADE, related_name="entries")
    kind = models.CharField(max_length=7, choices=KIND_CHOICES)
    amount = models.DecimalField(max_digits=12, decimal_places=2, help_text="+ adds to the float, − takes from it")
    balance_after = models.DecimalField(max_digits=12, decimal_places=2)
    reference = models.CharField(max_length=60, blank=True, help_text="M-Pesa code / receipt")
    note = models.CharField(max_length=255, blank=True)
    batch = models.ForeignKey("hotspot.VoucherBatch", on_delete=models.SET_NULL, null=True, blank=True)
    by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-created_at"]


class DeviceBinding(TimeStampedModel):
    """A paid pass for a device that can't use the sign-in page (smart TV, decoder, camera): its MAC is let through
    the hotspot until the pass ends, then removed automatically."""

    STATUS_CHOICES = [("pending", "Waiting for payment"), ("active", "Active"), ("expired", "Expired"), ("removed", "Removed")]
    location = models.ForeignKey("hotspot.HotspotLocation", on_delete=models.CASCADE, related_name="device_bindings")
    mac_address = models.CharField(max_length=17, db_index=True)
    name = models.CharField(max_length=80, blank=True, help_text="e.g. Living room TV")
    phone = models.CharField(max_length=15, blank=True)
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT)
    status = models.CharField(max_length=8, choices=STATUS_CHOICES, default="pending", db_index=True)
    starts_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    payment = models.ForeignKey("payments.Payment", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    on_router = models.BooleanField(default=False)
    created_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    access_token = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["-created_at"]


class LoyaltyAccount(TimeStampedModel):
    phone = models.CharField(max_length=15, unique=True)
    points = models.PositiveIntegerField(default=0)
    lifetime_points = models.PositiveIntegerField(default=0)
    rewards_issued = models.PositiveIntegerField(default=0)
    last_reward_at = models.DateTimeField(null=True, blank=True)


# ------------------------------------------------------------------------------------------------ keeping customers whole
class CompensationRun(TimeStampedModel):
    STATUS_CHOICES = [("preview", "Preview"), ("applied", "Applied"), ("dismissed", "Dismissed")]
    SERVICE_CHOICES = [("all", "All"), ("pppoe", "Home (PPPoE)"), ("static", "Static IP"), ("hotspot", "Hotspot codes")]
    outage_start = models.DateTimeField()
    outage_end = models.DateTimeField()
    service_type = models.CharField(max_length=8, choices=SERVICE_CHOICES, default="all")
    router = models.ForeignKey("network.Router", on_delete=models.SET_NULL, null=True, blank=True)
    product = models.ForeignKey("catalog.Product", on_delete=models.SET_NULL, null=True, blank=True)
    minutes = models.PositiveIntegerField()
    reason = models.CharField(max_length=255)
    affected = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="preview")
    applied_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    applied_at = models.DateTimeField(null=True, blank=True)
    notify = models.BooleanField(default=False, help_text="SMS each affected customer their new end time")
    skip_offline_days = models.PositiveSmallIntegerField(default=0, help_text="Skip routers not seen for this many days (0 = don't skip)")
    skipped = models.JSONField(default=list, blank=True)
    drafted_automatically = models.BooleanField(default=False, help_text="Prepared by NetPilot after a router outage, waiting for approval")
    source_alert = models.ForeignKey("network.NetworkAlert", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-created_at"]


class BulkChange(TimeStampedModel):
    KIND_CHOICES = [("expiry", "Change expiry dates"), ("plan", "Change plan"), ("router", "Move to another router"),
                    ("transfer", "Transfer router"), ("delete_all", "Delete ALL users"), ("mass_delete", "Mass delete users"),
                    ("makegood", "Outage make-good days"), ("undo", "Undo of a bulk change")]
    UNDOABLE = ("expiry", "plan", "router", "transfer", "makegood")
    kind = models.CharField(max_length=12, choices=KIND_CHOICES)
    filters = models.JSONField(default=dict)
    params = models.JSONField(default=dict)
    reason = models.CharField(max_length=255)
    affected = models.PositiveIntegerField(default=0)
    details = models.JSONField(default=list, blank=True)
    # {subscription id: {"before": {...}, "after": {...}}} with package / router / pppoe_router / expires_at — what Undo puts back
    changes = models.JSONField(default=dict, blank=True)
    notified = models.PositiveIntegerField(default=0, help_text="Customers told on WhatsApp")
    undone_at = models.DateTimeField(null=True, blank=True)
    undone_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    undo_of = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-created_at"]


class ScheduledBulkChange(TimeStampedModel):
    """A bulk change set to run later (e.g. Sunday 2 am). It runs only because someone scheduled it, and the
    permission of the person who scheduled it is checked again when it runs."""

    STATUS = [("waiting", "Waiting"), ("running", "Running"), ("done", "Done"), ("failed", "Failed"), ("cancelled", "Cancelled")]
    kind = models.CharField(max_length=12)
    filters = models.JSONField(default=dict)
    params = models.JSONField(default=dict)
    reason = models.CharField(max_length=255)
    run_at = models.DateTimeField(db_index=True)
    status = models.CharField(max_length=10, choices=STATUS, default="waiting", db_index=True)
    result = models.CharField(max_length=300, blank=True)
    bulk = models.ForeignKey(BulkChange, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    cancelled_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["run_at"]


# ------------------------------------------------------------------------------------------------ messaging
class SmsGroup(TimeStampedModel):
    name = models.CharField(max_length=80, unique=True)
    phones = models.TextField(blank=True, help_text="One phone number per line")
    description = models.CharField(max_length=255, blank=True)

    def phone_list(self):
        from apps.accounts.validators import normalize_ke_phone

        out = []
        for line in (self.phones or "").replace(",", "\n").splitlines():
            p = line.strip()
            if p:
                try:
                    out.append(normalize_ke_phone(p))
                except Exception:  # noqa: BLE001
                    continue
        return list(dict.fromkeys(out))

    def __str__(self):
        return self.name


class MessageJob(TimeStampedModel):
    """A message to many people: now or at a set time, to a group, a package, a router or a plan status."""

    TARGET_CHOICES = [("all", "All customers"), ("active", "Active plans"), ("expired", "Expired plans"),
                      ("package", "Customers on a package"), ("router", "Customers on a router"), ("group", "SMS group"),
                      ("hotspot", "Hotspot buyers (last 30 days)"), ("phones", "Typed phone numbers")]
    STATUS_CHOICES = [("scheduled", "Scheduled"), ("sending", "Sending"), ("sent", "Sent"), ("cancelled", "Cancelled"), ("failed", "Failed")]
    target = models.CharField(max_length=8, choices=TARGET_CHOICES)
    product = models.ForeignKey("catalog.Product", on_delete=models.SET_NULL, null=True, blank=True)
    router = models.ForeignKey("network.Router", on_delete=models.SET_NULL, null=True, blank=True)
    group = models.ForeignKey(SmsGroup, on_delete=models.SET_NULL, null=True, blank=True)
    phones = models.TextField(blank=True)
    channel = models.CharField(max_length=10, default="sms", choices=[("sms", "SMS"), ("whatsapp", "WhatsApp")])
    body = models.TextField()
    send_at = models.DateTimeField(db_index=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="scheduled", db_index=True)
    recipients = models.PositiveIntegerField(default=0)
    sent_count = models.PositiveIntegerField(default=0)
    failed_count = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-send_at"]


# ------------------------------------------------------------------------------------------------ routers & fibre
class RouterConfigBackup(TimeStampedModel):
    router = models.ForeignKey("network.Router", on_delete=models.CASCADE, related_name="config_backups")
    ok = models.BooleanField(default=True)
    sections = models.PositiveSmallIntegerField(default=0)
    data = models.JSONField(default=dict, blank=True)
    error = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]


class FiberNode(TimeStampedModel):
    KIND_CHOICES = [("pop", "POP / site"), ("olt", "OLT"), ("closure", "Splice closure"), ("splitter", "Splitter"),
                    ("odb", "Distribution box (ODB)"), ("pole", "Pole"), ("customer", "Customer drop")]
    kind = models.CharField(max_length=8, choices=KIND_CHOICES)
    name = models.CharField(max_length=100)
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    ports = models.PositiveSmallIntegerField(null=True, blank=True)
    ports_used = models.PositiveSmallIntegerField(default=0)
    notes = models.CharField(max_length=255, blank=True)


class FiberRoute(TimeStampedModel):
    KIND_CHOICES = [("trunk", "Trunk / backbone"), ("distribution", "Distribution"), ("drop", "Drop to customer")]
    name = models.CharField(max_length=100)
    kind = models.CharField(max_length=12, choices=KIND_CHOICES, default="distribution")
    coordinates = models.JSONField(default=list, help_text="[[lat, lng], …]")
    cores = models.PositiveSmallIntegerField(default=12)
    from_node = models.ForeignKey(FiberNode, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    to_node = models.ForeignKey(FiberNode, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    customer = models.ForeignKey("customers.Customer", on_delete=models.SET_NULL, null=True, blank=True)
    length_m = models.PositiveIntegerField(default=0)
    cut_suspected_at = models.DateTimeField(null=True, blank=True, help_text="Fibre cut finder: boxes beyond this cable went dark")
    cut_incident = models.ForeignKey("network.NetworkIncident", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")


class OpticalUnit(TimeStampedModel):
    """A fibre customer box (ONU/ONT), from SmartOLT or added by hand."""

    STATUS_CHOICES = [("online", "Online"), ("offline", "Offline"), ("los", "Fibre cut (LOS)"), ("waiting", "Waiting to be authorised")]
    serial = models.CharField(max_length=40, unique=True)
    olt_name = models.CharField(max_length=80, blank=True)
    port = models.CharField(max_length=30, blank=True)
    model = models.CharField(max_length=60, blank=True)
    status = models.CharField(max_length=8, choices=STATUS_CHOICES, default="waiting")
    rx_power = models.FloatField(null=True, blank=True)
    tx_power = models.FloatField(null=True, blank=True)
    vlan = models.PositiveIntegerField(null=True, blank=True)
    profile = models.CharField(max_length=60, blank=True)
    customer = models.ForeignKey("customers.Customer", on_delete=models.SET_NULL, null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    authorized_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    olt = models.ForeignKey("ops.OLT", on_delete=models.SET_NULL, null=True, blank=True, related_name="onus")
    onu_id = models.PositiveIntegerField(null=True, blank=True, help_text="ONU number on its PON port")
    onu_type = models.CharField(max_length=60, blank=True, help_text="ONU type / profile name on the OLT")
    mode = models.CharField(max_length=8, choices=[("bridge", "Bridge (customer router does PPPoE)"), ("router", "Router (ONU does PPPoE)")],
                            default="bridge")
    external_id = models.CharField(max_length=80, blank=True, help_text="SmartOLT's id for this ONU")
    job_state = models.CharField(max_length=10, blank=True, help_text="Last OLT job: waiting / done / failed")
    job_detail = models.TextField(blank=True)
    job_at = models.DateTimeField(null=True, blank=True)
    fiber_node = models.ForeignKey("ops.FiberNode", on_delete=models.SET_NULL, null=True, blank=True, related_name="onus",
                                   help_text="The distribution box / splitter this box is fed from (for the fibre cut finder)")


class OLT(TimeStampedModel):
    """An Optical Line Terminal watched over SNMP (read-only) through the MikroTik router (BNG) in front of it."""

    BRAND_CHOICES = [("vsol", "V-SOL"), ("huawei", "Huawei"), ("zte", "ZTE"), ("tenda", "Tenda"), ("hioso", "HiOSO"), ("generic", "Generic")]
    STATUS_CHOICES = [("unknown", "Not checked yet"), ("online", "Online"), ("offline", "Not answering")]
    name = models.CharField(max_length=100)
    brand = models.CharField(max_length=10, choices=BRAND_CHOICES, default="generic")
    model = models.CharField(max_length=60, blank=True)
    serial_number = models.CharField(max_length=80, blank=True)
    router = models.ForeignKey("network.Router", on_delete=models.PROTECT, related_name="olts", help_text="The BNG router in front of the OLT")
    node = models.ForeignKey("network.DistributionNode", on_delete=models.SET_NULL, null=True, blank=True, related_name="olts",
                             help_text="Branch / site")
    target_host = models.CharField(max_length=120, blank=True, help_text="Address NetPilot polls — blank = the router's address")
    internal_port = models.PositiveIntegerField(default=161, help_text="SNMP port on the OLT itself")
    external_port = models.PositiveIntegerField(null=True, blank=True, help_text="Port on the router forwarded to the OLT")
    public_address = models.CharField(max_length=120, blank=True, help_text="Optional: poll this directly (host or host:port)")
    lan_ip = models.GenericIPAddressField(help_text="The OLT's address on the router's LAN")
    snmp_version = models.CharField(max_length=3, choices=[("v2c", "v2c"), ("v3", "v3")], default="v2c")
    _community = models.TextField(blank=True, db_column="community")
    v3_username = models.CharField(max_length=64, blank=True)
    onu_status_oid = models.CharField(max_length=120, blank=True, help_text="Override: OID table of ONU states")
    onu_online_value = models.IntegerField(null=True, blank=True, help_text="Override: the state value that means online")
    monitoring_enabled = models.BooleanField(default=True)
    status = models.CharField(max_length=8, choices=STATUS_CHOICES, default="unknown")
    last_seen_at = models.DateTimeField(null=True, blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=255, blank=True)
    sys_name = models.CharField(max_length=120, blank=True)
    sys_descr = models.CharField(max_length=255, blank=True)
    uptime_seconds = models.BigIntegerField(null=True, blank=True)
    onus_total = models.PositiveIntegerField(null=True, blank=True)
    onus_online = models.PositiveIntegerField(null=True, blank=True)
    forward_set_at = models.DateTimeField(null=True, blank=True)
    # Configuring ONUs (authorise, remove, restart, read signal) through the OLT's command line
    MANAGE_CHOICES = [("cli", "OLT command line (via the site agent)"), ("smartolt", "SmartOLT"), ("none", "Watch only")]
    manage_via = models.CharField(max_length=8, choices=MANAGE_CHOICES, default="cli")
    cli_protocol = models.CharField(max_length=6, choices=[("telnet", "Telnet"), ("ssh", "SSH")], default="telnet")
    cli_port = models.PositiveIntegerField(default=23)
    cli_username = models.CharField(max_length=64, blank=True)
    _cli_password = models.TextField(blank=True, db_column="cli_password")
    _enable_password = models.TextField(blank=True, db_column="enable_password")
    gpon_frame = models.PositiveSmallIntegerField(default=0, help_text="Huawei frame / ZTE rack (usually 0 / 1)")
    default_vlan = models.PositiveIntegerField(default=100)
    line_profile = models.CharField(max_length=60, blank=True, help_text="Huawei ont-lineprofile-id / ZTE tcont profile / V-SOL profile")
    service_profile = models.CharField(max_length=60, blank=True, help_text="Huawei ont-srvprofile-id")
    gemport = models.PositiveSmallIntegerField(default=1)
    cli_templates = models.JSONField(default=dict, blank=True, help_text="Your own command lines per job (overrides)")
    smartolt_olt_id = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["router", "external_port"], name="olt_unique_router_port")]

    def __str__(self):
        return self.name

    @property
    def community(self):
        from apps.core.crypto import decrypt_value

        return decrypt_value(self._community)

    @community.setter
    def community(self, value):
        from apps.core.crypto import encrypt_value

        self._community = encrypt_value(value)

    @property
    def cli_password(self):
        from apps.core.crypto import decrypt_value

        return decrypt_value(self._cli_password)

    @cli_password.setter
    def cli_password(self, value):
        from apps.core.crypto import encrypt_value

        self._cli_password = encrypt_value(value)

    @property
    def enable_password(self):
        from apps.core.crypto import decrypt_value

        return decrypt_value(self._enable_password)

    @enable_password.setter
    def enable_password(self, value):
        from apps.core.crypto import encrypt_value

        self._enable_password = encrypt_value(value)


class ManagedDevice(TimeStampedModel):
    """A customer router managed over TR-069 (GenieACS)."""

    serial = models.CharField(max_length=60, unique=True)
    model = models.CharField(max_length=80, blank=True)
    manufacturer = models.CharField(max_length=60, blank=True)
    ssid = models.CharField(max_length=64, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    rx_power = models.FloatField(null=True, blank=True)
    tx_power = models.FloatField(null=True, blank=True)
    firmware = models.CharField(max_length=60, blank=True)
    online = models.BooleanField(default=False)
    last_inform_at = models.DateTimeField(null=True, blank=True)
    customer = models.ForeignKey("customers.Customer", on_delete=models.SET_NULL, null=True, blank=True)
    pppoe_username = models.CharField(max_length=64, blank=True)
    pending = models.JSONField(default=list, blank=True, help_text="Changes waiting for the device's next check-in")
    acs_id = models.CharField(max_length=200, blank=True, help_text="The router's id in GenieACS")
    acs_root = models.CharField(max_length=24, blank=True, help_text="InternetGatewayDevice (TR-098) or Device (TR-181)")
    welcomed_at = models.DateTimeField(null=True, blank=True, help_text="New-router setup done (or checked) at")
    welcome_note = models.CharField(max_length=200, blank=True)


class AcsSignalReading(models.Model):
    """Fibre light level of a TR-069 customer router, kept to spot ones getting weaker week by week."""

    device = models.ForeignKey(ManagedDevice, on_delete=models.CASCADE, related_name="signal_readings")
    rx_power = models.FloatField()
    at = models.DateTimeField(db_index=True)

    class Meta:
        ordering = ["-at"]


class TechnicianLocation(models.Model):
    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="locations")
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    accuracy_m = models.FloatField(null=True, blank=True)
    work_order = models.ForeignKey("support.WorkOrder", on_delete=models.SET_NULL, null=True, blank=True)
    recorded_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-recorded_at"]


# ------------------------------------------------------------------------------------------------ back office
class StockMovement(TimeStampedModel):
    KIND_CHOICES = [("in", "Stock in"), ("out", "Stock out"), ("sale", "Sold at the till"), ("adjust", "Count correction"),
                    ("transfer", "Moved to another place")]
    item = models.ForeignKey("coverage.InventoryItem", on_delete=models.CASCADE, related_name="movements")
    kind = models.CharField(max_length=8, choices=KIND_CHOICES)
    quantity = models.IntegerField(help_text="+ in, − out")
    balance_after = models.IntegerField()
    reason = models.CharField(max_length=255, blank=True)
    to_location = models.CharField(max_length=120, blank=True)
    by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-created_at"]


class PurchaseOrder(TimeStampedModel):
    STATUS_CHOICES = [("draft", "Draft"), ("ordered", "Ordered"), ("received", "Received"), ("cancelled", "Cancelled")]
    number = models.CharField(max_length=20, unique=True)
    supplier = models.ForeignKey("payments.Supplier", on_delete=models.SET_NULL, null=True, blank=True)
    status = models.CharField(max_length=9, choices=STATUS_CHOICES, default="draft")
    lines = models.JSONField(default=list, help_text='[{"item": id, "name": "", "quantity": 1, "unit_cost": 0}]')
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    notes = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    received_at = models.DateTimeField(null=True, blank=True)


class Asset(TimeStampedModel):
    STATUS_CHOICES = [("active", "In use"), ("maintenance", "Being repaired"), ("retired", "Retired"), ("disposed", "Disposed")]
    name = models.CharField(max_length=120)
    tag = models.CharField(max_length=40, blank=True)
    category = models.CharField(max_length=60, blank=True)
    purchase_cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    purchase_date = models.DateField(null=True, blank=True)
    useful_life_years = models.PositiveSmallIntegerField(default=3)
    location = models.CharField(max_length=120, blank=True)
    assigned_to = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    status = models.CharField(max_length=11, choices=STATUS_CHOICES, default="active")
    warranty_until = models.DateField(null=True, blank=True)
    notes = models.CharField(max_length=255, blank=True)


class Budget(TimeStampedModel):
    month = models.DateField(help_text="First day of the month")
    category = models.CharField(max_length=15)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        unique_together = [("month", "category")]


class RecurringExpense(TimeStampedModel):
    PERIOD_CHOICES = [("daily", "Daily"), ("weekly", "Weekly"), ("monthly", "Monthly"), ("quarterly", "Quarterly"), ("yearly", "Yearly")]
    title = models.CharField(max_length=150)
    category = models.CharField(max_length=15, default="other")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    period = models.CharField(max_length=9, choices=PERIOD_CHOICES, default="monthly")
    next_due = models.DateField()
    supplier = models.ForeignKey("payments.Supplier", on_delete=models.SET_NULL, null=True, blank=True)
    is_active = models.BooleanField(default=True)


class ShopSale(TimeStampedModel):
    METHOD_CHOICES = [("cash", "Cash"), ("mpesa", "M-Pesa"), ("split", "Cash + M-Pesa")]
    STATUS_CHOICES = [("paid", "Paid"), ("waiting", "Waiting for M-Pesa"), ("void", "Cancelled")]
    number = models.CharField(max_length=20, unique=True)
    customer_name = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=15, blank=True)
    lines = models.JSONField(default=list)
    total = models.DecimalField(max_digits=12, decimal_places=2)
    method = models.CharField(max_length=6, choices=METHOD_CHOICES, default="cash")
    cash_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    mobile_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    mobile_reference = models.CharField(max_length=40, blank=True)
    status = models.CharField(max_length=8, choices=STATUS_CHOICES, default="paid")
    payment = models.ForeignKey("payments.Payment", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    cashier = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-created_at"]


class CashDrawerDay(TimeStampedModel):
    day = models.DateField(unique=True)
    opening_cash = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    counted_cash = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    expected_cash = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    difference = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    notes = models.CharField(max_length=255, blank=True)
    closed_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")


class Quote(TimeStampedModel):
    STATUS_CHOICES = [("draft", "Draft"), ("sent", "Sent"), ("accepted", "Accepted"), ("rejected", "Rejected"), ("expired", "Expired")]
    number = models.CharField(max_length=20, unique=True)
    client_name = models.CharField(max_length=150)
    client_phone = models.CharField(max_length=15, blank=True)
    client_email = models.EmailField(blank=True)
    customer = models.ForeignKey("customers.Customer", on_delete=models.SET_NULL, null=True, blank=True)
    lines = models.JSONField(default=list, help_text='[{"description": "", "quantity": 1, "unit_price": 0}]')
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    status = models.CharField(max_length=8, choices=STATUS_CHOICES, default="draft")
    valid_until = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")


class StaffPayProfile(TimeStampedModel):
    user = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=15, help_text="M-Pesa number")
    role = models.CharField(max_length=60, blank=True)
    usual_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.name


class SalaryPayment(TimeStampedModel):
    """Pay requested by finance, approved and sent by someone else (owner) — never by the same person."""

    STATUS_CHOICES = [("requested", "Waiting for approval"), ("sent", "Sent by M-Pesa"), ("paid_manual", "Paid another way"),
                      ("failed", "Failed"), ("rejected", "Rejected")]
    profile = models.ForeignKey(StaffPayProfile, on_delete=models.PROTECT, related_name="payments")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    period = models.CharField(max_length=30, blank=True, help_text="e.g. November 2026")
    status = models.CharField(max_length=11, choices=STATUS_CHOICES, default="requested", db_index=True)
    requested_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    approved_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    reference = models.CharField(max_length=60, blank=True)
    note = models.CharField(max_length=255, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


# ------------------------------------------------------------------------------------------------ housekeeping
class StaffNote(TimeStampedModel):
    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="staff_notes")
    title = models.CharField(max_length=150)
    body = models.TextField(blank=True)
    pinned = models.BooleanField(default=False)

    class Meta:
        ordering = ["-pinned", "-updated_at"]


class DeletedRecord(TimeStampedModel):
    model_label = models.CharField(max_length=80, db_index=True)
    object_id = models.CharField(max_length=40)
    summary = models.CharField(max_length=255)
    data = models.TextField()
    deleted_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    restored_at = models.DateTimeField(null=True, blank=True)
    restored_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-created_at"]


class SitePage(TimeStampedModel):
    """Editable public pages: registration info, how to buy a voucher, terms, privacy, announcements."""

    slug = models.SlugField(unique=True)
    title = models.CharField(max_length=150)
    body = models.TextField(blank=True, help_text="Plain text; blank lines start new paragraphs")
    is_published = models.BooleanField(default=True)

    def __str__(self):
        return self.title


class SmsForwarder(TimeStampedModel):
    """A phone that forwards its M-Pesa "payment received" messages, so payments still work when Safaricom's
    prompt (STK) is down and customers use Send Money / Till instead."""

    name = models.CharField(max_length=80)
    till_or_number = models.CharField(max_length=20, help_text="The number/till customers send money to")
    token_hash = models.CharField(max_length=128)
    is_active = models.BooleanField(default=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")


class ForwardedPayment(TimeStampedModel):
    STATUS_CHOICES = [("matched", "Matched and given service"), ("unmatched", "No order found"), ("review", "Needs checking"),
                      ("duplicate", "Already used")]
    forwarder = models.ForeignKey(SmsForwarder, on_delete=models.SET_NULL, null=True, related_name="payments")
    receipt = models.CharField(max_length=20, unique=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    phone = models.CharField(max_length=15, blank=True)
    payer_name = models.CharField(max_length=120, blank=True)
    raw = models.TextField()
    status = models.CharField(max_length=9, choices=STATUS_CHOICES)
    payment = models.ForeignKey("payments.Payment", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-created_at"]


class SentReminder(models.Model):
    """Remembers one-off messages already sent (unpaid reminder, 70% data used, time almost up) so none repeats."""

    key = models.CharField(max_length=120, unique=True)
    sent_at = models.DateTimeField(auto_now_add=True)


# ------------------------------------------------------------------------------------------------ fair usage per customer
FUP_UNITS = [("MB", "MB"), ("GB", "GB"), ("TB", "TB")]
FUP_PERIODS = [("day", "Per day"), ("7d", "Per 7 days"), ("30d", "Per 30 days")]


class FupProfile(TimeStampedModel):
    """A reusable fair-usage rule: after <limit> in a period, the customer runs at a slower plan's speed until the
    period starts afresh (daily at midnight; 7/30 days counted from the recharge date)."""

    name = models.CharField(max_length=80, unique=True)
    limit_value = models.DecimalField(max_digits=10, decimal_places=2)
    unit = models.CharField(max_length=2, choices=FUP_UNITS, default="GB")
    period = models.CharField(max_length=3, choices=FUP_PERIODS, default="day")
    switch_plan = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+",
                                    help_text="The slower plan whose speed applies once the limit is used up")
    note = models.CharField(max_length=200, blank=True)
    router = models.ForeignKey("network.Router", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    service_type = models.CharField(max_length=8, blank=True, choices=[("hotspot", "Hotspot"), ("pppoe", "PPPOE"), ("static", "Static")])
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class CustomerFup(TimeStampedModel):
    MODES = [("follow", "Follow plan FUP (default)"), ("profile", "Use a FUP profile"), ("custom", "Custom limit for this customer")]
    customer = models.OneToOneField("customers.Customer", on_delete=models.CASCADE, related_name="fup_policy")
    mode = models.CharField(max_length=8, choices=MODES, default="follow")
    profile = models.ForeignKey(FupProfile, on_delete=models.SET_NULL, null=True, blank=True)
    limit_value = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    unit = models.CharField(max_length=2, choices=FUP_UNITS, default="GB")
    period = models.CharField(max_length=3, choices=FUP_PERIODS, default="day")
    switch_plan = models.ForeignKey("catalog.Product", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")


class HotspotPause(TimeStampedModel):
    """The hotspot login page switched off on a router (everyone there gets internet without paying). Owner only,
    always with a reason and a timer: it comes back on by itself, and a red notice shows until it does."""

    router = models.OneToOneField("network.Router", on_delete=models.CASCADE, related_name="hotspot_pause")
    until = models.DateTimeField()
    reason = models.CharField(max_length=255)
    paused_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")


class OnuSignalReading(models.Model):
    """Each time a fibre box's light level is read: kept so a line that slowly gets weaker is noticed early."""
    onu = models.ForeignKey(OpticalUnit, on_delete=models.CASCADE, related_name="signal_readings")
    rx_power = models.FloatField()
    tx_power = models.FloatField(null=True, blank=True)
    at = models.DateTimeField(db_index=True)

    class Meta:
        ordering = ["-at"]


class SparePlan(TimeStampedModel):
    """How many spares to keep for one equipment model, and how many are on the shelf."""
    kind = models.CharField(max_length=20, help_text="Device type, e.g. router, starlink, access_point")
    model = models.CharField(max_length=80)
    keep = models.PositiveSmallIntegerField(default=1, help_text="Spares to keep on the shelf")
    in_stock = models.PositiveSmallIntegerField(default=0, help_text="Spares on the shelf (when not linked to Stock & assets)")
    stock_item = models.ForeignKey("coverage.InventoryItem", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                                   help_text="Optional: read the count from this Stock & assets item instead")
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["kind", "model"], name="one_spare_plan_per_model")]
