from django.utils import timezone
from rest_framework import decorators, response, views
from rest_framework.exceptions import ValidationError

from apps.core.api import NetPilotViewSet
from apps.core.exceptions import IntegrationError

from . import services
from .models import (
    ContentFilterProfile,
    FamilyMember,
    GuestPass,
    HouseholdDevice,
    InternetSchedule,
    WiFiSettingsRequest,
    WiFiSurvey,
)
from .serializers import (
    ContentFilterProfileSerializer,
    DeviceConnectionLogSerializer,
    FamilyMemberSerializer,
    GuestPassSerializer,
    HouseholdDeviceSerializer,
    InternetScheduleSerializer,
    WiFiSettingsRequestSerializer,
    WiFiSurveySerializer,
)


def household_customer(user):
    c = getattr(user, "customer", None)
    if c:
        return c
    m = FamilyMember.objects.filter(user=user, can_manage_devices=True).select_related("customer").first()
    return m.customer if m else None


def require_household(user):
    c = household_customer(user)
    if c is None:
        raise ValidationError({"customer": ["Home controls need a customer account. Staff: choose the customer this is for."]})
    return c


class HomeViewSet(NetPilotViewSet):
    module = "home"
    owner_field = "customer__user"
    owner_actions = {"list", "retrieve", "create", "update", "partial_update", "destroy", "history", "block", "unblock"}
    owner_create = True

    def get_queryset(self):
        u = self.request.user
        if u.has_code("home.manage"):
            return self.queryset.all()
        c = household_customer(u)
        return self.queryset.filter(customer=c) if c else self.queryset.none()

    def is_allowed(self, action, user):
        return user.has_code("home.manage") or (household_customer(user) is not None and action in self.owner_actions)

    def is_allowed_object(self, action, user, obj):
        return True  # queryset scoped to the household

    def set_owner(self, serializer):
        return {"customer": require_household(self.request.user)}

    def perform_create(self, serializer):
        serializer.save(customer=require_household(self.request.user) if not self.request.user.has_code("home.manage")
                        else serializer.validated_data.get("customer") or require_household(self.request.user))

    def _apply(self):
        c = household_customer(self.request.user)
        try:
            return services.apply_policies(c) if c else None
        except IntegrationError as exc:
            return {"applied": False, "reason": str(exc)}


class FamilyMemberViewSet(HomeViewSet):
    queryset = FamilyMember.objects.all()
    serializer_class = FamilyMemberSerializer
    owner_actions = HomeViewSet.owner_actions | {"pause", "resume"}

    def perform_update(self, serializer):
        serializer.save()
        self._apply()  # a changed content filter reaches the router

    @decorators.action(detail=True, methods=["post"])
    def pause(self, request, pk=None):
        m = self.get_object()
        m.is_paused = True
        m.save(update_fields=["is_paused"])
        return response.Response({"member": FamilyMemberSerializer(m).data, "router": self._apply()})

    @decorators.action(detail=True, methods=["post"])
    def resume(self, request, pk=None):
        m = self.get_object()
        m.is_paused = False
        m.save(update_fields=["is_paused"])
        return response.Response({"member": FamilyMemberSerializer(m).data, "router": self._apply()})


class HouseholdDeviceViewSet(HomeViewSet):
    queryset = HouseholdDevice.objects.select_related("member")
    serializer_class = HouseholdDeviceSerializer
    http_method_names = ["get", "patch", "post", "delete"]
    owner_actions = HomeViewSet.owner_actions | {"sync"}

    def create(self, request, *args, **kwargs):
        raise ValidationError("Devices are discovered from your router; use the sync action.")

    @decorators.action(detail=False, methods=["post"])
    def sync(self, request):
        c = household_customer(request.user)
        if not c:
            raise ValidationError("No household.")
        try:
            return response.Response(services.sync_devices(c))
        except IntegrationError as exc:
            return response.Response({"supported": True, "error": str(exc)}, status=502)

    @decorators.action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        return response.Response(DeviceConnectionLogSerializer(self.get_object().history.order_by("-at")[:100], many=True).data)

    @decorators.action(detail=True, methods=["post"])
    def block(self, request, pk=None):
        d = self.get_object()
        d.is_blocked = True
        d.save(update_fields=["is_blocked"])
        return response.Response({"device": HouseholdDeviceSerializer(d).data, "router": self._apply()})

    @decorators.action(detail=True, methods=["post"])
    def unblock(self, request, pk=None):
        d = self.get_object()
        d.is_blocked = False
        d.save(update_fields=["is_blocked"])
        return response.Response({"device": HouseholdDeviceSerializer(d).data, "router": self._apply()})


class ContentFilterViewSet(HomeViewSet):
    """Changing a filter re-sends the family's rules to the managed home router (DNS goes to the family resolver)."""

    queryset = ContentFilterProfile.objects.all()
    serializer_class = ContentFilterProfileSerializer

    def perform_create(self, serializer):
        super().perform_create(serializer)
        self._apply()

    def perform_update(self, serializer):
        serializer.save()
        self._apply()

    def perform_destroy(self, instance):
        instance.delete()
        self._apply()


class InternetScheduleViewSet(HomeViewSet):
    queryset = InternetSchedule.objects.prefetch_related("devices")
    serializer_class = InternetScheduleSerializer

    def perform_create(self, serializer):
        super().perform_create(serializer)
        self._apply()

    def perform_update(self, serializer):
        serializer.save()
        self._apply()


class GuestPassViewSet(HomeViewSet):
    queryset = GuestPass.objects.all()
    serializer_class = GuestPassSerializer
    owner_actions = HomeViewSet.owner_actions | {"revoke"}

    def perform_create(self, serializer):
        d = serializer.validated_data
        if d["valid_until"] <= d["valid_from"]:
            raise ValidationError({"valid_until": "Must be after valid_from."})
        serializer.save(customer=require_household(self.request.user), access_code=GuestPass.new_code())

    @decorators.action(detail=True, methods=["post"])
    def revoke(self, request, pk=None):
        g = self.get_object()
        g.is_revoked = True
        g.save(update_fields=["is_revoked"])
        return response.Response(GuestPassSerializer(g).data)


class WiFiSettingsRequestViewSet(HomeViewSet):
    queryset = WiFiSettingsRequest.objects.all()
    serializer_class = WiFiSettingsRequestSerializer
    http_method_names = ["get", "post"]

    def perform_create(self, serializer):
        c = require_household(self.request.user)
        pw = serializer.validated_data.pop("new_password", None)
        req = serializer.save(customer=c, requested_by=self.request.user, new_password_set=bool(pw))
        router = services.managed_cpe(c)
        if not router:
            req.status = "needs_technician"
            req.result = {"message": "Your router isn't remotely manageable. Change it in the router app, or request support."}
        else:
            from apps.core.integrations import integration_mode

            if integration_mode("mikrotik") == "demo" or router.is_demo:
                req.status, req.result = "simulated", {"message": "Demo mode: no router was changed."}
            else:
                # Wireless config differs by RouterOS version/hardware; queue as an approved, audited config job.
                from apps.network.models import ConfigChange

                ConfigChange.objects.create(router=router, change_type="wifi_settings", description="Customer Wi-Fi change",
                                            payload={"ssid": req.new_ssid, "password_set": bool(pw)}, status="approved",
                                            requested_by=self.request.user)
                req.status = "queued"
        req.save()


class WiFiSurveyViewSet(HomeViewSet):
    queryset = WiFiSurvey.objects.all()
    serializer_class = WiFiSurveySerializer

    def perform_create(self, serializer):
        serializer.save(customer=require_household(self.request.user),
                        analysis=services.wifi_analysis(serializer.validated_data.get("readings", [])))


class GuestPassCheckView(views.APIView):
    """Used by a router/captive page to validate a guest pass code."""

    from rest_framework import permissions as _p

    permission_classes = [_p.AllowAny]

    def post(self, request):
        g = GuestPass.objects.filter(access_code=str(request.data.get("code", "")).upper(), is_revoked=False).first()
        now = timezone.now()
        if not g or not (g.valid_from <= now <= g.valid_until):
            return response.Response({"valid": False}, status=404)
        GuestPass.objects.filter(pk=g.pk).update(times_used=g.times_used + 1)
        return response.Response({"valid": True, "valid_until": g.valid_until, "data_limit_mb": g.data_limit_mb,
                                  "max_devices": g.max_devices})
