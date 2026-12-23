from rest_framework import serializers

from apps.catalog.models import Product
from apps.core.api import model_serializer

from .models import HotspotLocation, HotspotPurchase, HotspotSession, Voucher, VoucherBatch

class HotspotLocationSerializer(model_serializer(HotspotLocation)):
    router_name = serializers.CharField(source="router.name", default="", read_only=True)
    router_status = serializers.CharField(source="router.status", default="", read_only=True)

    OWNER_ONLY = ("allowed_free_sites", "trusted_links")  # both open a way onto the internet without paying

    def validate(self, attrs):
        user = getattr(self.context.get("request"), "user", None)
        is_owner = getattr(user, "role", "") in ("super_admin", "isp_owner")
        for k in self.OWNER_ONLY:
            if k in attrs and (attrs[k] or "") != (getattr(self.instance, k, "") or "") and not is_owner:
                raise serializers.ValidationError({k: "Only the owner can change this — it lets guests online without paying."})
        return super().validate(attrs)

class VoucherBatchSerializer(model_serializer(VoucherBatch, read_only=("created_by", "approved_by", "approved_at", "auto_rule"))):
    released = serializers.SerializerMethodField()
    created_by_name = serializers.CharField(source="created_by.get_full_name", default="", read_only=True)
    codes_left = serializers.SerializerMethodField(help_text="Codes nobody has used yet that can still be sold")
    codes_used = serializers.SerializerMethodField()

    def get_released(self, obj):
        return obj.approved_at is not None

    def get_codes_left(self, obj):
        v = getattr(obj, "n_left", None)
        return v if v is not None else obj.vouchers.filter(first_used_at__isnull=True, status__in=("available", "sold")).count()

    def get_codes_used(self, obj):
        v = getattr(obj, "n_used", None)
        return v if v is not None else obj.vouchers.filter(first_used_at__isnull=False).count()
HotspotSessionSerializer = model_serializer(HotspotSession)
HotspotPurchaseSerializer = model_serializer(HotspotPurchase)


class VoucherSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)
    location_name = serializers.CharField(source="location.name", default="Any", read_only=True)
    generated_by = serializers.SerializerMethodField()

    def get_generated_by(self, v):
        b = v.batch
        if b is None:
            return "M-Pesa sale" if v.phone else "Free time"
        if b.agent_id:
            return f"Agent: {b.agent.name}"
        if b.auto_rule_id:
            return "Automatic stock"
        return b.created_by.get_full_name() if b.created_by else "System"

    class Meta:
        model = Voucher
        fields = "__all__"


class PortalPackageSerializer(serializers.ModelSerializer):
    """What a guest sees for a Wi-Fi package: name, time and price. Never the download/upload speed (owner's choice:
    speeds are not advertised on the hotspot page) — so they aren't even sent to the phone."""

    price = serializers.SerializerMethodField()
    was_price = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = ["id", "code", "name", "billing_period", "duration_minutes", "price", "was_price", "currency", "is_featured",
                  "popular_label", "tv_combo", "device_pass"]

    def get_price(self, p):
        from apps.catalog.pricing import price_now

        return str(price_now(p))

    def get_was_price(self, p):  # shown crossed out during happy hour
        from apps.catalog.pricing import happy_on

        return str(p.price) if happy_on(p) else None


class PortalLocationSerializer(serializers.ModelSerializer):
    packages = serializers.SerializerMethodField()
    device_passes = serializers.SerializerMethodField()

    class Meta:
        model = HotspotLocation
        fields = ["id", "name", "slug", "address", "portal_title", "portal_welcome", "portal_logo", "portal_color", "terms_url",
                  "free_minutes", "packages", "device_passes", "status", "help_phone", "help_note", "advert_text",
                  "social_links", "allow_device_pass", "announcement", "loyalty"]

    loyalty = serializers.SerializerMethodField()

    def get_loyalty(self, obj):
        """How the loyalty scheme works (no one's balance — that needs the phone confirmed by SMS)."""
        from apps.ops.services import loyalty_settings

        cfg = loyalty_settings()
        reward = Product.objects.filter(pk=cfg["reward_product"]).first() if cfg["reward_product"] else None
        if not (cfg["enabled"] and reward):
            return {"enabled": False}
        return {"enabled": True, "points_per_100": cfg["points_per_100"], "threshold": cfg["threshold"],
                "reward": reward.name}

    def get_packages(self, obj):
        from apps.ops.services import package_visible

        # Only what's on sale right now (night plans show at night), and not TV/device passes.
        from apps.catalog.plans_api import settings_get

        hide_tv = settings_get()["tv_hide_main"]  # TV plans → "hide the selected TV plans from the main pricing cards"
        rows = [p for p in obj.packages.all() if p.is_active and p.self_purchase and not (hide_tv and p.device_pass)
                and package_visible(p)]
        rows.sort(key=lambda p: (p.sort_order, p.price))
        return PortalPackageSerializer(rows, many=True).data

    announcement = serializers.SerializerMethodField()
    free_minutes = serializers.SerializerMethodField()

    def get_free_minutes(self, obj):
        from .models import HotspotTrial

        t = HotspotTrial.objects.filter(router_id=obj.router_id, is_enabled=True).first() if obj.router_id else None
        return t.uptime_limit_minutes if t else obj.free_minutes

    def get_announcement(self, obj):
        from apps.ops.models import SitePage

        p = SitePage.objects.filter(slug="announcement", is_published=True).first()
        return p.body if p and p.body.strip() else ""

    def get_device_passes(self, obj):
        if not obj.allow_device_pass:
            return []
        live = [p for p in obj.packages.all() if p.is_active and p.self_purchase]
        rows = [p for p in live if p.device_pass] or live  # no TV plans chosen = every plan can connect a TV
        rows.sort(key=lambda p: (p.sort_order, p.price))
        return PortalPackageSerializer(rows, many=True).data


class NearbySerializer(serializers.ModelSerializer):
    class Meta:
        model = HotspotLocation
        fields = ["id", "name", "slug", "venue_type", "address", "latitude", "longitude", "status"]
