from rest_framework import serializers

from apps.core.api import UserByContactField, model_serializer

from .models import (Camera, CameraAccessGrant, CameraAccessLog, Recording, SecurityCheck, SecurityDevice, SecurityEvent,
                     SecurityIncidentReport, SecuritySite)

SecuritySiteSerializer = model_serializer(SecuritySite)
SecurityDeviceSerializer = model_serializer(SecurityDevice)
SecurityEventSerializer = model_serializer(SecurityEvent)
CameraAccessGrantSerializer = model_serializer(CameraAccessGrant, read_only=("granted_by",), extra={"user": UserByContactField(), "user_name": serializers.CharField(source="user.get_full_name", read_only=True)})
CameraAccessLogSerializer = model_serializer(CameraAccessLog)
RecordingSerializer = model_serializer(Recording, exclude=["object_key"])
SecurityCheckSerializer = model_serializer(SecurityCheck)
SecurityIncidentReportSerializer = model_serializer(SecurityIncidentReport, read_only=("customer", "status", "ticket"))


class CameraSerializer(serializers.ModelSerializer):
    stream_url = serializers.CharField(write_only=True, required=False, allow_blank=True)

    class Meta:
        model = Camera
        exclude = ["_stream_url"]

    def _save(self, instance, data):
        url = data.pop("stream_url", None)
        for k, v in data.items():
            setattr(instance, k, v)
        if url:
            instance.stream_url = url
        instance.save()
        return instance

    def create(self, data):
        return self._save(Camera(), data)

    def update(self, instance, data):
        return self._save(instance, data)
