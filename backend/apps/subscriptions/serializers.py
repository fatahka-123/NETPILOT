from rest_framework import serializers

from apps.core.api import model_serializer

from .models import CancellationRequest, ScheduledChange, Subscription, SubscriptionEvent

SubscriptionEventSerializer = model_serializer(SubscriptionEvent)
ScheduledChangeSerializer = model_serializer(ScheduledChange, read_only=("status", "requested_by"))
CancellationRequestSerializer = model_serializer(CancellationRequest, read_only=("status", "retention_offer", "handled_by",
                                                                                 "effective_at"))


class SubscriptionSerializer(serializers.ModelSerializer):
    package_name = serializers.CharField(source="package.name", read_only=True)
    package_category = serializers.CharField(source="package.category", read_only=True)
    package_price = serializers.DecimalField(source="package.price", max_digits=10, decimal_places=2, read_only=True)
    billing_period = serializers.CharField(source="package.billing_period", read_only=True)
    customer_account = serializers.CharField(source="customer.account_number", read_only=True)
    customer_name = serializers.CharField(source="customer.display_name", read_only=True)
    pppoe_username = serializers.CharField(read_only=True)
    remaining_seconds = serializers.IntegerField(read_only=True)
    speed = serializers.SerializerMethodField()
    renewal_price = serializers.SerializerMethodField()
    booked_change = serializers.SerializerMethodField()

    def _booked(self, obj):
        if not hasattr(obj, "_np_booked"):
            sched = getattr(obj, "_np_sched", None)  # prefetched by the list
            if sched is not None:
                from datetime import timedelta

                from django.utils import timezone

                limit = (obj.expires_at or timezone.now()) + timedelta(minutes=1)
                obj._np_booked = next((c for c in sched if c.effective_at <= limit), None)
            else:
                from .services import booked_change

                obj._np_booked = booked_change(obj) if obj.pk else None
        return obj._np_booked

    def get_renewal_price(self, obj):
        """What the next renewal costs: the booked package's price if a change is booked, otherwise this package's."""
        b = self._booked(obj)
        return str((b.new_package if b else obj.package).price)

    def get_booked_change(self, obj):
        b = self._booked(obj)
        return {"package": b.new_package.name, "price": str(b.new_package.price), "effective_at": b.effective_at} if b else None

    class Meta:
        model = Subscription
        fields = "__all__"
        read_only_fields = ["status", "starts_at", "expires_at", "grace_until", "fup_applied", "suspended_reason",
                            "cancelled_at", "reminder_sent_for", "public_id", "is_demo"]

    def get_speed(self, obj):
        pkg = getattr(obj.package, "internet", None)
        return {"down": pkg.download_mbps, "up": pkg.upload_mbps} if pkg else None


class SubscribeSerializer(serializers.Serializer):
    package = serializers.IntegerField()
    location = serializers.IntegerField(required=False, allow_null=True)
    promo_code = serializers.CharField(required=False, allow_blank=True)
    phone = serializers.CharField(required=False, allow_blank=True, help_text="M-Pesa number; defaults to account phone")
    pay_now = serializers.BooleanField(default=True)
