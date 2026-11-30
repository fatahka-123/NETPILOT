from rest_framework import serializers

from apps.core.api import model_serializer

from .models import (Advertisement, Dispute, Favorite, Inquiry, InquiryMessage, Listing, MarketCategory, Order, OrderItem,
                     QuoteRequest, Review, Vendor, VendorPayout)

MarketCategorySerializer = model_serializer(MarketCategory)
QuoteRequestSerializer = model_serializer(QuoteRequest, read_only=("buyer", "status", "quoted_amount", "vendor_notes", "valid_until"))
InquiryMessageSerializer = model_serializer(InquiryMessage, read_only=("inquiry", "author"))
OrderItemSerializer = model_serializer(OrderItem)
DisputeSerializer = model_serializer(Dispute, read_only=("raised_by", "status", "resolution", "resolved_by"))
VendorPayoutSerializer = model_serializer(VendorPayout)


class VendorSerializer(serializers.ModelSerializer):
    class Meta:
        model = Vendor
        fields = "__all__"
        read_only_fields = ["user", "slug", "status", "commission_percent", "rating", "review_count", "plan_expires_at",
                            "terms_accepted_at", "public_id", "is_demo"]


class PublicVendorSerializer(serializers.ModelSerializer):
    class Meta:
        model = Vendor
        fields = ["id", "business_name", "slug", "vendor_type", "description", "logo", "location", "status", "plan", "rating",
                  "review_count"]


class ListingSerializer(serializers.ModelSerializer):
    vendor_name = serializers.CharField(source="vendor.business_name", read_only=True)
    vendor_verified = serializers.SerializerMethodField()
    category_name = serializers.CharField(source="category.name", read_only=True)

    class Meta:
        model = Listing
        fields = "__all__"
        read_only_fields = ["vendor", "slug", "status", "is_featured", "featured_until", "rejection_reason", "rating",
                            "review_count", "public_id", "is_demo"]

    def get_vendor_verified(self, obj):
        return obj.vendor.status == "verified"


class InquirySerializer(serializers.ModelSerializer):
    messages = InquiryMessageSerializer(many=True, read_only=True)
    first_message = serializers.CharField(write_only=True)

    class Meta:
        model = Inquiry
        fields = "__all__"
        read_only_fields = ["buyer", "public_id", "is_demo"]


class OrderSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    vendor_name = serializers.CharField(source="vendor.business_name", read_only=True)

    class Meta:
        model = Order
        fields = "__all__"
        read_only_fields = [f.name for f in Order._meta.fields if f.name not in ("delivery_address", "delivery_phone")]


class ReviewSerializer(serializers.ModelSerializer):
    author_name = serializers.SerializerMethodField()

    class Meta:
        model = Review
        fields = "__all__"
        read_only_fields = ["author", "status", "is_verified_purchase", "vendor_response", "public_id", "is_demo"]

    def get_author_name(self, obj):
        return obj.author.first_name or "Customer"

    def validate_rating(self, v):
        if not 1 <= v <= 5:
            raise serializers.ValidationError("Rating must be 1–5.")
        return v


class FavoriteSerializer(model_serializer(Favorite, read_only=("user",))):
    listing_detail = ListingSerializer(source="listing", read_only=True)


class AdvertisementSerializer(model_serializer(Advertisement, read_only=("is_approved", "impressions", "clicks"))):
    listing_slug = serializers.CharField(source="listing.slug", read_only=True, default=None)
    listing_name = serializers.CharField(source="listing.name", read_only=True, default=None)
    vendor_name = serializers.CharField(source="vendor.business_name", read_only=True)
