from django.db import connection
from django.http import JsonResponse
from rest_framework import views as drf_views
from rest_framework import decorators, parsers, permissions, response, serializers, viewsets
from rest_framework.exceptions import PermissionDenied

from .api import HasCode, NetPilotViewSet
from .audit import audit
from .integrations import logged_call
from .models import (Announcement, Attachment, AuditLog, CompanyProfile, DataRetentionPolicy, IntegrationConfig,
                     IntegrationLog, PrivacyRequest, SystemSetting, Testimonial)
from .reports import export
from .search import global_search
from .serializers import (AnnouncementSerializer, AttachmentSerializer, AuditLogSerializer, CompanyProfileSerializer,
                          DataRetentionPolicySerializer, IntegrationConfigSerializer, IntegrationLogSerializer,
                          PrivacyRequestSerializer, SystemSettingSerializer, TestimonialSerializer)
from .uploads import validate_upload


def health(request):
    """Liveness for the hosting platform: the database answers, and (when asked with ?web=1, as the platform's
    health check is) the web front end accepts connections too. Anything down → 503, so a broken instance is never
    put in front of customers."""
    import socket

    try:
        with connection.cursor() as c:
            c.execute("SELECT 1")
        db = "ok"
    except Exception:
        db = "error"
    out = {"database": db}
    full = request.GET.get("full") == "1"  # for the outside outage monitor: also the background jobs
    if request.GET.get("web") == "1" or full:
        try:
            with socket.create_connection(("127.0.0.1", 3000), timeout=2):
                out["web"] = "ok"
        except OSError:
            out["web"] = "error"
    if full and db == "ok":
        out["background_jobs"] = _background_jobs()
    ok = all(v == "ok" for v in out.values())
    return JsonResponse({"status": "ok" if ok else "degraded", **out}, status=200 if ok else 503)


def _background_jobs():
    """'ok' when the scheduler (payments check, activations, expiries, reminders) has said it is alive in the last
    5 minutes. It says so every minute; a deploy overlap is covered because the old one keeps running until it stops."""
    from datetime import timedelta

    from django.conf import settings
    from django.utils import timezone
    from django.utils.dateparse import parse_datetime

    if getattr(settings, "REDIS_URL", ""):  # a separate Celery worker runs the jobs: not checked from here
        return "ok"
    beat = SystemSetting.objects.filter(key="scheduler.heartbeat").values_list("value", flat=True).first()
    at = parse_datetime(str(beat)) if beat else None
    return "ok" if at and timezone.now() - at < timedelta(minutes=5) else "stopped"


class CompanyProfileViewSet(NetPilotViewSet):
    queryset = CompanyProfile.objects.all()
    serializer_class = CompanyProfileSerializer
    module = "settings"
    view_code = "settings.manage"
    public_actions = {"list", "retrieve"}  # branding is public
    audit_category = "settings"

    def public_queryset(self, qs):
        return qs


class SystemSettingViewSet(NetPilotViewSet):
    queryset = SystemSetting.objects.all()
    serializer_class = SystemSettingSerializer
    module = "settings"
    view_code = "settings.manage"
    filterset_fields = ["category"]
    audit_category = "settings"


class IntegrationConfigViewSet(NetPilotViewSet):
    queryset = IntegrationConfig.objects.all()
    serializer_class = IntegrationConfigSerializer
    module = "integrations"
    filterset_fields = ["kind", "mode", "status"]
    audit_category = "settings"

    @decorators.action(detail=True, methods=["post"])
    def test(self, request, pk=None):
        """Runs the integration's connectivity check and records the result."""
        cfg = self.get_object()
        from .integration_tests import run_check

        try:
            with logged_call(cfg.kind, "connectivity_test", mode=cfg.mode, integration=cfg) as rec:
                result = run_check(cfg)
                rec["response"] = result
        except Exception as exc:
            return response.Response({"ok": False, "error": str(exc)}, status=200)
        return response.Response({"ok": True, **result})


class IntegrationLogViewSet(NetPilotViewSet):
    queryset = IntegrationLog.objects.all()
    serializer_class = IntegrationLogSerializer
    module = "integrations"
    http_method_names = ["get"]
    filterset_fields = ["kind", "success", "mode"]


class AuditLogViewSet(NetPilotViewSet):
    queryset = AuditLog.objects.select_related("actor")
    serializer_class = AuditLogSerializer
    module = "audit"
    http_method_names = ["get"]
    filterset_fields = ["category", "action", "actor", "target_type", "target_id"]
    search_fields = ["action", "actor_label", "target_repr"]

    @decorators.action(detail=False, methods=["get"])
    def export(self, request):
        qs = self.filter_queryset(self.get_queryset())[:5000]
        return export(request, "audit-log", "Audit log", ["Time", "Actor", "Category", "Action", "Target", "IP"],
                      ((a.created_at, a.actor_label, a.category, a.action, a.target_repr, a.ip_address) for a in qs))


class AnnouncementViewSet(NetPilotViewSet):
    queryset = Announcement.objects.all()
    serializer_class = AnnouncementSerializer
    module = "notifications"
    view_code = "notifications.manage"
    public_actions = {"list", "retrieve"}

    def public_queryset(self, qs):
        from django.db.models import Q
        from django.utils import timezone

        now = timezone.now()
        return qs.filter(is_published=True).filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))\
            .filter(Q(publish_at__isnull=True) | Q(publish_at__lte=now))  # scheduled: only from its publish time

    def get_queryset(self):
        user = self.request.user
        if user.is_authenticated and not user.has_code("notifications.manage"):
            return self.public_queryset(Announcement.objects.all())
        return super().get_queryset()

    def perform_create(self, serializer):
        instance = serializer.save(author=self.request.user)
        audit("announcement.create", target=instance)


class DataRetentionPolicyViewSet(NetPilotViewSet):
    queryset = DataRetentionPolicy.objects.all()
    serializer_class = DataRetentionPolicySerializer
    module = "settings"
    view_code = "audit.view"


class PrivacyRequestViewSet(NetPilotViewSet):
    queryset = PrivacyRequest.objects.select_related("user")
    serializer_class = PrivacyRequestSerializer
    module = "customers"
    manage_code = "customers.manage"
    owner_field = "user"
    owner_create = True
    audit_category = "data_access"

    def set_owner(self, serializer):
        return {"user": self.request.user}

    @decorators.action(detail=True, methods=["post"])
    def fulfil(self, request, pk=None):
        self.require("customers.manage")
        req = self.get_object()
        from .privacy import fulfil_request

        fulfil_request(req, request.user)
        return response.Response(PrivacyRequestSerializer(req).data)


class AttachmentViewSet(NetPilotViewSet):
    queryset = Attachment.objects.all()
    serializer_class = AttachmentSerializer
    module = "support"
    owner_field = "owner"
    owner_create = True
    owner_actions = {"list", "retrieve", "destroy"}
    parser_classes = [parsers.MultiPartParser]

    def perform_create(self, serializer):
        f = self.request.FILES.get("file")
        if not f:
            from rest_framework.exceptions import ValidationError

            raise ValidationError({"file": "A file is required."})
        validate_upload(f)
        serializer.save(owner=self.request.user, original_name=f.name[:255],
                        content_type=getattr(f, "content_type", "")[:100], size=f.size)


class SearchViewSet(viewsets.ViewSet):
    permission_classes = [permissions.IsAuthenticated]

    def list(self, request):
        return response.Response({"results": global_search(request.user, request.query_params.get("q", ""))})


class TestimonialViewSet(NetPilotViewSet):
    queryset = Testimonial.objects.all()
    serializer_class = TestimonialSerializer
    module = "notifications"
    view_code = "notifications.manage"
    public_actions = {"list"}

    def public_queryset(self, qs):
        return qs.filter(is_published=True, consent_recorded_at__isnull=False)

    def get_queryset(self):
        if self.request.user.is_authenticated and self.request.user.has_code("notifications.manage"):
            return super().get_queryset()
        return self.public_queryset(Testimonial.objects.all())

    def perform_update(self, serializer):
        if serializer.validated_data.get("is_published") and not (serializer.instance.consent_recorded_at or
                                                                  serializer.validated_data.get("consent_recorded_at")):
            from rest_framework.exceptions import ValidationError

            raise ValidationError("Record the customer's consent before publishing a testimonial.")
        super().perform_update(serializer)


from rest_framework import serializers as _serializers

from .models import SecurityAlert


class SecurityAlertSerializer(_serializers.ModelSerializer):
    severity_label = _serializers.CharField(source="get_severity_display", read_only=True)
    kind_label = _serializers.CharField(source="get_kind_display", read_only=True)
    acknowledged_by_name = _serializers.SerializerMethodField()

    class Meta:
        model = SecurityAlert
        fields = ["id", "severity", "severity_label", "kind", "kind_label", "code", "title", "detail", "actor_label",
                  "target_repr", "ip_address", "count", "created_at", "last_seen_at", "acknowledged_at",
                  "acknowledged_by_name", "note", "audit"]

    def get_acknowledged_by_name(self, a):
        u = a.acknowledged_by
        return (u.get_full_name() or u.email) if u else ""


class SecurityAlertViewSet(viewsets.ReadOnlyModelViewSet):
    """Admin → Security & fraud: alerts raised from the audit trail, newest first, with acknowledge."""

    serializer_class = SecurityAlertSerializer
    permission_classes = [HasCode.of("audit.view")]
    filterset_fields = ["severity", "kind", "code"]
    search_fields = ["title", "detail", "actor_label", "target_repr"]

    def get_queryset(self):
        from .models import SecurityAlert

        qs = SecurityAlert.objects.select_related("acknowledged_by")
        state = self.request.query_params.get("state")
        if state == "open":
            qs = qs.filter(acknowledged_at__isnull=True)
        elif state == "done":
            qs = qs.filter(acknowledged_at__isnull=False)
        return qs

    @decorators.action(detail=False, methods=["get"])
    def summary(self, request):
        from datetime import timedelta

        from django.db.models import Count
        from django.utils import timezone

        from .models import SecurityAlert

        open_qs = SecurityAlert.objects.filter(acknowledged_at__isnull=True)
        by = {r["severity"]: r["n"] for r in open_qs.values("severity").annotate(n=Count("id"))}
        day = SecurityAlert.objects.filter(last_seen_at__gte=timezone.now() - timedelta(days=1))
        from .live import live_mode, scheduler_alive
        from .models import SystemSetting

        alive = scheduler_alive()
        if not alive and SystemSetting.get("scheduler.heartbeat"):
            # The background jobs stopped: nobody is cutting off expired customers or confirming payments.
            from .operations import _alert

            _alert("ops.scheduler_stopped", "critical", "Automatic jobs have stopped",
                   "Cut-offs, renewals, reminders and payment checks haven't run for 10+ minutes. Restart the service "
                   "in Render (Manual deploy → Restart) and check the logs.")
        open_qs = SecurityAlert.objects.filter(acknowledged_at__isnull=True)
        by = {r["severity"]: r["n"] for r in open_qs.values("severity").annotate(n=Count("id"))}
        return response.Response({"open_critical": by.get("critical", 0), "open_warning": by.get("warning", 0),
                                  "open_info": by.get("info", 0), "last_24h": day.count(),
                                  "by_kind": {r["kind"]: r["n"] for r in open_qs.values("kind").annotate(n=Count("id"))},
                                  # None until the scheduler has reported in once (e.g. right after a deploy)
                                  "automation_ok": alive if SystemSetting.get("scheduler.heartbeat") else None,
                                  "live": live_mode(),
                                  "last_report": SystemSetting.get("operations.last_daily_report")})

    @decorators.action(detail=True, methods=["post"])
    def acknowledge(self, request, pk=None):
        from django.utils import timezone

        a = self.get_object()
        # Nobody marks their own alarm as "reviewed": an alert about you needs someone who manages permissions.
        if a.actor_id == request.user.id and not request.user.has_code("permissions.manage"):
            audit("staff.blocked", category="permission", target=a, metadata={"attempt": "review an alert about themselves"})
            raise PermissionDenied("An alert about your own actions must be reviewed by another administrator.")
        a.acknowledged_by, a.acknowledged_at = request.user, timezone.now()
        a.note = (request.data.get("note") or "")[:500]
        a.save(update_fields=["acknowledged_by", "acknowledged_at", "note"])
        audit("security.alert_reviewed", category="general", target=a, metadata={"note": a.note})
        return response.Response(self.get_serializer(a).data)

    @decorators.action(detail=False, methods=["post"])
    def acknowledge_all(self, request):
        from django.utils import timezone

        from .models import SecurityAlert

        if request.user.role not in ("super_admin", "isp_owner"):
            raise PermissionDenied("Only the owner can mark alerts reviewed in bulk.")
        sev = request.data.get("severity")
        qs = SecurityAlert.objects.filter(acknowledged_at__isnull=True)
        if sev:
            qs = qs.filter(severity=sev)
        if not sev or sev == "critical":
            qs = qs.exclude(severity="critical")  # critical alerts are reviewed one by one
        n = qs.exclude(actor=request.user).update(acknowledged_by=request.user, acknowledged_at=timezone.now(), note="Marked reviewed in bulk")
        audit("security.alerts_bulk_reviewed", category="general", metadata={"count": n, "severity": sev or "all"})
        return response.Response({"acknowledged": n})


class GoLiveView(drf_views.APIView):
    """Admin → Go live: what still needs doing before real customers, and the switch itself (owner only)."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if not request.user.has_code("permissions.manage"):
            raise PermissionDenied()
        from .live import readiness

        return response.Response(readiness())

    def post(self, request):
        from .live import lock_demo_accounts, readiness
        from .models import SystemSetting

        if request.user.role not in ("super_admin", "isp_owner"):
            raise PermissionDenied("Only the owner can switch the system to live.")
        r = readiness()
        if not r["can_go_live"]:
            blocking = [i["label"] for i in r["items"] if i["blocking"]]
            return response.Response({"detail": "Not ready yet: " + "; ".join(blocking), **r}, status=400)
        if str(request.data.get("confirm", "")).upper() != "GO LIVE":
            return response.Response({"detail": 'Type GO LIVE to confirm.'}, status=400)
        SystemSetting.objects.update_or_create(key="system.live_mode", defaults={"value": True, "category": "security"})
        locked = lock_demo_accounts()
        audit("system.go_live", category="settings", metadata={"demo_accounts_locked": locked})
        from . import security_alerts

        security_alerts.record(code="system.go_live", severity="warning", kind="settings", title="System switched to live",
                               detail=f"{request.user.email} switched NetPilot to live. {locked} demo accounts were switched off; "
                                      "simulated payments are now refused.", actor=request.user, actor_label=request.user.email)
        return response.Response(readiness())


class InboxView(drf_views.APIView):
    """Admin → Communications: every message, enquiry and request in one list (owner / permissions.manage)."""

    permission_classes = [permissions.IsAuthenticated]

    def _check(self, request):
        if not request.user.has_code("permissions.manage"):
            raise PermissionDenied("The communications overview is for the owner and administrators.")

    def get(self, request):
        self._check(request)
        from . import inbox

        items = inbox.collect()
        view = request.query_params.get("view", "attention")
        kind = request.query_params.get("kind")
        shown = [i for i in items if (view == "all" or (view == "attention" and i["needs_attention"])
                                      or (view == "overdue" and i["overdue"]) or (view == "unseen" and i["unseen"])
                                      or (view == "handled" and i["handled"]))]
        if kind:
            shown = [i for i in shown if i["kind"] == kind]
        from apps.accounts.models import User
        from apps.accounts.rbac import STAFF_ROLES

        staff = [{"id": u.pk, "name": u.get_full_name() or u.email, "role": u.get_role_display()}
                 for u in User.objects.filter(is_active=True, role__in=STAFF_ROLES).order_by("first_name")]
        return response.Response({"summary": inbox.summary(items), "items": shown[:300], "staff": staff,
                                  "kinds": inbox.KIND_LABEL})

    def post(self, request):
        self._check(request)
        from apps.accounts.models import User

        from . import inbox

        assignee = None
        if request.data.get("assignee"):
            assignee = User.objects.filter(pk=request.data["assignee"], is_active=True).first()
        try:
            msg = inbox.act(request.user, str(request.data.get("key", "")), str(request.data.get("action", "")),
                            body=str(request.data.get("body", "")), assignee=assignee)
        except (ValueError, LookupError) as exc:
            return response.Response({"detail": str(exc)}, status=400)
        except Exception as exc:  # noqa: BLE001 — e.g. the item was deleted meanwhile
            if exc.__class__.__name__ == "DoesNotExist":
                return response.Response({"detail": "That item no longer exists."}, status=404)
            raise
        return response.Response({"detail": msg})


class FirewallBanSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    ip_address = serializers.IPAddressField()
    reason = serializers.CharField(max_length=200)
    created_at = serializers.DateTimeField(read_only=True)
    expires_at = serializers.DateTimeField(read_only=True)
    lifted_at = serializers.DateTimeField(read_only=True)
    automatic = serializers.SerializerMethodField()
    active = serializers.SerializerMethodField()
    by = serializers.SerializerMethodField()

    def get_automatic(self, b) -> bool:
        return b.created_by_id is None

    def get_active(self, b) -> bool:
        from django.utils import timezone

        return b.lifted_at is None and b.expires_at > timezone.now()

    def get_by(self, b) -> str:
        u = b.lifted_by or b.created_by
        return (u.get_full_name() or u.email) if u else ""


class FirewallBanViewSet(viewsets.ReadOnlyModelViewSet):
    """Admin → Security: addresses NetPilot's firewall is blocking. Owner can unblock, or block one by hand."""

    serializer_class = FirewallBanSerializer
    permission_classes = [HasCode.of("audit.view")]

    def get_queryset(self):
        from django.utils import timezone

        from .models import FirewallBan

        qs = FirewallBan.objects.select_related("created_by", "lifted_by")
        if self.request.query_params.get("state") == "active":
            qs = qs.filter(lifted_at=None, expires_at__gt=timezone.now())
        return qs

    def _owner_only(self, request):
        from apps.ops.services import is_owner

        if not is_owner(request.user):
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied("Only the owner can block or unblock addresses.")

    def create(self, request):
        from datetime import timedelta

        from . import firewall

        self._owner_only(request)
        s = FirewallBanSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        ip = s.validated_data["ip_address"]
        if ip == firewall.client_ip(request):
            return response.Response({"detail": "That's the address you're using right now."}, status=400)
        days = max(1, min(int(request.data.get("days") or 30), 365))
        entry = firewall.ban(ip, s.validated_data["reason"], by=request.user, duration=timedelta(days=days))
        return response.Response(FirewallBanSerializer(entry).data, status=201)

    @decorators.action(detail=True, methods=["post"])
    def lift(self, request, pk=None):
        from . import firewall

        self._owner_only(request)
        entry = self.get_object()
        firewall.lift(entry, request.user)
        return response.Response(FirewallBanSerializer(entry).data)
