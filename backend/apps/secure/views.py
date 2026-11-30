import hashlib
import hmac
import time

from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from rest_framework import decorators, permissions, response, views
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.api import NetPilotViewSet
from apps.core.audit import audit

from . import services
from .models import (Camera, CameraAccessGrant, CameraAccessLog, Recording, SecurityCheck, SecurityDevice, SecurityEvent,
                     SecurityIncidentReport, SecuritySite)
from .serializers import (CameraAccessGrantSerializer, CameraAccessLogSerializer, CameraSerializer, RecordingSerializer,
                          SecurityCheckSerializer, SecurityDeviceSerializer, SecurityEventSerializer,
                          SecurityIncidentReportSerializer, SecuritySiteSerializer)


class SiteScoped(NetPilotViewSet):
    module = "secure"
    site_path = "site"

    def get_queryset(self):
        u = self.request.user
        if u.has_code("secure.manage"):
            return self.queryset.all()
        own = Q(**{f"{self.site_path}__customer__user": u})
        granted = Q(**{f"{self.site_path}__access_grants__user": u})
        return self.queryset.filter(own | granted).distinct()

    def is_allowed(self, action, user):
        return True if user.has_code("secure.manage") else action in ("list", "retrieve", "create", "update", "partial_update",
                                                                       "destroy", "stream", "acknowledge", "arm", "disarm")

    def is_allowed_object(self, action, user, obj):
        if user.has_code("secure.manage"):
            return True
        site = obj if isinstance(obj, SecuritySite) else getattr(obj, "site", None) or obj.camera.site
        if site.customer.user_id == user.pk:
            return True
        return action in ("list", "retrieve", "stream", "acknowledge")  # grantees: view-level only

    def perform_create(self, serializer):
        site = serializer.validated_data.get("site")
        if site and not self.request.user.has_code("secure.manage") and site.customer.user_id != self.request.user.pk:
            raise PermissionDenied()
        super().perform_create(serializer)


class SecuritySiteViewSet(SiteScoped):
    queryset = SecuritySite.objects.select_related("customer")
    serializer_class = SecuritySiteSerializer
    site_path = "pk__in"

    def get_queryset(self):
        u = self.request.user
        if u.has_code("secure.manage"):
            return SecuritySite.objects.all()
        return SecuritySite.objects.filter(Q(customer__user=u) | Q(access_grants__user=u)).distinct()

    def perform_create(self, serializer):
        u = self.request.user
        if u.has_code("secure.manage"):
            serializer.save()
        else:
            serializer.save(customer=u.customer)


class CameraViewSet(SiteScoped):
    queryset = Camera.objects.select_related("site__customer")
    serializer_class = CameraSerializer
    filterset_fields = ["site", "status", "provider"]

    @decorators.action(detail=True, methods=["post"])
    def stream(self, request, pk=None):
        """Issue a short-lived signed stream ticket (the media gateway validates it). Every view is logged."""
        cam = self.get_object()
        level = "live_playback" if request.data.get("playback") else "live"
        if not services.can_access(request.user, cam, level):
            raise PermissionDenied("You don't have access to this camera.")
        if not cam._stream_url and cam.provider == "onvif":
            raise ValidationError("Stream not configured for this camera.")
        exp = int(time.time()) + 300
        sig = hmac.new(settings.SECRET_KEY.encode(), f"{cam.pk}:{request.user.pk}:{exp}:{level}".encode(), hashlib.sha256).hexdigest()
        services.log_access(request.user, cam, "view_recording" if level != "live" else "view_live")
        return response.Response({"camera": cam.pk, "ticket": f"{cam.pk}.{request.user.pk}.{exp}.{level}.{sig}", "expires": exp,
                                  "gateway_path": f"/media/cameras/{cam.pk}/{'playback' if level != 'live' else 'live'}.m3u8",
                                  "provider": cam.provider,
                                  "note": "Video is served by the configured media gateway / provider SDK, never by the API itself."})

    @decorators.action(detail=True, methods=["get"])
    def access_log(self, request, pk=None):
        cam = self.get_object()
        if not (request.user.has_code("secure.manage") or cam.site.customer.user_id == request.user.pk):
            raise PermissionDenied()
        return response.Response(CameraAccessLogSerializer(cam.access_logs.order_by("-at")[:200], many=True).data)


class SecurityDeviceViewSet(SiteScoped):
    queryset = SecurityDevice.objects.select_related("site")
    serializer_class = SecurityDeviceSerializer

    @decorators.action(detail=True, methods=["post"])
    def arm(self, request, pk=None):
        d = self.get_object()
        d.is_armed = True
        d.save(update_fields=["is_armed"])
        audit("secure.armed", target=d)
        return response.Response(SecurityDeviceSerializer(d).data)

    @decorators.action(detail=True, methods=["post"])
    def disarm(self, request, pk=None):
        d = self.get_object()
        d.is_armed = False
        d.save(update_fields=["is_armed"])
        audit("secure.disarmed", target=d)
        return response.Response(SecurityDeviceSerializer(d).data)


class SecurityEventViewSet(SiteScoped):
    queryset = SecurityEvent.objects.select_related("site", "camera")
    serializer_class = SecurityEventSerializer
    http_method_names = ["get", "post"]
    filterset_fields = ["site", "kind", "acknowledged"]

    def create(self, request, *args, **kwargs):
        raise ValidationError("Events arrive from device integrations via the webhook.")

    @decorators.action(detail=True, methods=["post"])
    def acknowledge(self, request, pk=None):
        e = self.get_object()
        e.acknowledged = True
        e.save(update_fields=["acknowledged"])
        return response.Response(SecurityEventSerializer(e).data)


class CameraAccessGrantViewSet(SiteScoped):
    queryset = CameraAccessGrant.objects.select_related("site", "user")
    serializer_class = CameraAccessGrantSerializer

    def perform_create(self, serializer):
        site = serializer.validated_data["site"]
        if site.customer.user_id != self.request.user.pk and not self.request.user.has_code("secure.manage"):
            raise PermissionDenied("Only the site owner can grant camera access.")
        g = serializer.save(granted_by=self.request.user)
        audit("secure.access_granted", target=g, metadata={"user": g.user_id, "level": g.level})


class RecordingViewSet(SiteScoped):
    queryset = Recording.objects.select_related("camera__site").filter(deleted_at__isnull=True)
    serializer_class = RecordingSerializer
    site_path = "camera__site"
    http_method_names = ["get", "delete"]
    filterset_fields = ["camera", "storage_location", "trigger"]

    def list(self, request, *args, **kwargs):
        qs = self.filter_queryset(self.get_queryset())
        allowed = [r for r in qs[:500] if services.can_access(request.user, r.camera, "live_playback") or request.user.has_code("secure.manage")]
        return response.Response(RecordingSerializer(allowed, many=True).data)

    def perform_destroy(self, instance):
        if instance.camera.site.customer.user_id != self.request.user.pk:
            raise PermissionDenied("Only the site owner can delete recordings.")
        instance.deleted_at = timezone.now()
        instance.save(update_fields=["deleted_at"])
        services.log_access(self.request.user, instance.camera, "delete_recording")


class SecurityCheckView(views.APIView):
    def post(self, request):
        c = getattr(request.user, "customer", None)
        if not c:
            raise ValidationError("Customer account required.")
        r = services.security_check(c)
        chk = SecurityCheck.objects.create(customer=c, findings=r["findings"], score=r["score"])
        return response.Response(SecurityCheckSerializer(chk).data)


class SecurityIncidentReportViewSet(NetPilotViewSet):
    queryset = SecurityIncidentReport.objects.select_related("customer")
    serializer_class = SecurityIncidentReportSerializer
    module = "secure"
    owner_field = "customer__user"
    owner_create = True

    def set_owner(self, serializer):
        return {"customer": self.request.user.customer}

    def perform_create(self, serializer):
        rep = serializer.save(customer=self.request.user.customer)
        from apps.support.services import open_ticket

        rep.ticket = open_ticket(customer=rep.customer, subject=f"Security incident: {rep.get_category_display()}",
                                 description=rep.description, category="security", priority="high", author=self.request.user)
        rep.save(update_fields=["ticket"])


class SecurityWebhookView(views.APIView):
    """Device/camera providers post events here: X-NetPilot-Signature = HMAC-SHA256(body, SECURE_WEBHOOK_SECRET)."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def post(self, request):
        secret = getattr(settings, "SECURE_WEBHOOK_SECRET", "") or __import__("os").environ.get("SECURE_WEBHOOK_SECRET", "")
        sig = request.headers.get("X-NetPilot-Signature", "")
        expected = hmac.new(secret.encode(), request.body, hashlib.sha256).hexdigest() if secret else None
        if not expected or not hmac.compare_digest(sig, expected):
            return response.Response({"detail": "Invalid signature"}, status=401)
        cam = Camera.objects.filter(external_id=request.data.get("camera_external_id")).first()
        dev = SecurityDevice.objects.filter(external_id=request.data.get("device_external_id")).first()
        site = (cam.site if cam else dev.site if dev else None)
        if not site:
            return response.Response({"detail": "Unknown device"}, status=404)
        ev = SecurityEvent.objects.create(site=site, camera=cam, device=dev, kind=request.data.get("kind", "motion"),
                                          occurred_at=timezone.now(), snapshot_url=request.data.get("snapshot_url", "")[:200])
        if (cam and cam.motion_alerts) or (dev and dev.is_armed):
            from apps.notifications.services import notify

            notify(site.customer.user, "security_alert", {"message": f"{ev.get_kind_display()} at {site.name}"},
                   channels=["in_app", "push", "sms"])
        return response.Response({"event": ev.id})
