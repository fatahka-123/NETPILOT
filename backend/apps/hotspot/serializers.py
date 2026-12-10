from rest_framework import serializers

from apps.catalog.serializers import PublicProductSerializer
from apps.core.api import model_serializer

from .models import HotspotLocation, HotspotPurchase, HotspotSession, Voucher, VoucherBatch

class HotspotLocationSerializer(model_serializer(HotspotLocation)):
    router_name = serializers.CharField(source="router.name", default="", read_only=True)
    router_status = serializers.CharField(source="router.status", default="", read_only=True)
class VoucherBatchSerializer(model_serializer(VoucherBatch, read_only=("created_by", "approved_by", "approved_at"))):
    released = serializers.SerializerMethodField()
    created_by_name = serializers.CharField(source="created_by.get_full_name", default="", read_only=True)

    def get_released(self, obj):
        return obj.approved_at is not None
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
