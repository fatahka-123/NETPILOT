from rest_framework import serializers

from apps.catalog.serializers import PublicProductSerializer
from apps.core.api import model_serializer

from .models import HotspotLocation, HotspotPurchase, HotspotSession, Voucher, VoucherBatch

HotspotLocationSerializer = model_serializer(HotspotLocation)
VoucherBatchSerializer = model_serializer(VoucherBatch, read_only=("created_by",))
HotspotSessionSerializer = model_serializer(HotspotSession)
HotspotPurchaseSerializer = model_serializer(HotspotPurchase)


class VoucherSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)

    class Meta:
        model = Voucher
        fields = "__all__"


class PortalLocationSerializer(serializers.ModelSerializer):
    packages = PublicProductSerializer(many=True, read_only=True)

    class Meta:
        model = HotspotLocation
        fields = ["id", "name", "slug", "address", "portal_title", "portal_welcome", "portal_logo", "portal_color", "terms_url",
                  "free_minutes", "packages", "status"]


class NearbySerializer(serializers.ModelSerializer):
    class Meta:
        model = HotspotLocation
        fields = ["id", "name", "slug", "venue_type", "address", "latitude", "longitude", "status"]
