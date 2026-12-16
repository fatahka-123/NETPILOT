from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from apps.core.api import model_serializer

from .models import (
    Department,
    EmployeeProfile,
    LoginEvent,
    Role,
    Shift,
    StaffActivity,
    User,
    UserSession,
)
from .rbac import CUSTOMER_ROLES
from .validators import validate_ke_phone


UI_CHOICES = {
    "cards": {"nordic", "classic", "pearl", "ocean", "warm", "emerald", "midnight", "velvet", "pastel", "neon"},
    "canvas": {"clean", "pearl", "ocean", "cream", "forest", "midnight", "aurora"},
    "radius": {"standard", "smooth", "soft"},
    "depth": {"flat", "soft", "elevated"},
    "density": {"compact", "comfortable", "spacious"},
    "text": {"normal", "large"},
    "auto_canvas": {True, False},
}


class UserSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(source="get_full_name", read_only=True)
    permissions = serializers.SerializerMethodField()
    role_label = serializers.CharField(source="get_role_display", read_only=True)
    mfa_setup_required = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "email", "phone", "first_name", "last_name", "full_name", "role", "role_label", "language",
                  "is_active", "phone_verified", "email_verified", "mfa_enabled", "mfa_setup_required", "marketing_consent",
                  "privacy_consent_at", "date_joined", "last_login", "permissions", "is_demo", "ui_settings"]
        read_only_fields = ["role", "is_active", "phone_verified", "email_verified", "mfa_enabled",
                            "privacy_consent_at", "date_joined", "last_login", "is_demo"]

    def get_mfa_setup_required(self, obj):
        from .services import mfa_setup_required

        return mfa_setup_required(obj)

    def validate_ui_settings(self, value):
        """Only known look-and-layout choices are stored; anything else is refused."""
        if not isinstance(value, dict):
            raise serializers.ValidationError("Expected a set of layout choices.")
        clean = {}
        for k, v in value.items():
            if k not in UI_CHOICES or v not in UI_CHOICES[k]:
                raise serializers.ValidationError(f"Unknown layout choice: {k}")
            clean[k] = v
        return clean

    def get_permissions(self, obj):
        return obj.permission_codes


class StaffUserSerializer(UserSerializer):
    """Used by administrators: role and active status are editable (permission-checked in the view)."""

    password = serializers.CharField(write_only=True, required=False)

    class Meta(UserSerializer.Meta):
        fields = UserSerializer.Meta.fields + ["password", "extra_permissions"]
        read_only_fields = ["date_joined", "last_login", "is_demo", "mfa_enabled"]

    def create(self, validated):
        password = validated.pop("password", None)
        user = User(**validated)
        if password:
            validate_password(password)
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save()
        return user

    def update(self, instance, validated):
        password = validated.pop("password", None)
        for k, v in validated.items():
            setattr(instance, k, v)
        if password:
            validate_password(password, instance)
            instance.set_password(password)
        instance.save()
        return instance


class RegisterSerializer(serializers.Serializer):
    email = serializers.EmailField()
    phone = serializers.CharField(validators=[validate_ke_phone])
    first_name = serializers.CharField(max_length=80)
    last_name = serializers.CharField(max_length=80)
    password = serializers.CharField(write_only=True)
    customer_type = serializers.ChoiceField(choices=["residential", "business", "institutional"], default="residential")
    referral_code = serializers.CharField(required=False, allow_blank=True)
    accept_privacy = serializers.BooleanField()
    marketing_consent = serializers.BooleanField(default=False)
    language = serializers.ChoiceField(choices=["en", "sw"], default="en")

    def validate_email(self, v):
        if User.objects.filter(email__iexact=v).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return v.lower()

    def validate_phone(self, v):
        from .validators import normalize_ke_phone

        v = normalize_ke_phone(v)
        if User.objects.filter(phone=v).exists():
            raise serializers.ValidationError("This phone number is already registered. Sign in, or use a different number.")
        return v

    def validate_accept_privacy(self, v):
        if not v:
            raise serializers.ValidationError("You must accept the privacy notice to register.")
        return v

    def validate(self, data):
        from django.core.exceptions import ValidationError as DjangoValidationError

        try:
            validate_password(data["password"], User(email=data["email"], first_name=data["first_name"], last_name=data["last_name"]))
        except DjangoValidationError as e:
            raise serializers.ValidationError({"password": list(e.messages)})
        return data


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField()
    mfa_code = serializers.CharField(required=False, allow_blank=True)


class PasswordResetRequestSerializer(serializers.Serializer):
    identifier = serializers.CharField(help_text="Email or phone")


class PasswordResetConfirmSerializer(serializers.Serializer):
    identifier = serializers.CharField()
    code = serializers.CharField(max_length=6)
    new_password = serializers.CharField()


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField()
    new_password = serializers.CharField()


class RoleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Role
        fields = ["id", "code", "name", "permissions", "is_system", "updated_at"]
        read_only_fields = ["code", "is_system"]

    def validate_permissions(self, value):
        from .rbac import PERMISSIONS

        for code in value:
            if code != "*" and not code.endswith(".*") and code not in PERMISSIONS:
                raise serializers.ValidationError(f"Unknown permission code: {code}")
        return value

    def validate(self, data):
        if self.instance and self.instance.code in CUSTOMER_ROLES and any(
            not c.startswith(("market.sell", "academy.teach")) for c in data.get("permissions", [])
        ):
            raise serializers.ValidationError("Customer roles cannot hold staff permissions.")
        return data


DepartmentSerializer = model_serializer(Department)
ShiftSerializer = model_serializer(Shift)
StaffActivitySerializer = model_serializer(StaffActivity)
LoginEventSerializer = model_serializer(LoginEvent)
UserSessionSerializer = model_serializer(UserSession, exclude=["jti"])


class EmployeeProfileSerializer(serializers.ModelSerializer):
    user_detail = UserSerializer(source="user", read_only=True)
    open_tasks = serializers.SerializerMethodField()

    class Meta:
        model = EmployeeProfile
        fields = "__all__"
        read_only_fields = ["public_id", "is_demo"]

    def get_open_tasks(self, obj):
        from apps.support.models import Ticket, WorkOrder

        return {
            "tickets": Ticket.objects.filter(assigned_to=obj.user).exclude(status__in=["resolved", "closed"]).count(),
            "work_orders": WorkOrder.objects.filter(technician=obj.user).exclude(status__in=["completed", "cancelled"]).count(),
        }
