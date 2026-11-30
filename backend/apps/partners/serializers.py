from rest_framework import serializers

from apps.core.api import model_serializer

from .models import Commission, Partner, ResellerTier, Settlement, TrainingMaterial

ResellerTierSerializer = model_serializer(ResellerTier)
CommissionSerializer = model_serializer(Commission)
SettlementSerializer = model_serializer(Settlement, read_only=("total", "status", "approved_by", "paid_at"))
TrainingMaterialSerializer = model_serializer(TrainingMaterial)


class PartnerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Partner
        fields = "__all__"
        read_only_fields = ["user", "status", "partner_code", "approved_by", "public_id", "is_demo"]


class PartnerSelfSerializer(PartnerSerializer):
    class Meta(PartnerSerializer.Meta):
        read_only_fields = PartnerSerializer.Meta.read_only_fields + ["commission_percent", "tier", "recurring_commission_months",
                                                                      "partner_type"]
