from rest_framework import serializers

from apps.core.api import model_serializer

from .models import Bundle, InternetPackage, Product, Promotion, PromotionRedemption

InternetPackageSerializer = model_serializer(InternetPackage, read_only=("product",))
PromotionRedemptionSerializer = model_serializer(PromotionRedemption)


class ProductSerializer(serializers.ModelSerializer):
    internet = InternetPackageSerializer(required=False, allow_null=True)

    class Meta:
        model = Product
        fields = "__all__"
        read_only_fields = ["public_id", "is_demo"]

    def create(self, validated):
        internet = validated.pop("internet", None)
        zones = validated.pop("available_zones", [])
        product = Product.objects.create(**validated)
        product.available_zones.set(zones)
        if internet:
            InternetPackage.objects.create(product=product, **internet)
        return product

    def update(self, instance, validated):
        internet = validated.pop("internet", None)
        zones = validated.pop("available_zones", None)
        for k, v in validated.items():
            setattr(instance, k, v)
        instance.save()
        if zones is not None:
            instance.available_zones.set(zones)
        if internet:
            InternetPackage.objects.update_or_create(product=instance, defaults=internet)
        return instance


class PublicProductSerializer(serializers.ModelSerializer):
    internet = InternetPackageSerializer(read_only=True)

    class Meta:
        model = Product
        fields = ["id", "code", "name", "category", "audience", "description", "features", "billing_type",
                  "billing_period", "duration_minutes", "price", "currency", "setup_fee", "trial_days", "is_featured", "internet",
                  "popular_label", "tv_combo", "device_pass"]

    def to_representation(self, obj):
        data = super().to_representation(obj)
        if obj.category == "hotspot":
            data["internet"] = None  # Wi-Fi package speeds are never shown to the public
        return data


class BundleSerializer(serializers.ModelSerializer):
    savings = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    product_details = PublicProductSerializer(source="products", many=True, read_only=True)

    class Meta:
        model = Bundle
        fields = "__all__"
        read_only_fields = ["public_id", "is_demo"]


PromotionSerializer = model_serializer(Promotion, read_only=("redemptions",))


class QuoteSerializer(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.filter(is_active=True))
    promo_code = serializers.CharField(required=False, allow_blank=True)
    include_setup = serializers.BooleanField(default=False)


class RecommendSerializer(serializers.Serializer):
    household_members = serializers.IntegerField(min_value=1, max_value=50, default=1)
    devices = serializers.IntegerField(min_value=1, max_value=500, default=2)
    gaming = serializers.BooleanField(default=False)
    streaming = serializers.ChoiceField(choices=["none", "sd", "hd", "4k"], default="hd")
    remote_work = serializers.BooleanField(default=False)
    business = serializers.BooleanField(default=False)
    budget = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, allow_null=True)
