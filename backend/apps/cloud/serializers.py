from django.conf import settings
from rest_framework import serializers

from apps.core.api import model_serializer

from .models import BackupJob, CloudAccessLog, FileVersion, Folder, Share, StorageAccount, StoragePlan, StoredFile, TeamMember

StoragePlanSerializer = model_serializer(StoragePlan)
FolderSerializer = model_serializer(Folder, read_only=("account", "created_by"))
FileVersionSerializer = model_serializer(FileVersion, exclude=["blob"])
TeamMemberSerializer = model_serializer(TeamMember, read_only=("account",))
BackupJobSerializer = model_serializer(BackupJob, exclude=["client_token_hash"])
CloudAccessLogSerializer = model_serializer(CloudAccessLog)


class StorageAccountSerializer(serializers.ModelSerializer):
    plan_detail = StoragePlanSerializer(source="plan", read_only=True)
    quota_bytes = serializers.IntegerField(read_only=True)
    used_percent = serializers.SerializerMethodField()

    class Meta:
        model = StorageAccount
        fields = "__all__"

    def get_used_percent(self, obj):
        return round(100 * obj.used_bytes / obj.quota_bytes, 1) if obj.quota_bytes else None


class StoredFileSerializer(serializers.ModelSerializer):
    class Meta:
        model = StoredFile
        fields = "__all__"
        read_only_fields = ["account", "size", "content_type", "current_version", "uploaded_by", "deleted_at", "is_backup",
                            "public_id", "is_demo"]


class ShareSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=False, allow_blank=True)
    url = serializers.SerializerMethodField()

    class Meta:
        model = Share
        exclude = ["password_hash"]
        read_only_fields = ["token", "created_by", "download_count", "is_revoked", "public_id", "is_demo"]

    def get_url(self, obj):
        return f"{settings.PUBLIC_SITE_URL}/s/{obj.token}"
