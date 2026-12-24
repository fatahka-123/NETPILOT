from rest_framework import serializers

from apps.core.api import model_serializer

from .models import (VLAN, AccessPoint, AgentToken, APController, AlertRule, ConfigChange, ConnectionEvent, DistributionNode,
                     IncidentUpdate, MetricSample, NetworkAlert, NetworkIncident, NetworkInterface, PPPoEAccount,
                     ProvisioningJob, RadiusAccount, Router, StarlinkTerminal, Subnet, UsageRecord)

DistributionNodeSerializer = model_serializer(DistributionNode)
StarlinkTerminalSerializer = model_serializer(StarlinkTerminal, read_only=("status", "last_seen_at", "latest_metrics", "unavailable_metrics"))


class AccessPointSerializer(serializers.ModelSerializer):
    """Readings (status, devices, ping…) come only from monitoring; people set what it is and where it's plugged in."""

    router_name = serializers.CharField(source="router.name", read_only=True, default=None)
    location_name = serializers.CharField(source="location.name", read_only=True, default=None)
    controller_name = serializers.CharField(source="controller.name", read_only=True, default=None)
    vendor_label = serializers.CharField(source="get_vendor_display", read_only=True)
    purpose_label = serializers.CharField(source="get_purpose_display", read_only=True)
    load_percent = serializers.SerializerMethodField()
    can_restart = serializers.SerializerMethodField()
    serves = serializers.SerializerMethodField()

    class Meta:
        model = AccessPoint
        fields = "__all__"
        read_only_fields = ["public_id", "created_at", "updated_at", "is_demo", "status", "last_seen_at", "connected_clients",
                            "ping_ms", "uptime_seconds", "firmware", "checked_via", "last_checked_at", "last_error",
                            "offline_since", "restarted_at"]

    def get_load_percent(self, obj):
        return round(100 * obj.connected_clients / obj.max_clients) if obj.max_clients else None

    def get_can_restart(self, obj):
        from .ap_monitor import can_restart

        return can_restart(obj)

    def get_serves(self, obj):
        from .ap_monitor import affected_customers

        homes, wifi = affected_customers(obj)
        return {"home_customers": homes, "wifi_users_now": wifi}

    def validate(self, attrs):
        ctrl = attrs.get("controller", getattr(self.instance, "controller", None))
        vendor = attrs.get("vendor", getattr(self.instance, "vendor", ""))
        if ctrl and vendor and ctrl.vendor != vendor:
            raise serializers.ValidationError({"controller": f"That controller is for {ctrl.get_vendor_display()} access points."})
        return attrs


class APControllerSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=False, allow_blank=True, style={"input_type": "password"})
    admin_password = serializers.CharField(write_only=True, required=False, allow_blank=True)
    wan_password = serializers.CharField(write_only=True, required=False, allow_blank=True)
    has_password = serializers.SerializerMethodField()
    has_admin_password = serializers.SerializerMethodField()
    has_wan_password = serializers.SerializerMethodField()
    vendor_label = serializers.CharField(source="get_vendor_display", read_only=True)
    access_points = serializers.SerializerMethodField()

    class Meta:
        model = APController
        exclude = ["_password", "_admin_password", "_wan_password"]
        read_only_fields = ["public_id", "created_at", "updated_at", "is_demo", "last_ok_at", "last_error"]

    def get_has_password(self, obj):
        return bool(obj._password)

    def get_has_admin_password(self, obj):
        return bool(obj._admin_password)

    def get_has_wan_password(self, obj):
        return bool(obj._wan_password)

    def validate_push_settings(self, v):
        allowed = {"ssid", "venue", "lan_network", "wan_username"}
        if not isinstance(v, dict) or set(v) - allowed:
            raise serializers.ValidationError("Unknown setting.")
        return {k: (str(x)[:120] if x is not None else "") for k, x in v.items()}

    def validate_push_steps(self, v):
        if not isinstance(v, dict) or set(v) - {"hotspot", "wan", "static", "_login"}:
            raise serializers.ValidationError("Steps must be grouped by hotspot, wan, static or _login.")
        for action, steps in v.items():
            if not isinstance(steps, list):
                raise serializers.ValidationError(f"{action}: a list of steps.")
            for st in steps:
                if not isinstance(st, dict) or not st.get("name") or st.get("method") not in ("GET", "POST", "PUT", "PATCH", "DELETE") \
                        or not str(st.get("path", "")).startswith("/"):
                    raise serializers.ValidationError(f"{action}: each step needs a name, a method (GET/POST/PUT/PATCH/DELETE) and a path starting with /.")
        return v

    def get_access_points(self, obj):
        return obj.access_points.count()

    def validate_url(self, v):
        v = v.strip().rstrip("/")
        if not (v.startswith("https://") or v.startswith("http://") or v.startswith("demo")):
            raise serializers.ValidationError("Start with https:// (e.g. https://192.168.88.5:8443).")
        return v

    SECRETS = ("password", "admin_password", "wan_password")

    def create(self, data):
        secrets = {k: data.pop(k, "") for k in self.SECRETS}
        obj = APController(**data)
        for k, v in secrets.items():
            if v:
                setattr(obj, k, v)
        obj.save()
        return obj

    def update(self, obj, data):
        secrets = {k: data.pop(k, None) for k in self.SECRETS}
        for k, v in data.items():
            setattr(obj, k, v)
        for k, v in secrets.items():
            if v:
                setattr(obj, k, v)
        obj.save()
        return obj
NetworkInterfaceSerializer = model_serializer(NetworkInterface)
VLANSerializer = model_serializer(VLAN)
SubnetSerializer = model_serializer(Subnet)
MetricSampleSerializer = model_serializer(MetricSample)
UsageRecordSerializer = model_serializer(UsageRecord)
ConnectionEventSerializer = model_serializer(ConnectionEvent)
class AlertRuleSerializer(serializers.ModelSerializer):
    CHECKED = ("cpu", "memory", "bandwidth", "latency", "packet_loss")

    class Meta:
        model = AlertRule
        fields = "__all__"

    def validate_metric(self, v):
        if v not in self.CHECKED:
            raise serializers.ValidationError("NetPilot checks CPU, memory, bandwidth (Mbps), latency (ms) and packet loss (%). "
                                              "Router offline and Starlink down are always alerted.")
        return v

    def validate_notify_roles(self, v):
        from apps.accounts.rbac import STAFF_ROLES

        v = v if isinstance(v, list) else [v] if v else []
        bad = [r for r in v if r not in STAFF_ROLES]
        if bad:
            raise serializers.ValidationError(f"Unknown role(s): {', '.join(map(str, bad))}. Use: {', '.join(sorted(STAFF_ROLES))}.")
        return v
NetworkAlertSerializer = model_serializer(NetworkAlert, read_only=("acknowledged_by", "resolved_at"), extra={
    "kind_label": serializers.CharField(source="get_kind_display", read_only=True),
    "device": serializers.SerializerMethodField(),
    "get_device": lambda self, a: (a.router.name if a.router_id else a.terminal.name if a.terminal_id
                                   else a.access_point.name if a.access_point_id else ""),
})
IncidentUpdateSerializer = model_serializer(IncidentUpdate, read_only=("author",))
ProvisioningJobSerializer = model_serializer(ProvisioningJob)
RadiusAccountSerializer = model_serializer(RadiusAccount)
ConfigChangeSerializer = model_serializer(ConfigChange, read_only=("status", "requested_by", "approved_by", "applied_at",
                                                                   "result", "requested_via_ai"))


class RouterSerializer(serializers.ModelSerializer):
    api_password = serializers.CharField(write_only=True, required=False, allow_blank=True)
    has_credentials = serializers.SerializerMethodField()

    class Meta:
        model = Router
        exclude = ["_api_password", "agent_snapshot"]  # the agent's raw report is large and lists every login
        read_only_fields = ["status", "last_seen_at", "last_poll_error", "cpu_load", "memory_used_percent", "agent_reported_at",
                            "uptime_seconds", "active_sessions", "routeros_version", "identity", "public_id", "is_demo"]

    def get_has_credentials(self, obj):
        return bool(obj.api_username and obj._api_password)

    def validate_name(self, value):
        """Two routers with the same name make alerts, reports and the RADIUS tunnel list ambiguous."""
        value = (value or "").strip()
        clash = Router.objects.filter(name__iexact=value).exclude(pk=getattr(self.instance, "pk", None))
        if clash.exists():
            raise serializers.ValidationError(f"Another router is already called {value}. Give this one its own name, e.g. {value}-2.")
        return value

    def validate_host(self, value):
        from .validators import validate_router_host

        try:
            return validate_router_host(value)
        except serializers.ValidationError as e:
            raise serializers.ValidationError(e.detail["host"])

    def _save(self, instance, validated):
        pw = validated.pop("api_password", None)
        for k, v in validated.items():
            setattr(instance, k, v)
        if pw:
            instance.api_password = pw
        instance.save()
        return instance

    def create(self, validated):
        return self._save(Router(), validated)

    def update(self, instance, validated):
        return self._save(instance, validated)


class PPPoEAccountSerializer(serializers.ModelSerializer):
    class Meta:
        model = PPPoEAccount
        exclude = ["_password"]


class NetworkIncidentSerializer(serializers.ModelSerializer):
    updates = IncidentUpdateSerializer(many=True, read_only=True)

    class Meta:
        model = NetworkIncident
        fields = "__all__"
        read_only_fields = ["reference", "customers_notified_at", "restoration_notified_at", "service_credit_applied",
                            "notify_at", "messages_held", "prewarned_at",
                            "public_id", "is_demo"]


class PublicIncidentSerializer(serializers.ModelSerializer):
    zones = serializers.SlugRelatedField(source="affected_zones", many=True, read_only=True, slug_field="name")
    updates = serializers.SerializerMethodField()

    class Meta:
        model = NetworkIncident
        fields = ["id", "reference", "title", "severity", "status", "is_planned", "started_at", "expected_resolution_at",
                  "resolved_at", "zones", "updates"]

    def get_updates(self, obj):
        return [{"status": u.status, "message": u.message, "at": u.created_at} for u in obj.updates.all()[:10]]


class AgentTokenSerializer(serializers.ModelSerializer):
    class Meta:
        model = AgentToken
        exclude = ["token_hash"]
