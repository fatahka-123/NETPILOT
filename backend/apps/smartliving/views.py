import hashlib
import hmac
import os

from django.db.models import Count, Q
from rest_framework import decorators, permissions, response, views
from rest_framework.exceptions import PermissionDenied

from apps.core.api import NetPilotViewSet

from . import services
from .models import Automation, DeviceEvent, DeviceGroup, Property, PropertyMember, Room, SmartDevice
from .serializers import (AutomationSerializer, DeviceEventSerializer, DeviceGroupSerializer, PropertyMemberSerializer,
                          PropertySerializer, RoomSerializer, SmartDeviceSerializer)


class PropertyScoped(NetPilotViewSet):
    module = "smartliving"
    prop_path = "property"
    admin_actions = {"create", "update", "partial_update", "destroy"}

    def get_queryset(self):
        u = self.request.user
        if u.has_code("smartliving.manage"):
            return self.queryset.all()
        return self.queryset.filter(Q(**{f"{self.prop_path}__owner": u}) | Q(**{f"{self.prop_path}__members__user": u})).distinct()

    def is_allowed(self, action, user):
        return user.is_authenticated

    def _prop(self, obj):
        return obj if isinstance(obj, Property) else getattr(obj, "property")

    def is_allowed_object(self, action, user, obj):
        if user.has_code("smartliving.manage"):
            return True
        role, _ = services.member_role(user, self._prop(obj))
        if action in self.admin_actions:
            return role in ("owner", "admin")
        return bool(role)

    def perform_create(self, serializer):
        prop = serializer.validated_data.get("property")
        if prop is not None:
            role, _ = services.member_role(self.request.user, prop)
            if role not in ("owner", "admin") and not self.request.user.has_code("smartliving.manage"):
                raise PermissionDenied()
        serializer.save()


class PropertyViewSet(PropertyScoped):
    queryset = Property.objects.all()
    serializer_class = PropertySerializer

    def get_queryset(self):
        u = self.request.user
        if u.has_code("smartliving.manage"):
            return Property.objects.all()
        return Property.objects.filter(Q(owner=u) | Q(members__user=u)).distinct()

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)

    @decorators.action(detail=True, methods=["get"])
    def dashboard(self, request, pk=None):
        p = self.get_object()
        devices = p.devices.select_related("room")
        return response.Response({
            "property": PropertySerializer(p).data,
            "rooms": [{"id": r.id, "name": r.name, "devices": SmartDeviceSerializer(r.devices.all(), many=True).data} for r in p.rooms.all()],
            "unassigned": SmartDeviceSerializer(devices.filter(room=None), many=True).data,
            "offline": devices.filter(is_online=False).count(),
            "low_battery": list(devices.filter(battery_percent__lte=20).values("id", "name", "battery_percent")),
            "automations": AutomationSerializer(p.automations.all(), many=True).data,
            "recent_events": DeviceEventSerializer(DeviceEvent.objects.filter(device__property=p)[:20], many=True).data,
            "simulated": p.hub_type == "demo",
        })


class PropertyMemberViewSet(PropertyScoped):
    queryset = PropertyMember.objects.select_related("user")
    serializer_class = PropertyMemberSerializer


class RoomViewSet(PropertyScoped):
    queryset = Room.objects.all()
    serializer_class = RoomSerializer


class SmartDeviceViewSet(PropertyScoped):
    queryset = SmartDevice.objects.select_related("property", "room")
    serializer_class = SmartDeviceSerializer
    filterset_fields = ["property", "room", "device_type"]

    @decorators.action(detail=True, methods=["post"])
    def command(self, request, pk=None):
        return response.Response(services.send_command(request.user, self.get_object(), request.data.get("command"),
                                                       request.data.get("params")))

    @decorators.action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        return response.Response(DeviceEventSerializer(self.get_object().events.all()[:100], many=True).data)

    @decorators.action(detail=True, methods=["post"])
    def refresh(self, request, pk=None):
        from .adapters import adapter_for

        d = self.get_object()
        r = adapter_for(d.property).refresh(d)
        d.state, d.is_online = r["state"], r["online"]
        d.save(update_fields=["state", "is_online"])
        return response.Response(SmartDeviceSerializer(d).data)


class DeviceGroupViewSet(PropertyScoped):
    queryset = DeviceGroup.objects.prefetch_related("devices")
    serializer_class = DeviceGroupSerializer

    @decorators.action(detail=True, methods=["post"])
    def command(self, request, pk=None):
        g = self.get_object()
        return response.Response([services.send_command(request.user, d, request.data.get("command"), request.data.get("params"))
                                  for d in g.devices.all()])


class AutomationViewSet(PropertyScoped):
    queryset = Automation.objects.select_related("property")
    serializer_class = AutomationSerializer

    @decorators.action(detail=True, methods=["post"])
    def run(self, request, pk=None):
        return response.Response({"results": services.run_automation(self.get_object(), "manual")})


class HubWebhookView(views.APIView):
    """Hub pushes device events: X-NetPilot-Signature = HMAC-SHA256(body, SMARTHOME_WEBHOOK_SECRET)."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def post(self, request):
        secret = os.environ.get("SMARTHOME_WEBHOOK_SECRET", "")
        exp = hmac.new(secret.encode(), request.body, hashlib.sha256).hexdigest() if secret else None
        if not exp or not hmac.compare_digest(exp, request.headers.get("X-NetPilot-Signature", "")):
            return response.Response(status=401)
        d = SmartDevice.objects.filter(entity_id=request.data.get("entity_id")).first()
        if not d:
            return response.Response(status=404)
        services.handle_device_event(d, request.data.get("event", "state_changed"), request.data.get("data", {}))
        return response.Response({"ok": True})
