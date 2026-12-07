from rest_framework import serializers

from apps.core.api import model_serializer

from .models import DiagnosticReport, HealthScoreSnapshot, SpeedTest, TestServer

TestServerSerializer = model_serializer(TestServer)
DiagnosticReportSerializer = model_serializer(DiagnosticReport)
HealthScoreSnapshotSerializer = model_serializer(HealthScoreSnapshot)


class SpeedTestSerializer(serializers.ModelSerializer):
    customer_name = serializers.SerializerMethodField()
    account_number = serializers.SerializerMethodField()
    percent_of_plan = serializers.SerializerMethodField()
    tested_by = serializers.SerializerMethodField()

    def _customer(self, obj):
        return obj.subscription.customer if obj.subscription_id else getattr(obj.user, "customer", None)

    def get_customer_name(self, obj):
        c = self._customer(obj)
        return c.display_name if c else None

    def get_account_number(self, obj):
        c = self._customer(obj)
        return c.account_number if c else None

    def get_percent_of_plan(self, obj):
        return round(obj.download_mbps / obj.package_download_mbps * 100) if obj.package_download_mbps else None

    def get_tested_by(self, obj):
        return (obj.user.get_full_name() or obj.user.email) if obj.user_id else None

    class Meta:
        model = SpeedTest
        fields = "__all__"
        read_only_fields = ["user", "subscription", "client_ip", "user_agent", "package_download_mbps", "result_interpretation",
                            "public_id", "is_demo"]

    def validate(self, data):
        for f, mx in (("download_mbps", 10000), ("upload_mbps", 10000), ("latency_ms", 60000)):
            if not 0 <= data[f] <= mx:
                raise serializers.ValidationError({f: "Out of range."})
        return data
