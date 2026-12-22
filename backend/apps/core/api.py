"""
Base API building blocks shared by every NetPilot module.

NetPilotViewSet enforces three things consistently:
  1. RBAC — staff need "<module>.view" to read and "<module>.manage" to write.
  2. Ownership scoping — customers/vendors/etc only ever see rows they own
     (via ``owner_field``), so cross-customer data access is impossible.
  3. Audit — every create/update/delete is written to the immutable audit log.
"""
from django.db import models
from rest_framework import permissions, serializers, viewsets
from rest_framework.exceptions import PermissionDenied, ValidationError

from .audit import audit

READ_ACTIONS = {"list", "retrieve", "metadata"}


class HasCode(permissions.BasePermission):
    """Use as ``permission_classes = [HasCode.of("finance.adjust")]``."""

    code = None

    @classmethod
    def of(cls, *codes):
        return type("HasCode_" + "_".join(c.replace(".", "_") for c in codes), (cls,), {"codes": codes})

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and any(user.has_code(c) for c in self.codes))


class ModulePermission(permissions.BasePermission):
    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated):
            return view.action in getattr(view, "public_actions", set())
        return view.is_allowed(view.action, user)

    def has_object_permission(self, request, view, obj):
        return view.is_allowed_object(view.action, request.user, obj)


class NetPilotViewSet(viewsets.ModelViewSet):
    """Opinionated ModelViewSet. Subclasses set ``module`` and optionally:

    owner_field         ORM path from the model to the owning User (e.g. "customer__user").
    owner_actions       actions an owner may perform on their own rows.
    owner_create        whether owners may create rows (owner is set via ``set_owner``).
    view_code / manage_code override the default "<module>.view" / "<module>.manage".
    public_actions      actions available without authentication (e.g. public catalog list).
    public_queryset     optional callable filtering what anonymous users see.
    audit_category      audit log category.
    """

    module = None
    owner_field = None
    owner_actions = {"list", "retrieve"}
    owner_create = False
    view_code = None
    manage_code = None
    extra_view_codes = ()     # other roles' codes that may also read this (e.g. finance reading stock)
    extra_manage_codes = ()   # … or also change it
    public_actions = set()
    audit_category = "general"
    permission_classes = [ModulePermission]

    # ------------------------------------------------------------ permission helpers
    def _view_code(self):
        return self.view_code or f"{self.module}.view"

    def _manage_code(self):
        return self.manage_code or f"{self.module}.manage"

    def can_manage(self, user):
        return user.has_code(self._manage_code()) or any(user.has_code(c) for c in self.extra_manage_codes)

    def is_staff_reader(self, user):
        return user.is_authenticated and (user.has_code(self._view_code()) or self.can_manage(user)
                                          or any(user.has_code(c) for c in self.extra_view_codes))

    def is_allowed(self, action, user):
        if action in self.public_actions:
            return True
        if action in READ_ACTIONS or self.is_read_only_action(action):
            if self.is_staff_reader(user):
                return True
        elif self.can_manage(user):
            return True
        if self.owner_field:
            if action == "create":
                return self.owner_create
            return action in self.owner_actions
        return False

    def is_read_only_action(self, action):
        handler = getattr(self, action, None) if action else None
        methods = getattr(handler, "mapping", {}) if handler else {}
        return bool(methods) and set(methods.keys()) <= {"get", "head", "options"}

    def is_allowed_object(self, action, user, obj):
        if not user.is_authenticated:
            return action in self.public_actions
        if action in READ_ACTIONS or self.is_read_only_action(action):
            if self.is_staff_reader(user):
                return True
        elif self.can_manage(user):
            return True
        if self.owner_field and action in self.owner_actions:
            return self.is_owner(user, obj)
        return action in self.public_actions and self.is_public_object(obj)

    def is_owner(self, user, obj):
        value = obj
        for part in self.owner_field.split("__"):
            value = getattr(value, part, None)
            if value is None:
                return False
            if isinstance(value, models.Manager):
                return value.filter(pk=user.pk).exists()
        return getattr(value, "pk", value) == user.pk

    def is_public_object(self, obj):
        return True

    # ------------------------------------------------------------ queryset scoping
    def base_queryset(self):
        return self.queryset.all()

    def public_queryset(self, qs):
        return qs.none()

    def get_queryset(self):
        qs = self.base_queryset()
        user = self.request.user
        if not user.is_authenticated:
            return self.public_queryset(qs) if self.action in self.public_actions else qs.none()
        if self.is_staff_reader(user) or user.has_code(self._manage_code()):
            return self.staff_queryset(qs, user)
        if self.owner_field:
            owned = qs.filter(**{self.owner_field: user})
            if self.action in self.public_actions:
                return (owned | self.public_queryset(qs)).distinct()
            return owned
        if self.action in self.public_actions:
            return self.public_queryset(qs)
        return qs.none()

    def staff_queryset(self, qs, user):
        return qs

    # ------------------------------------------------------------ audit hooks
    def set_owner(self, serializer):
        """Hook for owner-created rows (e.g. customer opening a ticket)."""
        return {}

    def perform_create(self, serializer):
        user = self.request.user
        extra = {}
        if user.is_authenticated and not user.has_code(self._manage_code()) and self.owner_field:
            extra = self.set_owner(serializer) or {}
        elif user.is_authenticated and self.owner_field and "__" not in self.owner_field \
                and self.owner_field not in serializer.validated_data:
            # Staff creating a personal record (alert, instructor profile, chat…) without naming its owner: it's theirs.
            from django.contrib.auth import get_user_model

            try:
                if self.queryset.model._meta.get_field(self.owner_field).related_model is get_user_model():
                    extra = {self.owner_field: user}
            except Exception:  # noqa: BLE001 - not a model field; leave as is
                pass
        instance = self._save_safely(serializer, **extra)
        audit(f"{self.module}.create", category=self.audit_category, target=instance)
        return instance

    def _save_safely(self, serializer, **extra):
        """Turn database constraint failures into clear 400 messages instead of server errors."""
        from django.db import IntegrityError, transaction

        try:
            with transaction.atomic():
                return serializer.save(**extra)
        except IntegrityError as e:
            msg = str(e)
            if "NOT NULL" in msg or "null value" in msg:
                import re

                m = re.search(r'column "([^"]+)"', msg) or re.search(r"\.(\w+)\s*$", msg)
                field = (m.group(1) if m else "non_field_errors").removesuffix("_id")
                raise ValidationError({field: ["This field is required."]})
            if "UNIQUE" in msg or "unique" in msg or "duplicate" in msg:
                raise ValidationError({"non_field_errors": ["This already exists — you can only have one."]})
            raise ValidationError({"non_field_errors": ["This couldn't be saved. Please check the details and try again."]})

    def perform_update(self, serializer):
        changed = {k: str(v)[:200] for k, v in serializer.validated_data.items()}
        instance = self._save_safely(serializer)
        audit(f"{self.module}.update", category=self.audit_category, target=instance, changes=changed)

    def perform_destroy(self, instance):
        audit(f"{self.module}.delete", category=self.audit_category, target=instance)
        instance.delete()

    def require(self, code):
        if not self.request.user.has_code(code):
            raise PermissionDenied(f"Missing permission: {code}")


class NetPilotReadOnlyViewSet(NetPilotViewSet):
    http_method_names = ["get", "head", "options"]


class UserByContactField(serializers.PrimaryKeyRelatedField):
    """Lets a customer share access by typing the other person's email or phone (people don't know user IDs).
    Staff tools may still send the numeric id."""

    def __init__(self, **kw):
        from django.contrib.auth import get_user_model

        kw.setdefault("queryset", get_user_model().objects.filter(is_active=True))
        super().__init__(**kw)

    def to_internal_value(self, data):
        text = str(data).strip()
        if text.isdigit() and len(text) < 9:
            return super().to_internal_value(text)
        from apps.accounts.validators import normalize_ke_phone

        qs = self.get_queryset()
        user = (qs.filter(email__iexact=text).first() if "@" in text
                else qs.filter(phone=normalize_ke_phone(text)).first())
        if not user:
            raise serializers.ValidationError("No NetPilot account uses that email or phone. Ask them to sign up first.")
        return user

    def to_representation(self, value):
        return value.pk


class BlankNotNullSerializer(serializers.ModelSerializer):
    """Forms send an emptied text box as null. For text fields that can't be null (they're stored as ""), take null as
    "empty" instead of refusing the whole save ("Enter a valid URL." for a blank terms link, "may not be null", ...)."""

    def to_internal_value(self, data):
        if hasattr(data, "items"):
            from django.db import models as dj

            fixed = None
            for name, value in data.items():
                if value is not None:
                    continue
                try:
                    mf = self.Meta.model._meta.get_field(name)
                except Exception:  # noqa: BLE001 — not a model field
                    continue
                if isinstance(mf, (dj.CharField, dj.TextField)) and not mf.null and mf.blank:
                    if fixed is None:
                        fixed = data.copy() if hasattr(data, "copy") else dict(data)
                    fixed[name] = ""
            if fixed is not None:
                data = fixed
        return super().to_internal_value(data)


def model_serializer(model_cls, fields="__all__", read_only=(), exclude=None, extra=None):
    """Build a ModelSerializer for simple models. Base audit fields are always read-only."""
    base_ro = [f for f in ("public_id", "created_at", "updated_at", "is_demo") if hasattr(model_cls, f)]
    meta_attrs = {"model": model_cls, "read_only_fields": list(base_ro) + list(read_only)}
    if exclude:
        meta_attrs["exclude"] = exclude
    else:
        meta_attrs["fields"] = fields
    attrs = {"Meta": type("Meta", (), meta_attrs)}
    attrs.update(extra or {})
    return type(f"{model_cls.__name__}Serializer", (BlankNotNullSerializer,), attrs)


class ApiDocsPermission(permissions.BasePermission):
    """The full API map helps attackers: open in development, signed-in staff only in production."""

    def has_permission(self, request, view):
        from django.conf import settings

        return settings.DEBUG or bool(request.user and request.user.is_authenticated and request.user.is_staff_member)
