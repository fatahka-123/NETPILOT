from rest_framework import serializers

from apps.core.api import model_serializer

from .models import CoverageZone, InfrastructureProject, InventoryItem, Lead, ServiceDemandRequest, SiteSurvey

CoverageZoneSerializer = model_serializer(CoverageZone)
LeadSerializer = model_serializer(Lead, read_only=("converted_customer",))
SiteSurveySerializer = model_serializer(SiteSurvey, read_only=("surveyor",))
InfrastructureProjectSerializer = model_serializer(InfrastructureProject)
InventoryItemSerializer = model_serializer(InventoryItem)
ServiceDemandRequestSerializer = model_serializer(ServiceDemandRequest, read_only=("user", "nearest_zone", "distance_km", "status",
                                                                                   "project"))


class PublicZoneSerializer(serializers.ModelSerializer):
    class Meta:
        model = CoverageZone
        fields = ["id", "name", "county", "status", "polygon", "center_lat", "center_lng", "radius_km", "expected_launch",
                  "public_description"]


class CoverageCheckSerializer(serializers.Serializer):
    latitude = serializers.DecimalField(max_digits=9, decimal_places=6)
    longitude = serializers.DecimalField(max_digits=9, decimal_places=6)
