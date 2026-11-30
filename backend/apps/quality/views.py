import os

from django.http import HttpResponse, StreamingHttpResponse
from rest_framework import decorators, permissions, response, views
from rest_framework.exceptions import ValidationError

from apps.core.api import NetPilotViewSet
from apps.core.middleware import client_ip
from apps.core.reports import export

from . import services
from .models import DiagnosticReport, SpeedTest, TestServer
from .serializers import DiagnosticReportSerializer, SpeedTestSerializer, TestServerSerializer


class TestServerViewSet(NetPilotViewSet):
    queryset = TestServer.objects.all()
    serializer_class = TestServerSerializer
    module = "network"
    public_actions = {"list"}

    def public_queryset(self, qs):
        return qs.filter(is_active=True)

    def get_queryset(self):
        if self.request.user.is_authenticated and not self.request.user.has_code("network.view"):
            return self.public_queryset(TestServer.objects.all())
        return super().get_queryset()


class SpeedTestViewSet(NetPilotViewSet):
    queryset = SpeedTest.objects.select_related("subscription", "server")
    serializer_class = SpeedTestSerializer
    module = "quality"
    owner_field = "user"
    owner_create = True
    owner_actions = {"list", "retrieve", "create", "report"}
    http_method_names = ["get", "post"]
    filterset_fields = ["subscription", "connection_type"]

    def perform_create(self, serializer):
        user = self.request.user
        customer = getattr(user, "customer", None)
        sub = customer.subscriptions.filter(status__in=["active", "grace"]).select_related("package__internet").first() if customer else None
        pkg = getattr(sub.package, "internet", None) if sub else None
        t = serializer.save(user=user, subscription=sub, client_ip=client_ip(self.request),
                            user_agent=self.request.META.get("HTTP_USER_AGENT", "")[:255],
                            package_download_mbps=float(pkg.download_mbps) if pkg else None)
        t.result_interpretation = services.interpret_speed_test(t, pkg)
        t.save(update_fields=["result_interpretation"])

    @decorators.action(detail=False, methods=["get"])
    def report(self, request):
        qs = self.filter_queryset(self.get_queryset())[:1000]
        return export(request, "speed-tests", "Speed test history",
                      ["Date", "Download Mbps", "Upload Mbps", "Latency ms", "Jitter ms", "Loss %", "Connection"],
                      ((t.created_at, t.download_mbps, t.upload_mbps, t.latency_ms, t.jitter_ms, t.packet_loss_percent,
                        t.connection_type) for t in qs))


class DiagnosticReportViewSet(NetPilotViewSet):
    queryset = DiagnosticReport.objects.select_related("subscription")
    serializer_class = DiagnosticReportSerializer
    module = "quality"
    owner_field = "subscription__customer__user"
    http_method_names = ["get"]
    filterset_fields = ["subscription", "overall"]


def _my_subscription(request):
    sid = request.query_params.get("subscription")
    from apps.subscriptions.models import Subscription

    if sid and request.user.has_code("quality.view"):
        return Subscription.objects.get(pk=sid)
    customer = getattr(request.user, "customer", None)
    sub = customer.subscriptions.filter(status__in=["active", "grace", "suspended", "expired"]).first() if customer else None
    if not sub:
        raise ValidationError("No subscription found.")
    return sub


class HealthScoreView(views.APIView):
    def get(self, request):
        sub = _my_subscription(request)
        return response.Response({**services.health_score(sub), "recommendations": services.recommendations(sub)})


class PerformanceHistoryView(views.APIView):
    def get(self, request):
        return response.Response(services.performance_history(_my_subscription(request), int(request.query_params.get("days", 30))))


class SpeedTestDownloadView(views.APIView):
    """Streams incompressible bytes for browser speed tests. size in MB (max 100)."""

    permission_classes = [permissions.AllowAny]
    throttle_classes = []

    def get(self, request):
        size = min(int(request.query_params.get("size", 10)), 100) * 1024 * 1024
        chunk = os.urandom(256 * 1024)

        def gen():
            sent = 0
            while sent < size:
                n = min(len(chunk), size - sent)
                yield chunk[:n]
                sent += n
        resp = StreamingHttpResponse(gen(), content_type="application/octet-stream")
        resp["Cache-Control"] = "no-store"
        resp["Content-Length"] = str(size)
        return resp


class SpeedTestUploadView(views.APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = []

    def post(self, request):
        n = 0
        while True:
            chunk = request.read(1024 * 1024)
            if not chunk:
                break
            n += len(chunk)
            if n > 100 * 1024 * 1024:
                break
        return response.Response({"received_bytes": n})


class PingView(views.APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = []
    authentication_classes = []

    def get(self, request):
        r = HttpResponse(b"pong", content_type="text/plain")
        r["Cache-Control"] = "no-store"
        return r
