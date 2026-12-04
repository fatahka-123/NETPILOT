from rest_framework import serializers

from apps.core.api import model_serializer

from .models import (VLAN, AccessPoint, AgentToken, AlertRule, ConfigChange, ConnectionEvent, DistributionNode,
                     IncidentUpdate, MetricSample, NetworkAlert, NetworkIncident, NetworkInterface, PPPoEAccount,
                     ProvisioningJob, RadiusAccount, Router, StarlinkTerminal, Subnet, UsageRecord)

DistributionNodeSerializer = model_serializer(DistributionNode)
StarlinkTerminalSerializer = model_serializer(StarlinkTerminal, read_only=("status", "last_seen_at", "latest_metrics", "unavailable_metrics"))
AccessPointSerializer = model_serializer(AccessPoint)
NetworkInterfaceSerializer = model_serializer(NetworkInterface)
VLANSerializer = model_serializer(VLAN)
SubnetSerializer = model_serializer(Subnet)
MetricSampleSerializer = model_serializer(MetricSample)
UsageRecordSerializer = model_serializer(UsageRecord)
ConnectionEventSerializer = model_serializer(ConnectionEvent)
AlertRuleSerializer = model_serializer(AlertRule)
NetworkAlertSerializer = model_serializer(NetworkAlert, read_only=("acknowledged_by", "resolved_at"))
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
