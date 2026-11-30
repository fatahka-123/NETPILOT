from rest_framework import serializers

from apps.core.api import model_serializer

from .models import DiagnosticReport, HealthScoreSnapshot, SpeedTest, TestServer

TestServerSerializer = model_serializer(TestServer)
DiagnosticReportSerializer = model_serializer(DiagnosticReport)
HealthScoreSnapshotSerializer = model_serializer(HealthScoreSnapshot)


class SpeedTestSerializer(serializers.ModelSerializer):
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
