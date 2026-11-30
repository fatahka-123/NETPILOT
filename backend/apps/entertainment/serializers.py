from rest_framework import serializers

from apps.core.api import model_serializer

from .models import (CatalogItem, ContentCategory, ContentPartner, PartnerAccountLink, PromotionalPackage, ReferralClick,
                     WatchlistEntry)

ContentPartnerSerializer = model_serializer(ContentPartner)
ContentCategorySerializer = model_serializer(ContentCategory)
PartnerAccountLinkSerializer = model_serializer(PartnerAccountLink, read_only=("user", "status", "last_checked_at"))
PromotionalPackageSerializer = model_serializer(PromotionalPackage)
ReferralClickSerializer = model_serializer(ReferralClick)


class CatalogItemSerializer(serializers.ModelSerializer):
    partner_name = serializers.CharField(source="partner.name", read_only=True)

    class Meta:
        model = CatalogItem
        fields = "__all__"


class WatchlistEntrySerializer(model_serializer(WatchlistEntry, read_only=("user",))):
    item_detail = CatalogItemSerializer(source="item", read_only=True)
