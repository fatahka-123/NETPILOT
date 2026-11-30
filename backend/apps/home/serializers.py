from rest_framework import serializers

from apps.core.api import model_serializer

from .models import (ContentFilterProfile, DeviceConnectionLog, FamilyMember, GuestPass, HouseholdDevice, InternetSchedule,
                     WiFiSettingsRequest, WiFiSurvey)

FamilyMemberSerializer = model_serializer(FamilyMember, read_only=("customer",))
ContentFilterProfileSerializer = model_serializer(ContentFilterProfile, read_only=("customer",))
InternetScheduleSerializer = model_serializer(InternetSchedule, read_only=("customer",))
DeviceConnectionLogSerializer = model_serializer(DeviceConnectionLog)
WiFiSurveySerializer = model_serializer(WiFiSurvey, read_only=("customer", "analysis"))


class HouseholdDeviceSerializer(serializers.ModelSerializer):
    display_name = serializers.CharField(read_only=True)

    class Meta:
        model = HouseholdDevice
        fields = "__all__"
        read_only_fields = ["customer", "mac_address", "detected_name", "ip_address", "is_online", "first_seen_at", "last_seen_at",
                            "is_simulated", "public_id", "is_demo"]


class GuestPassSerializer(serializers.ModelSerializer):
    wifi_qr_payload = serializers.CharField(read_only=True)

    class Meta:
        model = GuestPass
        fields = "__all__"
        read_only_fields = ["customer", "access_code", "times_used", "public_id", "is_demo"]


class WiFiSettingsRequestSerializer(serializers.ModelSerializer):
    new_password = serializers.CharField(write_only=True, required=False, min_length=8, max_length=63)

    class Meta:
        model = WiFiSettingsRequest
        fields = "__all__"
        read_only_fields = ["customer", "new_password_set", "status", "result", "requested_by", "public_id", "is_demo"]
