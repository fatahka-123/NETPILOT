import os

from django.http import HttpResponse, StreamingHttpResponse
from rest_framework.exceptions import ValidationError
from rest_framework import decorators, permissions, response, views, throttling

from apps.core.api import NetPilotViewSet
from apps.core.middleware import client_ip
from apps.core.numbers import to_int
from apps.core.reports import export

from . import services
from .models import DiagnosticReport, SpeedTest, TestServer
from .serializers import (
    DiagnosticReportSerializer,
    SpeedTestSerializer,
    TestServerSerializer,
)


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
    filterset_fields = ["subscription", "connection_type", "source"]

    def get_queryset(self):
        return super().get_queryset().select_related("subscription__customer__user", "user")

    def perform_create(self, serializer):
        user = self.request.user
        customer = getattr(user, "customer", None)
        acct = str(self.request.data.get("account_number") or "").strip()
        if acct and (user.has_code("fieldops.view") or user.has_code("quality.view")):
            # A technician or support agent testing at a customer's home: file it under that customer's plan.
            from apps.customers.models import Customer

            customer = Customer.objects.filter(account_number__iexact=acct).first()
            if customer is None:
                raise ValidationError({"account_number": "No customer with this account number."})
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
    return sub  # None for customers who haven't subscribed yet


class HealthScoreView(views.APIView):
    def get(self, request):
        sub = _my_subscription(request)
        if not sub:
            return response.Response({"score": None, "label": "No internet service yet", "components": {}, "missing": [],
                                      "explanation": "Subscribe to a package to see your connection health here.",
                                      "recommendations": [], "has_subscription": False})
        return response.Response({**services.health_score(sub), "recommendations": services.recommendations(sub), "has_subscription": True})


class PerformanceHistoryView(views.APIView):
    def get(self, request):
        sub = _my_subscription(request)
        if not sub:
            return response.Response({"tests": [], "interruptions": [], "has_subscription": False})
        return response.Response(services.performance_history(sub, to_int(request.query_params.get("days"), 30)))


class SpeedTestThrottle(throttling.SimpleRateThrottle):
    """Each test moves up to 100 MB: cap it per person/device so nobody can run up the hosting bandwidth bill."""

    rate = "40/hour"

    def get_cache_key(self, request, view):
        ident = request.user.pk if request.user and request.user.is_authenticated else self.get_ident(request)
        return f"speedtest:{ident}"


class SpeedTestDownloadView(views.APIView):
    """Streams incompressible bytes for browser speed tests. size in MB (max 100)."""

    permission_classes = [permissions.AllowAny]
    throttle_classes = [SpeedTestThrottle]

    def get(self, request):
        size = max(1, min(to_int(request.query_params.get("size"), 10), 100)) * 1024 * 1024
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
    throttle_classes = [SpeedTestThrottle]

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


def ookla_url():
    """The ISP's own Speedtest by Ookla page (Speedtest Custom), set in Admin → Settings. Only https addresses."""
    from apps.core.models import SystemSetting

    import os

    s = SystemSetting.objects.filter(key="speedtest.ookla_url").first()
    url = str(s.value).strip() if s and isinstance(s.value, str) else ""
    # Fallback that survives restarts on hosting without a permanent database: the SPEEDTEST_OOKLA_URL environment variable.
    url = url or os.environ.get("SPEEDTEST_OOKLA_URL", "").strip()
    return url if url.startswith("https://") and " " not in url and len(url) < 300 else ""


class SpeedTestConfigView(views.APIView):
    """Public: where the Speedtest by Ookla page is, so every portal (and the Wi-Fi page) can show it."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def get(self, request):
        return response.Response({"ookla_url": ookla_url(), "fallback_url": "https://www.speedtest.net/"})
