from rest_framework import serializers

from .api import model_serializer
from .models import (Announcement, Attachment, AuditLog, CompanyProfile, DataRetentionPolicy, IntegrationConfig,
                     IntegrationLog, PrivacyRequest, SystemSetting, Testimonial)

CompanyProfileSerializer = model_serializer(CompanyProfile)
SystemSettingSerializer = model_serializer(SystemSetting)
AnnouncementSerializer = model_serializer(Announcement, read_only=("author",))
DataRetentionPolicySerializer = model_serializer(DataRetentionPolicy)
IntegrationLogSerializer = model_serializer(IntegrationLog)


class AuditLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditLog
        fields = "__all__"


class IntegrationConfigSerializer(serializers.ModelSerializer):
    # Secrets are write-only: they can be set but never read back through the API.
    secrets = serializers.JSONField(write_only=True, required=False)
    has_secrets = serializers.SerializerMethodField()

    class Meta:
        model = IntegrationConfig
        exclude = ["_secrets"]
        read_only_fields = ["status", "last_success_at", "last_error_at", "last_error", "public_id", "is_demo"]

    def get_has_secrets(self, obj):
        return bool(obj._secrets)

    def _apply(self, instance, secrets):
        if secrets is not None:
            merged = instance.secrets if instance.pk else {}
            merged.update({k: v for k, v in secrets.items() if v not in (None, "")})
            instance.secrets = merged

    def create(self, validated):
        secrets = validated.pop("secrets", None)
        instance = IntegrationConfig(**validated)
        self._apply(instance, secrets)
        instance.save()
        return instance

    def update(self, instance, validated):
        secrets = validated.pop("secrets", None)
        for k, v in validated.items():
            setattr(instance, k, v)
        self._apply(instance, secrets)
        instance.save()
        return instance


class PrivacyRequestSerializer(serializers.ModelSerializer):
    class Meta:
        model = PrivacyRequest
        fields = "__all__"
        read_only_fields = ["user", "status", "resolution_notes", "export_file", "handled_by", "completed_at", "public_id", "is_demo"]


class AttachmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Attachment
        fields = "__all__"
        read_only_fields = ["owner", "original_name", "content_type", "size", "public_id", "is_demo"]

TestimonialSerializer = model_serializer(Testimonial)
