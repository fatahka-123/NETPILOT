from rest_framework import serializers

from apps.accounts.models import User
from apps.accounts.validators import validate_ke_phone
from apps.core.api import model_serializer

from .models import Customer, CustomerEquipment, CustomerNote, IdentityDocument, ServiceLocation

ServiceLocationSerializer = model_serializer(ServiceLocation)
# Customers edit their own address, but the area and access point are set by staff: they decide which outages a home
# is counted in (outage time credits) and which tower serves it.
ServiceLocationSelfSerializer = model_serializer(ServiceLocation, read_only=("customer", "coverage_zone", "access_point"))
CustomerEquipmentSerializer = model_serializer(CustomerEquipment)
CustomerNoteSerializer = model_serializer(CustomerNote, read_only=("author",))


class IdentityDocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = IdentityDocument
        fields = "__all__"
        read_only_fields = ["status", "reviewed_by", "reviewed_at", "review_notes", "public_id", "is_demo"]


class CustomerSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="display_name", read_only=True)
    email = serializers.EmailField(source="user.email", read_only=True)
    phone = serializers.CharField(source="user.phone", read_only=True)
    active_subscription = serializers.SerializerMethodField()
    primary_location = ServiceLocationSerializer(read_only=True)
    service = serializers.SerializerMethodField()

    class Meta:
        model = Customer
        fields = "__all__"
        read_only_fields = ["account_number", "user", "account_balance", "churn_risk", "public_id", "is_demo"]

    def get_service(self, obj):
        """Online / offline since, plan end and data this month (the customer list fills these for the whole page)."""
        states = self.context.get("service_states")
        return states.get(obj.pk) if states is not None else None

    def get_active_subscription(self, obj):
        live = getattr(obj, "_np_live_subs", None)  # prefetched by the customer list
        sub = live[0] if live else (None if live is not None else
                                    obj.subscriptions.filter(status__in=["active", "grace"]).select_related("package").first())
        if not sub:
            return None
        return {"id": sub.id, "package": sub.package.name, "status": sub.status, "expires_at": sub.expires_at}


class CustomerSelfSerializer(CustomerSerializer):
    """What a customer may edit about their own account."""

    class Meta(CustomerSerializer.Meta):
        read_only_fields = CustomerSerializer.Meta.read_only_fields + [
            "status", "verification_status", "customer_type", "coverage_zone", "sales_agent", "partner", "notes",
            "tenant", "attributes",
        ]
        exclude = None


class CustomerCreateSerializer(serializers.Serializer):
    """Staff registration of a customer (creates the login account too)."""

    email = serializers.EmailField()
    phone = serializers.CharField(validators=[validate_ke_phone])
    first_name = serializers.CharField()
    last_name = serializers.CharField()
    customer_type = serializers.ChoiceField(choices=[c[0] for c in Customer.TYPE_CHOICES])
    business_name = serializers.CharField(required=False, allow_blank=True)
    address_line = serializers.CharField(required=False, allow_blank=True)
    town = serializers.CharField(required=False, allow_blank=True)
    latitude = serializers.DecimalField(max_digits=9, decimal_places=6, required=False, allow_null=True)
    longitude = serializers.DecimalField(max_digits=9, decimal_places=6, required=False, allow_null=True)
    gps_consent = serializers.BooleanField(default=False)

    def validate_email(self, v):
        if User.objects.filter(email__iexact=v).exists():
            raise serializers.ValidationError("Email already registered.")
        return v.lower()

    def validate_phone(self, v):
        from apps.accounts.validators import normalize_ke_phone

        v = normalize_ke_phone(v)
        if User.objects.filter(phone=v).exists():
            raise serializers.ValidationError("This phone number is already registered to another account.")
        return v
