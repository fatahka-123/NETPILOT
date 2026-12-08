import os

from django.http import HttpResponse, StreamingHttpResponse
from rest_framework.exceptions import ValidationError
from rest_framework import decorators, permissions, response, views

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


# ---- NetPilot Speed Test server side -----------------------------------------------------------------------------
# The browser runs several download and upload streams at once for about 10 seconds each (like Ookla), so it makes many
# requests per test. Instead of counting requests, each person/device gets a data allowance per hour, so nobody can run
# up the hosting bandwidth bill. One test at 50 Mbps uses roughly 150 MB; the default allows about 20 tests an hour.
SPEEDTEST_CHUNK = os.urandom(256 * 1024)  # incompressible, so no proxy can shrink it and inflate the result


def _speedtest_budget_bytes():
    return max(50, to_int(os.environ.get("SPEEDTEST_HOURLY_MB"), 3000)) * 1024 * 1024


def _spend_speedtest_bytes(request, nbytes):
    """Count nbytes against this person/device's hourly allowance. False when it's used up."""
    import time

    from django.core.cache import cache

    who = f"u{request.user.pk}" if getattr(request, "user", None) and request.user.is_authenticated else f"ip{client_ip(request)}"
    key = f"speedtest-bytes:{who}:{int(time.time() // 3600)}"
    cache.add(key, 0, 3700)
    try:
        used = cache.incr(key, nbytes)
    except ValueError:  # expired between add and incr
        cache.set(key, nbytes, 3700)
        used = nbytes
    return used <= _speedtest_budget_bytes()


def _too_much():
    r = response.Response({"detail": "Speed test limit reached for this hour. Please try again later."}, status=429)
    r["Retry-After"] = "600"
    return r


class SpeedTestDownloadView(views.APIView):
    """Streams incompressible bytes for the browser speed test. size in MB (1–100, default 10)."""

    permission_classes = [permissions.AllowAny]
    throttle_classes = []

    def get(self, request):
        size = max(1, min(to_int(request.query_params.get("size"), 10), 100)) * 1024 * 1024
        if not _spend_speedtest_bytes(request, size):
            return _too_much()
        chunk = SPEEDTEST_CHUNK

        async def gen():  # async, so the ASGI server streams it instead of building it in memory first
            sent = 0
            while sent < size:
                n = min(len(chunk), size - sent)
                yield chunk if n == len(chunk) else chunk[:n]
                sent += n
        resp = StreamingHttpResponse(gen(), content_type="application/octet-stream")
        resp["Cache-Control"] = "no-store, no-transform"
        resp["Content-Length"] = str(size)
        resp["Content-Encoding"] = "identity"
        return resp


class SpeedTestUploadView(views.APIView):
    """Receives and discards upload test data (max 100 MB per request)."""

    permission_classes = [permissions.AllowAny]
    throttle_classes = []

    def post(self, request):
        declared = to_int(request.META.get("CONTENT_LENGTH"), 0)
        if not _spend_speedtest_bytes(request, max(0, min(declared, 100 * 1024 * 1024))):
            return _too_much()
        n = 0
        while True:
            chunk = request.read(1024 * 1024)
            if not chunk:
                break
            n += len(chunk)
            if n > 100 * 1024 * 1024:
                break
        r = response.Response({"received_bytes": n})
        r["Cache-Control"] = "no-store"
        return r


class PingView(views.APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = []
    authentication_classes = []

    def get(self, request):
        r = HttpResponse(b"pong", content_type="text/plain")
        r["Cache-Control"] = "no-store"
        return r


def _setting(key, env):
    from apps.core.models import SystemSetting

    s = SystemSetting.objects.filter(key=key).first()
    val = str(s.value).strip() if s and isinstance(s.value, str) else ""
    return val or os.environ.get(env, "").strip()


def speedtest_server():
    """Where the NetPilot Speed Test measures to.

    Default: this NetPilot server. For results like Ookla's, run the small speed test server from
    deploy/speedtest-server close to your customers (e.g. in Nairobi or at the Starlink site) and set its https address
    in Admin → Settings ("speedtest.server_url") or the SPEEDTEST_SERVER_URL environment variable.
    """
    url = _setting("speedtest.server_url", "SPEEDTEST_SERVER_URL")
    if not (url.startswith("https://") and " " not in url and len(url) < 300):
        url = ""
    if url and not url.endswith("/"):
        url += "/"
    name = _setting("speedtest.server_name", "SPEEDTEST_SERVER_NAME")[:60] or ("NetPilot local server" if url else "NetPilot")
    return url, name


def ookla_url():
    """The ISP's own Speedtest by Ookla page (Speedtest Custom), set in Admin → Settings. Only https addresses."""
    # Fallback that survives restarts on hosting without a permanent database: the SPEEDTEST_OOKLA_URL environment variable.
    url = _setting("speedtest.ookla_url", "SPEEDTEST_OOKLA_URL")
    return url if url.startswith("https://") and " " not in url and len(url) < 300 else ""


class SpeedTestConfigView(views.APIView):
    """Public: where the Speedtest by Ookla page is, so every portal (and the Wi-Fi page) can show it."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def get(self, request):
        server_url, server_name = speedtest_server()
        # Where the NetPilot Speed Test measures to: your own speed test server if one is set, otherwise Cloudflare's
        # nearest server (real local speeds, e.g. Nairobi), or this site if "speedtest.provider" is set to "netpilot".
        provider = "server" if server_url else (_setting("speedtest.provider", "SPEEDTEST_PROVIDER").lower() or "cloudflare")
        if provider not in ("server", "cloudflare", "netpilot"):
            provider = "cloudflare"
        return response.Response({"ookla_url": ookla_url(), "fallback_url": "https://www.speedtest.net/", "provider": provider,
                                  "server_url": server_url, "server_name": server_name})
