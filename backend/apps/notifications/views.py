from django.utils import timezone
from rest_framework import decorators, response, views
from rest_framework.exceptions import ValidationError

from apps.core.api import NetPilotViewSet
from apps.core.audit import audit

from .defaults import DEFAULTS
from .models import (Broadcast, Notification, NotificationDelivery, NotificationPreference, NotificationTemplate,
                     PushSubscription)
from .serializers import (BroadcastSerializer, NotificationDeliverySerializer, NotificationPreferenceSerializer,
                          NotificationSerializer, NotificationTemplateSerializer, PushSubscriptionSerializer)
from .services import render, segment_users, send_broadcast


class NotificationViewSet(NetPilotViewSet):
    """The signed-in user's notification centre."""

    queryset = Notification.objects.all()
    serializer_class = NotificationSerializer
    module = "notifications"
    owner_field = "user"
    owner_actions = {"list", "retrieve", "mark_read", "mark_all_read", "unread_count"}
    http_method_names = ["get", "post"]

    def get_queryset(self):
        return Notification.objects.filter(user=self.request.user)

    @decorators.action(detail=True, methods=["post"])
    def mark_read(self, request, pk=None):
        n = self.get_object()
        n.read_at = timezone.now()
        n.save(update_fields=["read_at"])
        return response.Response(NotificationSerializer(n).data)

    @decorators.action(detail=False, methods=["post"])
    def mark_all_read(self, request):
        Notification.objects.filter(user=request.user, read_at__isnull=True).update(read_at=timezone.now())
        return response.Response(status=204)

    @decorators.action(detail=False, methods=["get"])
    def unread_count(self, request):
        return response.Response({"count": Notification.objects.filter(user=request.user, read_at__isnull=True).count()})


class PreferenceView(views.APIView):
    def get(self, request):
        p, _ = NotificationPreference.objects.get_or_create(user=request.user)
        return response.Response(NotificationPreferenceSerializer(p).data)

    def patch(self, request):
        p, _ = NotificationPreference.objects.get_or_create(user=request.user)
        s = NotificationPreferenceSerializer(p, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        s.save()
        if "marketing_enabled" in request.data:
            request.user.marketing_consent = bool(request.data["marketing_enabled"])
            request.user.save(update_fields=["marketing_consent"])
        return response.Response(s.data)


class TemplateViewSet(NetPilotViewSet):
    queryset = NotificationTemplate.objects.all()
    serializer_class = NotificationTemplateSerializer
    module = "notifications"
    view_code = "notifications.manage"
    filterset_fields = ["code", "channel", "language"]
    audit_category = "settings"

    @decorators.action(detail=False, methods=["get"])
    def defaults(self, request):
        return response.Response({code: {lang: {"subject": s, "body": b} for lang, (s, b) in v.items()} for code, v in DEFAULTS.items()})

    @decorators.action(detail=False, methods=["post"])
    def preview(self, request):
        subject, body, _ = render(request.data.get("code", "generic"), request.data.get("channel", "sms"),
                                  request.data.get("language", "en"), request.data.get("context", {}))
        return response.Response({"subject": subject, "body": body})


class DeliveryViewSet(NetPilotViewSet):
    queryset = NotificationDelivery.objects.select_related("user")
    serializer_class = NotificationDeliverySerializer
    module = "notifications"
    view_code = "notifications.manage"
    http_method_names = ["get"]
    filterset_fields = ["channel", "status", "code", "user"]
    search_fields = ["destination", "code"]


class PushSubscriptionViewSet(NetPilotViewSet):
    queryset = PushSubscription.objects.all()
    serializer_class = PushSubscriptionSerializer
    module = "notifications"
    owner_field = "user"
    owner_create = True
    owner_actions = {"list", "create", "destroy"}

    def set_owner(self, serializer):
        return {"user": self.request.user}


class BroadcastViewSet(NetPilotViewSet):
    queryset = Broadcast.objects.all()
    serializer_class = BroadcastSerializer
    module = "notifications"
    view_code = "notifications.manage"
    filterset_fields = ["status", "segment", "is_marketing"]

    def perform_create(self, serializer):
        b = serializer.save(created_by=self.request.user)
        audit("broadcast.create", target=b)

    @decorators.action(detail=True, methods=["get"])
    def audience(self, request, pk=None):
        return response.Response({"recipients": segment_users(self.get_object()).count()})

    @decorators.action(detail=True, methods=["post"])
    def submit(self, request, pk=None):
        b = self.get_object()
        b.status = "pending_approval" if b.is_marketing else "approved"
        b.save(update_fields=["status"])
        return response.Response(BroadcastSerializer(b).data)

    @decorators.action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        b = self.get_object()
        if b.created_by_id == request.user.pk and not request.user.role in ("isp_owner", "super_admin"):
            raise ValidationError("Another manager must approve marketing you created.")
        b.status, b.approved_by = "approved", request.user
        b.save()
        audit("broadcast.approve", target=b)
        return response.Response(BroadcastSerializer(b).data)

    @decorators.action(detail=True, methods=["post"])
    def send(self, request, pk=None):
        b = self.get_object()
        n = send_broadcast(b)
        audit("broadcast.send", target=b, metadata={"recipients": n})
        return response.Response(BroadcastSerializer(b).data)
