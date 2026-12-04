import hashlib
import secrets
from datetime import timedelta

from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import decorators, permissions, response, views
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.api import NetPilotViewSet
from apps.core.audit import audit
from apps.core.numbers import to_int
from apps.core.reports import export

from . import changes, mikrotik, monitoring
from .models import (
    VLAN,
    AccessPoint,
    AgentToken,
    AlertRule,
    ConfigChange,
    ConnectionEvent,
    DistributionNode,
    MetricSample,
    NetworkAlert,
    NetworkIncident,
    NetworkInterface,
    PPPoEAccount,
    ProvisioningJob,
    RadiusAccount,
    Router,
    StarlinkTerminal,
    Subnet,
    UsageRecord,
)
from .serializers import (
    AccessPointSerializer,
    AgentTokenSerializer,
    AlertRuleSerializer,
    ConfigChangeSerializer,
    ConnectionEventSerializer,
    DistributionNodeSerializer,
    IncidentUpdateSerializer,
    NetworkAlertSerializer,
    NetworkIncidentSerializer,
    NetworkInterfaceSerializer,
    PPPoEAccountSerializer,
    ProvisioningJobSerializer,
    PublicIncidentSerializer,
    RadiusAccountSerializer,
    RouterSerializer,
    StarlinkTerminalSerializer,
    SubnetSerializer,
    UsageRecordSerializer,
    VLANSerializer,
)
from .services import topology


class NetworkViewSet(NetPilotViewSet):
    module = "network"
    audit_category = "network"


class DistributionNodeViewSet(NetworkViewSet):
    queryset = DistributionNode.objects.select_related("parent", "coverage_zone")
    serializer_class = DistributionNodeSerializer
    filterset_fields = ["node_type", "status", "coverage_zone", "parent"]
    search_fields = ["name", "code"]


class StarlinkTerminalViewSet(NetworkViewSet):
    queryset = StarlinkTerminal.objects.select_related("node")
    serializer_class = StarlinkTerminalSerializer

    @decorators.action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        t = self.get_object()
        hours = to_int(request.query_params.get("hours"), 24)
        qs = MetricSample.objects.filter(source_type="starlink", source_id=t.pk,
                                         recorded_at__gte=timezone.now() - timedelta(hours=hours)).order_by("recorded_at")
        series = {}
        for s in qs:
            series.setdefault(s.metric, []).append({"t": s.recorded_at, "v": s.value, "simulated": s.is_simulated})
        interruptions = NetworkAlert.objects.filter(terminal=t, kind="upstream",
                                                    created_at__gte=timezone.now() - timedelta(hours=hours)).count()
        return response.Response({"series": series, "interruptions": interruptions,
                                  "unavailable_metrics": t.unavailable_metrics})


class RouterViewSet(NetworkViewSet):
    queryset = Router.objects.select_related("node", "parent")
    serializer_class = RouterSerializer
    filterset_fields = ["role", "status", "node", "is_managed"]
    search_fields = ["name", "host", "serial_number", "identity"]

    @decorators.action(detail=True, methods=["post"])
    def poll(self, request, pk=None):
        return response.Response(monitoring.poll_router(self.get_object()))

    @decorators.action(detail=True, methods=["post"])
    def test_connection(self, request, pk=None):
        router = self.get_object()
        try:
            ident = mikrotik.call(router, "identity")
            router.identity = str(ident)[:100]
            router.save(update_fields=["identity"])
            return response.Response({"ok": True, "identity": ident, "simulated": mikrotik.client_for(router).simulated})
        except Exception as exc:  # noqa: BLE001
            return response.Response({"ok": False, "error": str(exc)})

    @decorators.action(detail=True, methods=["get"])
    def sessions(self, request, pk=None):
        router = self.get_object()
        return response.Response({"pppoe": mikrotik.call(router, "active_ppp"),
                                  "hotspot": mikrotik.call(router, "active_hotspot")})

    @decorators.action(detail=True, methods=["get"])
    def metrics(self, request, pk=None):
        router = self.get_object()
        hours = to_int(request.query_params.get("hours"), 24)
        qs = MetricSample.objects.filter(source_type="router", source_id=router.pk,
                                         recorded_at__gte=timezone.now() - timedelta(hours=hours)).order_by("recorded_at")
        series = {}
        for s in qs:
            series.setdefault(s.metric, []).append({"t": s.recorded_at, "v": s.value, "simulated": s.is_simulated})
        return response.Response({"series": series, "availability_30d": monitoring.availability("router", router.pk)})

    @decorators.action(detail=True, methods=["post"])
    def ping(self, request, pk=None):
        address = request.data.get("address", "")
        import ipaddress

        try:
            ipaddress.ip_address(address)
        except ValueError:
            raise ValidationError({"address": "Enter a valid IP address."})
        return response.Response(mikrotik.call(self.get_object(), "ping", address, 4))


class AccessPointViewSet(NetworkViewSet):
    queryset = AccessPoint.objects.select_related("router", "node")
    serializer_class = AccessPointSerializer
    filterset_fields = ["status", "router", "node"]
    search_fields = ["name", "ssid", "mac_address"]


class NetworkInterfaceViewSet(NetworkViewSet):
    queryset = NetworkInterface.objects.select_related("router")
    serializer_class = NetworkInterfaceSerializer
    http_method_names = ["get"]
    filterset_fields = ["router", "is_running"]


class VLANViewSet(NetworkViewSet):
    queryset = VLAN.objects.select_related("router")
    serializer_class = VLANSerializer
    filterset_fields = ["router", "purpose"]


class SubnetViewSet(NetworkViewSet):
    queryset = Subnet.objects.all()
    serializer_class = SubnetSerializer
    filterset_fields = ["router", "purpose"]


class PPPoEAccountViewSet(NetworkViewSet):
    queryset = PPPoEAccount.objects.select_related("subscription__customer", "router")
    serializer_class = PPPoEAccountSerializer
    http_method_names = ["get", "head", "options"]
    filterset_fields = ["router", "sync_status", "is_enabled"]
    search_fields = ["username", "subscription__customer__account_number"]
    owner_field = "subscription__customer__user"
    owner_actions = {"list", "retrieve", "credentials"}

    @decorators.action(detail=True, methods=["get"])
    def credentials(self, request, pk=None):
        """Reveal PPPoE password to the owner or to staff with network.provision (audited)."""
        acct = self.get_object()
        if not (request.user.has_code("network.provision") or self.is_owner(request.user, acct)):
            raise PermissionDenied()
        audit("network.credentials_viewed", category="data_access", target=acct)
        return response.Response({"username": acct.username, "password": acct.password})


class RadiusAccountViewSet(NetworkViewSet):
    queryset = RadiusAccount.objects.all()
    serializer_class = RadiusAccountSerializer
    http_method_names = ["get"]
    search_fields = ["username"]


class UsageRecordViewSet(NetworkViewSet):
    queryset = UsageRecord.objects.select_related("subscription")
    serializer_class = UsageRecordSerializer
    http_method_names = ["get"]
    owner_field = "subscription__customer__user"
    filterset_fields = ["subscription"]


class ConnectionEventViewSet(NetworkViewSet):
    queryset = ConnectionEvent.objects.select_related("subscription")
    serializer_class = ConnectionEventSerializer
    http_method_names = ["get"]
    owner_field = "subscription__customer__user"
    filterset_fields = ["subscription", "event"]


class AlertRuleViewSet(NetworkViewSet):
    queryset = AlertRule.objects.all()
    serializer_class = AlertRuleSerializer


class NetworkAlertViewSet(NetworkViewSet):
    queryset = NetworkAlert.objects.select_related("router", "terminal", "access_point")
    serializer_class = NetworkAlertSerializer
    filterset_fields = ["kind", "severity", "router", "is_acknowledged"]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request.query_params.get("open") == "true":
            qs = qs.filter(resolved_at__isnull=True)
        return qs

    @decorators.action(detail=True, methods=["post"])
    def acknowledge(self, request, pk=None):
        a = self.get_object()
        a.is_acknowledged, a.acknowledged_by = True, request.user
        a.save()
        return response.Response(NetworkAlertSerializer(a).data)

    @decorators.action(detail=True, methods=["post"])
    def resolve(self, request, pk=None):
        a = self.get_object()
        a.resolved_at = timezone.now()
        a.save()
        return response.Response(NetworkAlertSerializer(a).data)


class NetworkIncidentViewSet(NetworkViewSet):
    queryset = NetworkIncident.objects.prefetch_related("affected_zones", "updates")
    serializer_class = NetworkIncidentSerializer
    filterset_fields = ["status", "severity", "is_planned"]
    search_fields = ["reference", "title"]
    public_actions = {"status_page"}

    def perform_create(self, serializer):
        inc = serializer.save(reference=monitoring.next_incident_reference())
        audit("network.incident_open", category="network", target=inc)

    @decorators.action(detail=True, methods=["post"])
    def add_update(self, request, pk=None):
        inc = self.get_object()
        s = IncidentUpdateSerializer(data={**request.data, "incident": inc.pk})
        s.is_valid(raise_exception=True)
        upd = s.save(author=request.user)
        inc.status = upd.status
        if upd.status == "resolved":
            inc.resolved_at = timezone.now()
        inc.save()
        if upd.notify_customers:
            template = "network_restored" if upd.status == "resolved" else "incident_update"
            monitoring.notify_incident(inc, template)
        if upd.status == "resolved":
            from apps.subscriptions.services import apply_outage_credits

            apply_outage_credits(inc)
        return response.Response(NetworkIncidentSerializer(inc).data)

    @decorators.action(detail=True, methods=["post"])
    def notify(self, request, pk=None):
        inc = self.get_object()
        count = monitoring.notify_incident(inc, "service_interruption" if inc.status != "resolved" else "network_restored")
        return response.Response({"notified_customers": count})

    @decorators.action(detail=False, methods=["get"], permission_classes=[permissions.AllowAny])
    def status_page(self, request):
        """Public network status: ongoing incidents, planned maintenance, recent restorations."""
        week = timezone.now() - timedelta(days=7)
        qs = NetworkIncident.objects.filter(is_public=True).prefetch_related("affected_zones", "updates")
        active = qs.exclude(status="resolved")
        return response.Response({
            "overall": "major_outage" if active.filter(severity="critical", is_planned=False).exists()
            else ("partial_outage" if active.filter(is_planned=False).exists() else "operational"),
            "active": PublicIncidentSerializer(active.filter(is_planned=False), many=True).data,
            "planned": PublicIncidentSerializer(active.filter(is_planned=True), many=True).data,
            "recently_resolved": PublicIncidentSerializer(qs.filter(status="resolved", resolved_at__gte=week)[:10], many=True).data,
        })

    @decorators.action(detail=False, methods=["get"])
    def report(self, request):
        qs = self.filter_queryset(self.get_queryset())[:2000]
        return export(request, "incidents", "Network incident history",
                      ["Ref", "Title", "Severity", "Status", "Started", "Resolved", "Customers"],
                      ((i.reference, i.title, i.severity, i.status, i.started_at, i.resolved_at, i.affected_customer_count) for i in qs))


class ConfigChangeViewSet(NetworkViewSet):
    queryset = ConfigChange.objects.select_related("router", "requested_by", "approved_by")
    serializer_class = ConfigChangeSerializer
    filterset_fields = ["status", "router", "is_disruptive"]
    manage_code = "network.change"

    def perform_create(self, serializer):
        changes.validate_change(serializer.validated_data["change_type"], serializer.validated_data["payload"])
        c = serializer.save(requested_by=self.request.user)
        audit("network.change_requested", category="network", target=c)

    @decorators.action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        self.require("network.change")
        changes.approve(self.get_object(), request.user)
        return response.Response(ConfigChangeSerializer(self.get_object()).data)

    @decorators.action(detail=True, methods=["post"])
    def apply(self, request, pk=None):
        self.require("network.change")
        return response.Response(ConfigChangeSerializer(changes.apply(self.get_object(), request.user)).data)

    @decorators.action(detail=True, methods=["post"])
    def rollback(self, request, pk=None):
        self.require("network.change")
        c = self.get_object()
        changes.rollback(c, request.user)
        return response.Response(ConfigChangeSerializer(c).data)


class ProvisioningJobViewSet(NetworkViewSet):
    queryset = ProvisioningJob.objects.select_related("subscription")
    serializer_class = ProvisioningJobSerializer
    http_method_names = ["get", "post"]
    filterset_fields = ["status", "action", "subscription"]

    def create(self, request, *args, **kwargs):
        raise ValidationError("Provisioning jobs are created by subscription actions.")

    @decorators.action(detail=True, methods=["post"])
    def retry(self, request, pk=None):
        self.require("network.provision")
        job = self.get_object()
        from . import provisioning

        new = getattr(provisioning, job.action if job.action != "fup" else "change_profile")(job.subscription)
        return response.Response(ProvisioningJobSerializer(new).data)


class AgentTokenViewSet(NetworkViewSet):
    queryset = AgentToken.objects.all()
    serializer_class = AgentTokenSerializer
    manage_code = "network.change"

    def create(self, request, *args, **kwargs):
        self.require("network.change")
        raw = "npa_" + secrets.token_urlsafe(32)
        tok = AgentToken.objects.create(name=request.data.get("name", "edge agent")[:100],
                                        node_id=request.data.get("node") or None,
                                        token_hash=hashlib.sha256(raw.encode()).hexdigest())
        audit("network.agent_token_created", category="network", target=tok)
        return response.Response({**AgentTokenSerializer(tok).data, "token": raw,
                                  "note": "Copy this token now — it will not be shown again."}, status=201)


class OverviewView(views.APIView):
    def get(self, request):
        if not request.user.has_code("network.view"):
            raise PermissionDenied()
        return response.Response(monitoring.network_overview())


class TopologyView(views.APIView):
    def get(self, request):
        if not request.user.has_code("network.view"):
            raise PermissionDenied()
        return response.Response(topology())


class NetworkReportView(views.APIView):
    def get(self, request):
        if not request.user.has_code("network.view"):
            raise PermissionDenied()
        period = request.query_params.get("period", "daily")
        days = {"daily": 1, "weekly": 7, "monthly": 30}.get(period, 1)
        since = timezone.now() - timedelta(days=days)
        rows = []
        for r in Router.objects.all():
            samples = MetricSample.objects.filter(source_type="router", source_id=r.pk, recorded_at__gte=since)
            cpu = [s.value for s in samples if s.metric == "cpu"]
            rx = [s.value for s in samples if s.metric == "rx_bps"]
            rows.append((r.name, r.status, round(sum(cpu) / len(cpu), 1) if cpu else "", round(max(rx) / 1e6, 1) if rx else "",
                         monitoring.availability("router", r.pk, days),
                         NetworkAlert.objects.filter(router=r, created_at__gte=since).count()))
        return export(request, f"network-{period}", f"Network performance — {period}",
                      ["Router", "Status", "Avg CPU %", "Peak Mbps", "Availability %", "Alerts"], rows)


class AgentIngestView(views.APIView):
    """Edge agents push Starlink/router metrics: Authorization: Agent <token>."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def post(self, request):
        header = request.META.get("HTTP_AUTHORIZATION", "")
        if not header.startswith("Agent "):
            return response.Response({"detail": "Missing agent token"}, status=401)
        tok = AgentToken.objects.filter(token_hash=hashlib.sha256(header[6:].strip().encode()).hexdigest(), is_active=True).first()
        if not tok:
            return response.Response({"detail": "Invalid agent token"}, status=401)
        tok.last_used_at = timezone.now()
        tok.save(update_fields=["last_used_at"])
        accepted = 0
        for item in request.data.get("starlink", []):
            t = StarlinkTerminal.objects.filter(pk=item.get("terminal_id")).first()
            if t and (tok.node_id is None or t.node_id == tok.node_id):
                monitoring.ingest_starlink(t, item.get("metrics", {}), simulated=False)
                accepted += 1
        touched = set()
        for item in request.data.get("usage", []):
            from apps.subscriptions.models import Subscription

            subs = Subscription.objects.filter(pppoe__username=str(item.get("username") or ""))
            if tok.node_id:  # a site's agent may only report usage for customers on that site's routers
                subs = subs.filter(pppoe__router__node_id=tok.node_id)
            sub = subs.first()
            try:
                bytes_in, bytes_out = max(0, int(item.get("bytes_in", 0))), max(0, int(item.get("bytes_out", 0)))
                start, end = parse_datetime(str(item.get("period_start", ""))), parse_datetime(str(item.get("period_end", "")))
            except (TypeError, ValueError):
                continue
            if sub and start and end:
                UsageRecord.objects.create(subscription=sub, period_start=start, period_end=end, bytes_in=bytes_in,
                                           bytes_out=bytes_out, source="agent")
                touched.add(sub.pk)
                accepted += 1
        if touched:  # fair usage is checked as soon as fresh usage arrives, not only on the 15-minute run
            from apps.subscriptions.models import Subscription
            from apps.subscriptions.services import check_fair_usage

            for sub in Subscription.objects.filter(pk__in=touched, status="active", fup_applied=False).select_related("package__internet"):
                try:
                    check_fair_usage(sub)
                except Exception:  # noqa: BLE001 — retried by the scheduled check
                    pass
        return response.Response({"accepted": accepted})
