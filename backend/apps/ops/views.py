from datetime import datetime, timedelta

from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import decorators, permissions, response, serializers, views
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.api import NetPilotViewSet, model_serializer
from apps.core.audit import audit
from apps.core.numbers import to_int

from . import reports, services
from .models import (OLT, Asset, BlockedBuyer, Budget, CashDrawerDay, CompensationRun, DeletedRecord, DeviceBinding, FiberNode,
                     FiberRoute, ForwardedPayment, LoyaltyAccount, ManagedDevice, MessageJob, OpticalUnit, PurchaseOrder,
                     Quote, RecurringExpense, RouterConfigBackup, SalaryPayment, ShopSale, SitePage, SmsForwarder, SmsGroup,
                     SparePlan, StaffNote, StaffPayProfile, StockMovement, TechnicianLocation, VoucherAgent)


def S(model, read_only=(), **extra):
    return model_serializer(model, read_only=read_only, extra=extra)


def _quiet(kind, last_seen):
    from apps.network.freshness import quiet_for

    return quiet_for(kind, last_seen) is not None


def need(user, *codes):
    if not any(user.has_code(c) for c in codes) and not services.is_owner(user):
        raise PermissionDenied("This isn't part of your role.")


def _router(pk):
    from apps.network.models import Router

    return get_object_or_404(Router, pk=pk)


def _dt(v, field):
    try:
        d = datetime.fromisoformat(str(v))
        return timezone.make_aware(d) if timezone.is_naive(d) else d
    except (TypeError, ValueError):
        raise ValidationError({field: "Enter a date and time."})


# ------------------------------------------------------------------------------------------------ selling
class BlockedBuyerViewSet(NetPilotViewSet):
    queryset = BlockedBuyer.objects.select_related("blocked_by")
    serializer_class = S(BlockedBuyer, ("blocked_by",), blocked_by_name=serializers.CharField(source="blocked_by.get_full_name", default="", read_only=True))
    module = "hotspot"
    filterset_fields = ["kind"]
    search_fields = ["value", "name", "reason"]

    def perform_create(self, serializer):
        kind = serializer.validated_data.get("kind")
        value = services.clean_block(kind, serializer.validated_data.get("value"))
        if not value:
            raise ValidationError({"value": "Enter a valid phone number or MAC address (e.g. AA:BB:CC:11:22:33)."})
        if BlockedBuyer.objects.filter(kind=kind, value=value).exists():
            raise ValidationError({"value": f"{value} is already on the block list."})
        obj = self._save_safely(serializer, value=value, blocked_by=self.request.user)
        audit("ops.blocked", category="security", target=obj, metadata={"reason": obj.reason})


class VoucherAgentViewSet(NetPilotViewSet):
    queryset = VoucherAgent.objects.select_related("location", "user")
    serializer_class = S(VoucherAgent, ("float_balance", "created_by"),
                         location_name=serializers.CharField(source="location.name", default="", read_only=True))
    module = "hotspot"
    search_fields = ["name", "phone"]

    def is_staff_reader(self, user):
        return super().is_staff_reader(user) or (user.is_authenticated and user.has_code("finance.vouchers"))

    def is_allowed(self, action, user):
        if action == "topup":
            return user.has_code("finance.vouchers")
        if action in ("generate", "mine"):
            return True
        return super().is_allowed(action, user)

    def is_allowed_object(self, action, user, obj):
        if action == "topup":
            return user.has_code("finance.vouchers")
        if action == "generate":
            return user.has_code("hotspot.manage") or obj.user_id == user.pk
        return super().is_allowed_object(action, user, obj)

    def get_queryset(self):
        if self.action == "generate" and not self.request.user.has_code("hotspot.view"):
            return VoucherAgent.objects.filter(user=self.request.user)
        return super().get_queryset()

    @staticmethod
    def _clean(serializer):
        """A real phone (codes and float receipts go to it by SMS) and a sensible commission."""
        from apps.accounts.validators import KE_PHONE_RE, normalize_ke_phone

        d, extra = serializer.validated_data, {}
        if "phone" in d:
            phone = normalize_ke_phone(d.get("phone") or "")
            if not KE_PHONE_RE.match(phone or ""):
                raise ValidationError({"phone": "Enter the agent's phone number, e.g. 0712345678."})
            extra["phone"] = phone
        pct = d.get("commission_percent")
        if pct is not None and not (0 <= pct <= 50):
            raise ValidationError({"commission_percent": "Commission must be between 0% and 50%."})
        return extra

    def perform_create(self, serializer):
        obj = self._save_safely(serializer, created_by=self.request.user, **self._clean(serializer))
        audit("ops.agent_created", category="payment", target=obj)

    def perform_update(self, serializer):
        serializer.validated_data.update(self._clean(serializer))
        super().perform_update(serializer)

    @decorators.action(detail=True, methods=["post"])
    def topup(self, request, pk=None):
        e = services.topup_agent(self.get_object(), request.data.get("amount"), request.data.get("reference", ""), request.user)
        return response.Response({"balance": e.balance_after})

    @decorators.action(detail=True, methods=["post"])
    def generate(self, request, pk=None):
        from apps.catalog.models import Product
        from apps.hotspot.serializers import VoucherBatchSerializer

        agent = self.get_object()
        product = get_object_or_404(Product, pk=request.data.get("product"), category="hotspot")
        batch = services.agent_generate(agent, product, request.data.get("quantity"), request.user)
        return response.Response(VoucherBatchSerializer(batch).data, status=201)

    @decorators.action(detail=True, methods=["get"])
    def entries(self, request, pk=None):
        a = self.get_object()
        return response.Response([{"date": e.created_at, "kind": e.get_kind_display(), "amount": e.amount, "balance": e.balance_after,
                                   "reference": e.reference, "note": e.note, "by": str(e.by or "")} for e in a.entries.all()[:200]])

    @decorators.action(detail=False, methods=["get"])
    def report(self, request):
        days = to_int(request.query_params.get("days"), 30)
        return response.Response(services.agent_report(since=timezone.now() - timedelta(days=days)))

    @decorators.action(detail=False, methods=["get"])
    def mine(self, request):
        a = VoucherAgent.objects.filter(user=request.user).first()
        if not a:
            return response.Response({"agent": None})
        return response.Response({"agent": {"id": a.id, "name": a.name, "float_balance": a.float_balance,
                                            "commission_percent": a.commission_percent}, "report": services.agent_report(a)})


class DeviceBindingViewSet(NetPilotViewSet):
    queryset = DeviceBinding.objects.select_related("location", "product")
    serializer_class = S(DeviceBinding, ("status", "starts_at", "expires_at", "payment", "on_router", "created_by", "access_token"),
                         location_name=serializers.CharField(source="location.name", read_only=True),
                         product_name=serializers.CharField(source="product.name", read_only=True))
    module = "hotspot"
    filterset_fields = ["status", "location"]
    search_fields = ["mac_address", "name", "phone"]
    http_method_names = ["get", "post"]

    def perform_create(self, serializer):
        # A pass made by staff is free internet: owner only. Everyone else sells it through the sign-in page (M-Pesa).
        if not services.is_owner(self.request.user):
            raise PermissionDenied("Device passes are sold through the Wi-Fi sign-in page (paid by M-Pesa). Only the owner can "
                                   "give one without payment.")
        mac = services._norm_mac(serializer.validated_data.get("mac_address"))
        if not mac:
            raise ValidationError({"mac_address": "Enter a valid MAC address."})
        obj = self._save_safely(serializer, mac_address=mac, created_by=self.request.user)
        services.start_binding(obj, by=self.request.user)

    @decorators.action(detail=True, methods=["post"])
    def remove(self, request, pk=None):
        return response.Response(self.get_serializer(services.remove_binding(self.get_object(), request.user)).data)


class LoyaltyView(views.APIView):
    def get(self, request):
        need(request.user, "hotspot.view", "rewards.view")
        accts = LoyaltyAccount.objects.order_by("-lifetime_points")[:200]
        return response.Response({"settings": services.loyalty_settings(), "accounts": [
            {"phone": a.phone, "points": a.points, "lifetime_points": a.lifetime_points, "rewards_issued": a.rewards_issued,
             "last_reward_at": a.last_reward_at} for a in accts]})

    def post(self, request):
        if not services.is_owner(request.user):
            raise PermissionDenied("Only the owner can set up loyalty rewards (they give free Wi-Fi).")
        from apps.core.models import SystemSetting

        d = request.data
        val = {"enabled": d.get("enabled") in (True, "true", 1, "1"), "points_per_100": max(1, to_int(d.get("points_per_100"), 10)),
               "threshold": max(50, to_int(d.get("threshold"), 500)), "reward_product": to_int(d.get("reward_product"), 0) or None}
        SystemSetting.objects.update_or_create(key="ops.loyalty", defaults={"value": val, "category": "general"})
        audit("ops.loyalty_settings", category="general", metadata=val)
        return self.get(request)


# ------------------------------------------------------------------------------------------------ compensation & bulk
class CompensationRunViewSet(NetPilotViewSet):
    queryset = CompensationRun.objects.select_related("router", "product", "applied_by")
    serializer_class = S(CompensationRun, ("affected", "status", "applied_by", "applied_at", "skipped"),
                         affected_count=serializers.SerializerMethodField())
    module = "subscriptions"
    http_method_names = ["get", "post"]
    filterset_fields = ["status", "drafted_automatically"]

    def get_serializer_class(self):
        cls = super().get_serializer_class()
        cls.get_affected_count = lambda self_, o: len(o.affected or [])
        return cls

    def perform_create(self, serializer):
        obj = self._save_safely(serializer)
        services.preview_compensation(obj)

    @decorators.action(detail=True, methods=["post"])
    def apply(self, request, pk=None):
        return response.Response(self.get_serializer(services.apply_compensation(self.get_object(), request.user)).data)

    @decorators.action(detail=True, methods=["post"])
    def dismiss(self, request, pk=None):
        """Turn down a compensation NetPilot drafted (nothing was added). Recorded."""
        run = self.get_object()
        if not (request.user.has_code("subscriptions.manage") or services.is_owner(request.user)):
            raise PermissionDenied("You can't decide on compensation.")
        if run.status != "preview":
            raise ValidationError("Only a compensation that hasn't been applied can be dismissed.")
        run.status = "dismissed"
        run.save(update_fields=["status", "updated_at"])
        audit("ops.compensation_dismissed", category="customer", target=run, actor=request.user, metadata={"reason": run.reason})
        return response.Response(self.get_serializer(run).data)


class BulkView(views.APIView):
    def post(self, request, kind):
        need(request.user, "subscriptions.manage", "network.manage")
        d = request.data
        filters = {k: d.get(k) for k in ("service_type", "router", "plan", "status", "area", "accounts") if d.get(k)}
        if d.get("preview"):
            rows = services.bulk_preview(kind, filters, d.get("params") or {})
            missing = services.accounts_lookup(filters["accounts"])[1] if filters.get("accounts") else []
            return response.Response({"results": rows, "change": sum(1 for r in rows if not r["skip"]),
                                      "skipped": sum(1 for r in rows if r["skip"]), "capped": len(rows) >= 2000, "missing": missing})
        if d.get("run_at"):
            from . import bulk_more

            sc = bulk_more.schedule(kind, filters, d.get("params") or {}, d.get("reason", ""), d.get("run_at"), request.user)
            return response.Response({"scheduled": sc.pk, "run_at": sc.run_at})
        bc = services.bulk_apply(kind, filters, d.get("params") or {}, d.get("reason", ""), request.user)
        return response.Response({"affected": bc.affected, "skipped": getattr(bc, "skipped", 0), "id": bc.id, "notified": bc.notified})


class BulkChangeSerializer(S(__import__("apps.ops.models", fromlist=["BulkChange"]).BulkChange)):
    by_name = serializers.CharField(source="by", default="", read_only=True)
    kind_label = serializers.CharField(source="get_kind_display", read_only=True)
    undo_ok = serializers.SerializerMethodField()
    undo_why = serializers.SerializerMethodField()

    def get_undo_ok(self, o) -> bool:
        from .bulk_more import can_undo

        return can_undo(o)[0]

    def get_undo_why(self, o) -> str:
        from .bulk_more import can_undo

        return can_undo(o)[1]


class BulkChangeViewSet(NetPilotViewSet):
    """History of bulk actions (read-only): who changed what, when and why."""

    from .models import BulkChange as _BC

    queryset = _BC.objects.select_related("by")
    serializer_class = BulkChangeSerializer
    module = "subscriptions"
    filterset_fields = ["kind"]

    @decorators.action(detail=True, methods=["post"])
    def undo(self, request, pk=None):
        from . import bulk_more

        return response.Response(bulk_more.undo(self.get_object(), request.user, request.data.get("reason", "")))

    http_method_names = ["get", "post", "head", "options"]  # POST only for Undo — history itself can't be written

    def create(self, request, *args, **kwargs):
        raise ValidationError("History is written by the bulk actions themselves.")


class TransferRouterView(views.APIView):
    """Transfer Router: step 1 + 2 (``preview``: counts and plan mapping), step 3 (execute)."""

    def post(self, request, step):
        need(request.user, "network.manage")
        from . import bulk_tools

        d = request.data
        if step == "map":
            return response.Response(bulk_tools.transfer_preview(d.get("source_router_id"), d.get("dest_router_id"), d.get("service_type", "")))
        if step == "execute":
            return response.Response(bulk_tools.transfer_execute(
                d.get("source_router_id"), d.get("dest_router_id"), d.get("service_type", ""), d.get("mapping") or {},
                d.get("transfer_no_plan") in (True, "true", 1, "1", "on"), d.get("reason", ""), request.user,
                force=d.get("force") in (True, "true", 1, "1", "on"), notify=d.get("notify") in (True, "true", 1, "1", "on")))
        raise ValidationError("Unknown step.")


class DeleteAllUsersView(views.APIView):
    def get(self, request):
        need(request.user, "customers.manage")
        from . import bulk_tools

        return response.Response(bulk_tools.delete_all_counts())

    def post(self, request):
        from . import bulk_tools

        return response.Response(bulk_tools.delete_all(request.data.get("confirm_phrase"), request.data.get("reason", ""), request.user))


# ------------------------------------------------------------------------------------------------ messaging
class SmsGroupViewSet(NetPilotViewSet):
    queryset = SmsGroup.objects.all()
    serializer_class = S(SmsGroup, size=serializers.SerializerMethodField())
    module = "notifications"

    def get_serializer_class(self):
        cls = super().get_serializer_class()
        cls.get_size = lambda self_, o: len(o.phone_list())
        return cls


class MessageJobViewSet(NetPilotViewSet):
    queryset = MessageJob.objects.select_related("group", "product", "router")
    serializer_class = S(MessageJob, ("status", "recipients", "sent_count", "failed_count", "created_by"))
    module = "notifications"
    filterset_fields = ["status", "target"]
    http_method_names = ["get", "post"]

    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data={**request.data, "send_at": request.data.get("send_at") or timezone.now().isoformat()})
        ser.is_valid(raise_exception=True)
        obj = self._save_safely(ser, created_by=request.user)
        if obj.send_at <= timezone.now() + timedelta(seconds=30):
            services.send_job(obj)
        obj.refresh_from_db()
        return response.Response(self.get_serializer(obj).data, status=201)

    @decorators.action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        j = self.get_object()
        if j.status != "scheduled":
            raise ValidationError("Only scheduled messages can be cancelled.")
        j.status = "cancelled"
        j.save(update_fields=["status", "updated_at"])
        return response.Response(self.get_serializer(j).data)

    @decorators.action(detail=False, methods=["post"])
    def preview(self, request):
        j = MessageJob(target=request.data.get("target", "all"), product_id=request.data.get("product") or None,
                       router_id=request.data.get("router") or None, group_id=request.data.get("group") or None,
                       phones=request.data.get("phones", ""))
        phones = services.job_recipients(j)
        return response.Response({"count": len(phones), "sample": phones[:10]})

    @decorators.action(detail=False, methods=["get"])
    def balance(self, request):
        return response.Response(services.sms_balance())


# ------------------------------------------------------------------------------------------------ routers & fibre
class RouterConfigBackupViewSet(NetPilotViewSet):
    queryset = RouterConfigBackup.objects.select_related("router")
    serializer_class = S(RouterConfigBackup, router_name=serializers.CharField(source="router.name", read_only=True))
    module = "network"
    filterset_fields = ["router"]
    http_method_names = ["get", "post", "delete"]

    def create(self, request, *args, **kwargs):
        need(request.user, "network.manage")
        b = services.backup_router(_router(request.data.get("router")), store_pending=False)
        if b is None:
            return response.Response({"detail": "Asked the router's site agent for its settings. Press Back up now again in a minute."}, status=202)
        return response.Response(self.get_serializer(b).data, status=201)

    @decorators.action(detail=False, methods=["get"], url_path="status")
    def backup_state(self, request):
        """Each router's last good backup — so a router that hasn't been backed up for days stands out."""
        return response.Response(services.backup_status())

    @decorators.action(detail=True, methods=["get"])
    def script(self, request, pk=None):
        """The backup as router commands you can paste to rebuild the router."""
        from django.http import HttpResponse

        b = self.get_object()
        lines = [f"# NetPilot backup of {b.router.name}, {timezone.localtime(b.created_at):%Y-%m-%d %H:%M}",
                 "# Passwords are not included: set them again after pasting."]
        for sec, rows in (b.data or {}).items():
            lines.append(f"\n/{sec.replace('/', ' ')}")
            for r in rows:
                parts = [f'{k}="{v}"' for k, v in r.items() if k not in ("id", "simulated") and v not in ("", None) and "••" not in str(v)
                         and not k.startswith(("bytes", "packets", "uptime", "running", "dynamic", "invalid", "active"))]
                if parts:
                    lines.append("add " + " ".join(parts))
        resp = HttpResponse("\n".join(lines) + "\n", content_type="text/plain")
        resp["Content-Disposition"] = f'attachment; filename="{b.router.name}-backup.rsc"'
        return resp

    @decorators.action(detail=True, methods=["post"])
    def restore(self, request, pk=None):
        """Put back what's missing from this backup (nothing existing is removed). ``confirm: true`` to send it."""
        need(request.user, "network.change")  # it sends settings to the router
        from apps.network.devices_extra import ActionError, restore_backup

        try:
            return response.Response(restore_backup(self.get_object(), by=request.user, dry_run=not request.data.get("confirm")))
        except ActionError as exc:
            raise ValidationError({"detail": str(exc)})


def _km(a, b):
    """Distance in metres between two [lat, lng] points."""
    from math import asin, cos, radians, sin, sqrt

    la1, lo1, la2, lo2 = map(radians, (a[0], a[1], b[0], b[1]))
    h = sin((la2 - la1) / 2) ** 2 + cos(la1) * cos(la2) * sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371000 * asin(sqrt(h))


class FiberNodeSerializer(S(FiberNode)):
    def validate(self, attrs):
        lat = attrs.get("latitude", getattr(self.instance, "latitude", None))
        lng = attrs.get("longitude", getattr(self.instance, "longitude", None))
        if lat is not None and not -90 <= float(lat) <= 90:
            raise ValidationError({"latitude": "Latitude is between −90 and 90 (Busia is about 0.46)."})
        if lng is not None and not -180 <= float(lng) <= 180:
            raise ValidationError({"longitude": "Longitude is between −180 and 180 (Busia is about 34.11)."})
        ports = attrs.get("ports", getattr(self.instance, "ports", None))
        used = attrs.get("ports_used", getattr(self.instance, "ports_used", 0)) or 0
        if ports is not None and used > ports:
            raise ValidationError({"ports_used": f"Only {ports} ports — can't have {used} in use."})
        return attrs


class FiberRouteSerializer(S(FiberRoute)):
    def validate(self, attrs):
        coords = attrs.get("coordinates", getattr(self.instance, "coordinates", None)) or []
        clean = []
        for c in coords if isinstance(coords, list) else [None]:
            try:
                lat, lng = float(c[0]), float(c[1])
                assert -90 <= lat <= 90 and -180 <= lng <= 180
                clean.append([lat, lng])
            except Exception:  # noqa: BLE001
                raise ValidationError({"coordinates": "Bends must be a list of [latitude, longitude] pairs, e.g. [[0.46, 34.11], [0.47, 34.12]]."})
        a, b = attrs.get("from_node", getattr(self.instance, "from_node", None)), attrs.get("to_node", getattr(self.instance, "to_node", None))
        if a and b and a == b:
            raise ValidationError({"to_node": "A cable joins two different points."})
        if a and b:  # the cable's path: from the first point, through any bends, to the second point
            ends = [[float(a.latitude), float(a.longitude)], [float(b.latitude), float(b.longitude)]]
            if not clean or clean[0] != ends[0]:
                clean = [ends[0]] + [c for c in clean if c not in ends] + [ends[1]]
        if len(clean) < 2:
            raise ValidationError({"to_node": "Choose the two points this cable joins (or draw it with at least two bends)."})
        attrs["coordinates"] = clean
        if not attrs.get("length_m"):
            attrs["length_m"] = int(round(sum(_km(p, q) for p, q in zip(clean, clean[1:]))))
        return attrs


class FiberNodeViewSet(NetPilotViewSet):
    queryset = FiberNode.objects.all()
    serializer_class = FiberNodeSerializer
    module = "network"
    filterset_fields = ["kind"]


class FiberRouteViewSet(NetPilotViewSet):
    queryset = FiberRoute.objects.select_related("from_node", "to_node")
    serializer_class = FiberRouteSerializer
    module = "network"
    filterset_fields = ["kind"]

    @decorators.action(detail=False, methods=["get"])
    def geojson(self, request):
        nodes = FiberNode.objects.annotate(boxes=Count("onus", filter=Q(onus__is_demo=False)),
                                           dark=Count("onus", filter=Q(onus__is_demo=False, onus__status="los")))
        feats = [{"type": "Feature", "properties": {"id": n.id, "name": n.name, "kind": n.kind, "boxes": n.boxes, "dark": n.dark,
                                                    "ports": n.ports, "ports_used": n.ports_used},
                  "geometry": {"type": "Point", "coordinates": [float(n.longitude), float(n.latitude)]}} for n in nodes]
        for r in FiberRoute.objects.all():  # a cable saved with bad points is left off the map instead of breaking it
            try:
                line = [[float(c[1]), float(c[0])] for c in r.coordinates]
            except (TypeError, ValueError, IndexError, KeyError):
                continue
            if len(line) >= 2:
                feats.append({"type": "Feature", "properties": {"id": r.id, "name": r.name, "kind": r.kind, "cores": r.cores,
                                                                "length_m": r.length_m, "cut": bool(r.cut_suspected_at)},
                              "geometry": {"type": "LineString", "coordinates": line}})
        return response.Response({"type": "FeatureCollection", "features": feats})


class OpticalUnitViewSet(NetPilotViewSet):
    queryset = OpticalUnit.objects.select_related("customer", "olt", "fiber_node")
    serializer_class = S(OpticalUnit, ("authorized_by", "job_state", "job_detail", "job_at", "external_id"),
                         customer_name=serializers.CharField(source="customer", default="", read_only=True),
                         olt_label=serializers.CharField(source="olt.name", default="", read_only=True),
                         fiber_node_name=serializers.CharField(source="fiber_node.name", default="", read_only=True))
    module = "network"
    filterset_fields = ["status", "olt_name", "olt"]
    search_fields = ["serial", "model"]

    @decorators.action(detail=False, methods=["post"])
    def sync(self, request):
        need(request.user, "network.manage")
        return response.Response(services.sync_optical_units())

    @decorators.action(detail=True, methods=["post"])
    def authorize(self, request, pk=None):
        """Authorise the box ON THE OLT (not just in NetPilot): serial, port, ONU number, VLAN and customer."""
        return self._job(request, "authorize")

    @decorators.action(detail=True, methods=["post"])
    def job(self, request, pk=None):
        """Run a job for this box on its OLT: authorize, remove, reboot, signal. ``preview: true`` only shows the lines."""
        return self._job(request, str(request.data.get("job") or ""))

    def _job(self, request, job):
        from .onu_jobs import JOBS, JobError, preview, start

        if job not in JOBS or job == "find_new":
            raise ValidationError({"job": "Choose authorize, remove, reboot or signal."})
        need(request.user, "network.view" if job == "signal" else "network.provision", "network.manage")
        o = self.get_object()
        extra = {k: request.data.get(k) for k in ("onu_id", "vlan", "port", "onu_type", "mode", "customer", "line_profile",
                                                  "service_profile", "desc", "profile", "zone")}
        if request.data.get("olt"):
            from .models import OLT as _OLT

            o.olt = get_object_or_404(_OLT, pk=request.data.get("olt"))
            o.olt_name = o.olt.name
        try:
            if request.data.get("preview"):
                return response.Response({"lines": preview(o, job, extra)})
            res = start(o, job, by=request.user, extra=extra)
        except JobError as exc:
            raise ValidationError({"detail": str(exc)})
        o.refresh_from_db()
        data = self.get_serializer(o).data
        if job == "authorize" and self.action == "authorize":  # older clients read the box itself from this answer
            return response.Response({**res, **data, "onu": data})
        return response.Response({**res, "onu": data})


class ManagedDeviceViewSet(NetPilotViewSet):
    queryset = ManagedDevice.objects.select_related("customer")
    serializer_class = S(ManagedDevice, ("pending", "acs_id", "acs_root"), customer_name=serializers.CharField(source="customer", default="", read_only=True),
                         # "online" is only true while the router keeps checking in (the saved flag can be days old)
                         online=serializers.SerializerMethodField(),
                         get_online=lambda self, d: bool(d.online) and not _quiet("tr069", d.last_inform_at))
    module = "network"
    search_fields = ["serial", "ssid", "pppoe_username", "customer__user__first_name", "customer__user__last_name", "customer__account_number"]

    def is_read_only_action(self, action):
        if action == "connection" and self.request.method == "GET":  # reading the status is for anyone who can see this page
            return True
        return super().is_read_only_action(action)

    def get_queryset(self):
        from apps.network.freshness import QUIET_AFTER

        qs = super().get_queryset()
        p = self.request.query_params
        if self.action == "list" and p.get("samples") != "show" and qs.filter(is_demo=False).exists():
            qs = qs.filter(is_demo=False)  # sample routers step aside once real ones are read from GenieACS
        if p.get("online") in ("true", "false"):  # same rule as the badge: online = checked in recently
            fresh = Q(online=True, last_inform_at__gte=timezone.now() - timedelta(seconds=QUIET_AFTER["tr069"]))
            qs = qs.filter(fresh) if p["online"] == "true" else qs.exclude(fresh)
        return qs

    @decorators.action(detail=False, methods=["post"])
    def sync(self, request):
        from .acs import AcsError

        need(request.user, "network.manage")
        try:
            return response.Response(services.sync_managed_devices())
        except AcsError as exc:
            raise ValidationError({"detail": str(exc)})

    @decorators.action(detail=False, methods=["get", "put"])
    def connection(self, request):
        """The GenieACS address NetPilot talks to (owner only to change; the password is never sent back)."""
        from . import acs

        need(request.user, "network.view")
        if request.method == "PUT":
            if not services.is_owner(request.user):
                raise PermissionDenied("Only the owner can change the GenieACS connection.")
            try:
                acs.settings_save(request.data, by=request.user)
            except acs.AcsError as exc:
                raise ValidationError({"detail": str(exc)})
            audit("ops.genieacs_settings", category="network")
        data = acs.settings_get()
        if not (request.user.has_code("network.manage") or services.is_owner(request.user)):
            data["username"] = ""
        real = ManagedDevice.objects.filter(is_demo=False).count()
        return response.Response({**data, "real_devices": real, "sample_devices": ManagedDevice.objects.filter(is_demo=True).count()})

    @decorators.action(detail=True, methods=["post"])
    def welcome(self, request, pk=None):
        """Set up from account: link the router to its customer by serial and put the customer's PPPoE login on it."""
        from . import fibre_care

        need(request.user, "network.provision", "network.manage")
        d = self.get_object()
        if request.data.get("customer"):
            from apps.customers.models import Customer

            d.customer = get_object_or_404(Customer, pk=request.data["customer"])
        res = fibre_care.welcome(d, force=True, by=request.user)
        if res["result"] in ("no_customer", "no_pppoe", "failed"):
            raise ValidationError({"detail": res["detail"]})
        return response.Response({**self.get_serializer(d).data, **res})

    @decorators.action(detail=False, methods=["post"], url_path="connection/test")
    def connection_test(self, request):
        from . import acs

        need(request.user, "network.manage")
        return response.Response(acs.test())

    @decorators.action(detail=True, methods=["post"])
    def command(self, request, pk=None):
        """Reboot, change Wi-Fi name/password or PPPoE login — sent at the device's next check-in."""
        from . import acs

        need(request.user, "network.provision", "network.manage")
        d = self.get_object()
        kind = request.data.get("kind")
        if kind == "factory_reset" and not services.is_owner(request.user):
            raise PermissionDenied("Only the owner can factory-reset a customer's router.")
        try:
            payload = acs.check_command(kind, request.data)
        except acs.AcsError as exc:
            raise ValidationError({"detail": str(exc)})
        entry = {"kind": kind, **{k: ("••••" if "password" in k else v) for k, v in payload.items()},
                 "at": timezone.now().isoformat(), "by": str(request.user)}
        if d.is_demo:
            state, note = "sample", "Sample router — nothing was sent."
        else:
            try:
                state = acs.send(d, kind, payload)
            except acs.AcsError as exc:
                entry.update(state="failed", detail=str(exc))
                d.pending = ((d.pending or []) + [entry])[-20:]
                d.save(update_fields=["pending", "updated_at"])
                raise ValidationError({"detail": str(exc)})
            note = "The router took the change." if state == "done" else "The router is off or busy — GenieACS sends it at its next check-in."
        entry["state"] = state
        d.pending = ((d.pending or []) + [entry])[-20:]  # the last 20 changes, newest last
        if kind == "wifi" and payload.get("ssid"):
            d.ssid = payload["ssid"]
        if kind == "pppoe" and payload.get("username"):
            d.pppoe_username = payload["username"]
        d.save()
        audit(f"ops.acs_{kind}", category="network", target=d)
        return response.Response({**self.get_serializer(d).data, "state": state, "detail": note})


class TechnicianLocationView(views.APIView):
    def post(self, request):
        need(request.user, "fieldops.view")
        try:
            lat, lng = float(request.data.get("latitude")), float(request.data.get("longitude"))
        except (TypeError, ValueError):
            raise ValidationError("Location missing.")
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            raise ValidationError("Location out of range.")
        TechnicianLocation.objects.create(user=request.user, latitude=round(lat, 6), longitude=round(lng, 6),
                                          accuracy_m=request.data.get("accuracy") or None,
                                          work_order_id=to_int(request.data.get("work_order"), 0) or None)
        return response.Response({"ok": True}, status=201)

    def get(self, request):
        need(request.user, "fieldops.manage", "support.view", "network.view")
        since = timezone.now() - timedelta(hours=12)
        latest = {}
        for loc in TechnicianLocation.objects.filter(recorded_at__gte=since).select_related("user", "work_order__customer"):
            if loc.user_id not in latest:
                wo = loc.work_order
                latest[loc.user_id] = {"technician": loc.user.get_full_name() or loc.user.email, "latitude": loc.latitude,
                                       "longitude": loc.longitude, "at": loc.recorded_at, "accuracy_m": loc.accuracy_m,
                                       "job": wo.number if wo else "", "customer": str(wo.customer) if wo and wo.customer else "",
                                       "status": "on a job" if wo else "available"}
        return response.Response(list(latest.values()))


# ------------------------------------------------------------------------------------------------ back office
class StockMovementViewSet(NetPilotViewSet):
    queryset = StockMovement.objects.select_related("item", "by")
    serializer_class = S(StockMovement, ("balance_after", "by"), item_name=serializers.CharField(source="item.name", read_only=True))
    module = "finance"
    filterset_fields = ["kind", "item"]
    http_method_names = ["get", "post"]

    def create(self, request, *args, **kwargs):
        need(request.user, "finance.manage", "coverage.manage")
        from apps.coverage.models import InventoryItem

        item = get_object_or_404(InventoryItem, pk=request.data.get("item"))
        m = services.move_stock(item, request.data.get("kind", "in"), to_int(request.data.get("quantity"), 0), request.user,
                                request.data.get("reason", ""), request.data.get("to_location", ""))
        return response.Response(self.get_serializer(m).data, status=201)

    @decorators.action(detail=False, methods=["get"])
    def low(self, request):
        from apps.coverage.models import InventoryItem

        rows = InventoryItem.objects.filter(status="in_stock", quantity__lte=to_int(request.query_params.get("at"), 3))
        return response.Response([{"id": i.id, "name": i.name, "sku": i.sku, "quantity": i.quantity, "location": i.location}
                                  for i in rows[:300]])


class PurchaseOrderViewSet(NetPilotViewSet):
    queryset = PurchaseOrder.objects.select_related("supplier")
    serializer_class = S(PurchaseOrder, ("number", "total", "received_at", "created_by"),
                         supplier_name=serializers.CharField(source="supplier.name", default="", read_only=True))
    module = "finance"
    filterset_fields = ["status", "supplier"]

    def perform_create(self, serializer):
        lines = serializer.validated_data.get("lines") or []
        self._save_safely(serializer, number=services.seq(PurchaseOrder, "PO"), created_by=self.request.user,
                          total=services.quote_total([{"unit_price": l.get("unit_cost"), "quantity": l.get("quantity")} for l in lines]))

    @decorators.action(detail=True, methods=["post"])
    def receive(self, request, pk=None):
        return response.Response(self.get_serializer(services.receive_po(self.get_object(), request.user)).data)


class AssetViewSet(NetPilotViewSet):
    queryset = Asset.objects.select_related("assigned_to")
    serializer_class = S(Asset, value_now=serializers.SerializerMethodField())
    module = "finance"
    filterset_fields = ["status", "category"]
    search_fields = ["name", "tag"]

    def get_serializer_class(self):
        cls = super().get_serializer_class()

        def value_now(self_, o):
            if not o.purchase_date:
                return o.purchase_cost
            years = (timezone.localdate() - o.purchase_date).days / 365
            return round(float(o.purchase_cost) * max(0.0, 1 - years / max(1, o.useful_life_years)), 2)
        cls.get_value_now = value_now
        return cls


class BudgetViewSet(NetPilotViewSet):
    queryset = Budget.objects.all()
    serializer_class = S(Budget, spent=serializers.SerializerMethodField())
    module = "finance"

    def get_serializer_class(self):
        cls = super().get_serializer_class()

        def spent(self_, o):
            from django.db.models import Sum

            from apps.payments.models import Expense

            return Expense.objects.filter(category=o.category, expense_date__year=o.month.year,
                                          expense_date__month=o.month.month).aggregate(s=Sum("amount"))["s"] or 0
        cls.get_spent = spent
        return cls


class RecurringExpenseViewSet(NetPilotViewSet):
    queryset = RecurringExpense.objects.select_related("supplier")
    serializer_class = S(RecurringExpense)
    module = "finance"

    @decorators.action(detail=False, methods=["post"])
    def process_due(self, request):
        need(request.user, "finance.manage")
        return response.Response({"recorded": services.process_recurring()})


class ShopSaleViewSet(NetPilotViewSet):
    queryset = ShopSale.objects.select_related("cashier")
    serializer_class = S(ShopSale, ("number", "total", "status", "payment", "cashier", "cash_amount", "mobile_amount"),
                         cashier_name=serializers.CharField(source="cashier.get_full_name", default="", read_only=True))
    module = "finance"
    filterset_fields = ["method", "status"]
    search_fields = ["number", "customer_name", "phone"]
    http_method_names = ["get", "post"]

    def create(self, request, *args, **kwargs):
        need(request.user, "finance.manage", "payments.view")
        d = request.data
        sale = services.shop_sale(d.get("lines") or [], d.get("method", "cash"), request.user, d.get("cash_amount"),
                                  d.get("mobile_amount"), d.get("mobile_reference", ""), d.get("phone", ""), d.get("customer_name", ""))
        return response.Response(self.get_serializer(sale).data, status=201)

    @decorators.action(detail=True, methods=["post"])
    def void(self, request, pk=None):
        need(request.user, "finance.adjust")
        s = self.get_object()
        if s.status == "void":
            raise ValidationError("Already cancelled.")
        from apps.coverage.models import InventoryItem

        for ln in s.lines:
            item = InventoryItem.objects.filter(pk=ln.get("item")).first()
            if item:
                services.move_stock(item, "in", int(ln["quantity"]), request.user, reason=f"Sale {s.number} cancelled")
        s.status = "void"
        s.save(update_fields=["status", "updated_at"])
        audit("ops.shop_sale_void", category="payment", target=s)
        return response.Response(self.get_serializer(s).data)

    @decorators.action(detail=False, methods=["get"])
    def zreport(self, request):
        day = request.query_params.get("day")
        d = datetime.fromisoformat(day).date() if day else timezone.localdate()
        out = services.drawer_summary(d)
        drawer = CashDrawerDay.objects.filter(day=d).first()
        out["drawer"] = model_serializer(CashDrawerDay)(drawer).data if drawer else None
        return response.Response(out)

    @decorators.action(detail=False, methods=["post"])
    def close_day(self, request):
        need(request.user, "finance.manage")
        d = timezone.localdate()
        summary = services.drawer_summary(d)
        from decimal import Decimal

        opening = Decimal(str(request.data.get("opening_cash") or 0))
        counted = Decimal(str(request.data.get("counted_cash") or 0))
        expected = opening + summary["cash_in"] - summary["cash_out"]
        drawer, _ = CashDrawerDay.objects.update_or_create(day=d, defaults={
            "opening_cash": opening, "counted_cash": counted, "expected_cash": expected, "difference": counted - expected,
            "notes": str(request.data.get("notes") or "")[:255], "closed_by": request.user})
        audit("ops.cash_drawer_closed", category="payment", target=drawer, metadata={"difference": str(drawer.difference)})
        return response.Response(model_serializer(CashDrawerDay)(drawer).data)


class QuoteViewSet(NetPilotViewSet):
    queryset = Quote.objects.select_related("customer")
    serializer_class = S(Quote, ("number", "total", "created_by"))
    module = "finance"
    filterset_fields = ["status"]
    search_fields = ["number", "client_name", "client_phone"]

    def perform_create(self, serializer):
        self._save_safely(serializer, number=services.seq(Quote, "Q"), created_by=self.request.user,
                          total=services.quote_total(serializer.validated_data.get("lines")))

    def perform_update(self, serializer):
        lines = serializer.validated_data.get("lines", serializer.instance.lines)
        self._save_safely(serializer, total=services.quote_total(lines))

    @decorators.action(detail=True, methods=["post"])
    def to_invoice(self, request, pk=None):
        inv = services.quote_to_invoice(self.get_object(), request.user)
        return response.Response({"invoice": inv.number, "id": inv.id})


class StaffPayProfileViewSet(NetPilotViewSet):
    queryset = StaffPayProfile.objects.all()
    serializer_class = S(StaffPayProfile)
    module = "finance"
    view_code = "finance.manage"


class SalaryPaymentViewSet(NetPilotViewSet):
    queryset = SalaryPayment.objects.select_related("profile", "requested_by", "approved_by")
    serializer_class = S(SalaryPayment, ("status", "requested_by", "approved_by", "reference", "sent_at"),
                         staff=serializers.CharField(source="profile.name", read_only=True),
                         phone=serializers.CharField(source="profile.phone", read_only=True))
    module = "finance"
    view_code = "finance.manage"
    filterset_fields = ["status"]
    http_method_names = ["get", "post"]

    def perform_create(self, serializer):
        obj = self._save_safely(serializer, requested_by=self.request.user)
        audit("ops.salary_requested", category="payment", target=obj, metadata={"amount": str(obj.amount), "to": obj.profile.name})

    def is_allowed(self, action, user):
        if action == "approve":
            return services.is_owner(user)
        return super().is_allowed(action, user)

    def is_allowed_object(self, action, user, obj):
        if action == "approve":
            return services.is_owner(user)
        return super().is_allowed_object(action, user, obj)

    @decorators.action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        sp = self.get_object()
        if request.data.get("reject"):
            sp.status, sp.approved_by, sp.note = "rejected", request.user, str(request.data.get("note") or "")[:255]
            sp.save()
            return response.Response(self.get_serializer(sp).data)
        return response.Response(self.get_serializer(services.approve_salary(sp, request.user, request.data.get("how", "mpesa"),
                                                                             request.data.get("reference", ""))).data)


# ------------------------------------------------------------------------------------------------ housekeeping
class StaffNoteViewSet(NetPilotViewSet):
    queryset = StaffNote.objects.all()
    serializer_class = S(StaffNote, ("user",))
    module = "notes"
    owner_field = "user"
    owner_create = True
    owner_actions = {"list", "retrieve", "update", "partial_update", "destroy", "create"}

    def get_queryset(self):
        return StaffNote.objects.filter(user=self.request.user)  # private to each person

    def is_allowed(self, action, user):
        from apps.accounts.rbac import STAFF_ROLES

        return user.role in STAFF_ROLES

    def is_allowed_object(self, action, user, obj):
        return obj.user_id == user.pk

    def set_owner(self, serializer):
        return {"user": self.request.user}

    def perform_create(self, serializer):
        self._save_safely(serializer, user=self.request.user)


class DeletedRecordViewSet(NetPilotViewSet):
    queryset = DeletedRecord.objects.select_related("deleted_by")
    serializer_class = model_serializer(DeletedRecord, exclude=["data"], read_only=("model_label", "object_id", "summary", "deleted_by",
                                                                                   "restored_at", "restored_by"),
                                        extra={"deleted_by_name": serializers.CharField(source="deleted_by.get_full_name", default="", read_only=True)})
    module = "audit"
    filterset_fields = ["model_label"]
    search_fields = ["summary"]
    http_method_names = ["get", "post", "delete"]

    def is_allowed(self, action, user):
        if action in ("restore", "destroy", "empty"):
            return services.is_owner(user)
        return super().is_allowed(action, user)

    @decorators.action(detail=True, methods=["post"])
    def restore(self, request, pk=None):
        return response.Response(self.get_serializer(services.restore_record(self.get_object(), request.user)).data)

    @decorators.action(detail=False, methods=["post"])
    def empty(self, request):
        n, _ = DeletedRecord.objects.filter(created_at__lt=timezone.now() - timedelta(days=to_int(request.data.get("older_than_days"), 30))).delete()
        audit("ops.recycle_bin_emptied", category="general", metadata={"removed": n})
        return response.Response({"removed": n})


class SitePageViewSet(NetPilotViewSet):
    queryset = SitePage.objects.all()
    serializer_class = S(SitePage)
    module = "settings"
    public_actions = {"public"}
    lookup_field = "slug"

    @decorators.action(detail=True, methods=["get"], permission_classes=[permissions.AllowAny])
    def public(self, request, slug=None):
        p = get_object_or_404(SitePage, slug=slug, is_published=True)
        return response.Response({"slug": p.slug, "title": p.title, "body": p.body, "updated_at": p.updated_at})


class SmsForwarderViewSet(NetPilotViewSet):
    queryset = SmsForwarder.objects.all()
    serializer_class = model_serializer(SmsForwarder, exclude=["token_hash"], read_only=("last_seen_at", "created_by"))
    module = "payments"
    http_method_names = ["get", "post", "patch", "delete"]

    def is_allowed(self, action, user):
        if action in ("create", "destroy", "partial_update", "update"):
            return services.is_owner(user)
        return super().is_allowed(action, user)

    def create(self, request, *args, **kwargs):
        token, h = services.forwarder_token()
        fw = SmsForwarder.objects.create(name=str(request.data.get("name") or "Backup phone")[:80],
                                         till_or_number=str(request.data.get("till_or_number") or "")[:20], token_hash=h,
                                         created_by=request.user)
        audit("ops.sms_forwarder_added", category="payment", target=fw)
        from django.conf import settings as dj

        return response.Response({**self.get_serializer(fw).data, "token": token,
                                  "post_url": dj.PUBLIC_SITE_URL.rstrip("/") + "/api/v1/ops/sms-in/"}, status=201)

    @decorators.action(detail=False, methods=["get"])
    def received(self, request):
        rows = ForwardedPayment.objects.select_related("payment")[:200]
        return response.Response([{"date": f.created_at, "receipt": f.receipt, "amount": f.amount, "phone": f.phone,
                                   "name": f.payer_name, "status": f.get_status_display(),
                                   "payment": f.payment.reference if f.payment else ""} for f in rows])


class SmsInView(views.APIView):
    """The backup phone posts each M-Pesa message here (header X-NetPilot-Phone: its token)."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def post(self, request):
        return response.Response(services.ingest_sms(request.headers.get("X-NetPilot-Phone", ""),
                                                     request.data.get("message") or request.data.get("text") or ""))


# ------------------------------------------------------------------------------------------------ router tools
class RouterToolsView(views.APIView):
    """Look inside a router (read-only), check it, restart it, switch its hotspot, and get ready-made scripts."""

    READ = {"explore", "discovery", "diagnostics", "logs", "load-balance", "qos", "app-bundles", "import-scan", "roaming",
            "offline-history"}

    def get(self, request, pk, tool):
        if tool == "app-bundles":  # a ready-made script, no router data: also for whoever manages packages
            need(request.user, "network.view", "hotspot.view", "catalog.view")
        else:
            need(request.user, "network.view", "hotspot.view")
        from apps.network import mikrotik

        router = None if tool == "app-bundles" else _router(pk)
        try:
            if tool == "explore":
                return response.Response({"rows": mikrotik.call(router, "read_path", request.query_params.get("path", "interface"))})
            if tool == "discovery":
                return response.Response({"rows": services.discovery(router)})
            if tool == "ip-conflicts":
                from apps.network.care import ip_conflicts

                return response.Response(ip_conflicts(router))
            if tool == "diagnostics":
                return response.Response({"checks": services.diagnostics(router)})
            if tool == "logs":
                return response.Response({"rows": mikrotik.call(router, "read_path", "log")[-300:]})
            if tool == "load-balance":
                q = request.query_params
                return response.Response({"script": services.load_balance_script(router, q.get("wan1", "ether1"), q.get("wan2", "ether2"),
                                                                                 q.get("gw1", ""), q.get("gw2", ""), q.get("mode", "failover"))})
            if tool == "qos":
                return response.Response({"script": services.qos_script(router)})
            if tool == "app-bundles":
                return response.Response({"script": services.app_bundle_script()})
            if tool == "import-scan":
                need(request.user, "customers.create", "network.manage")
                return response.Response({"rows": services.import_scan(router)})
            if tool == "offline-history":
                from apps.network.models import NetworkAlert

                rows = NetworkAlert.objects.filter(router=router).order_by("-created_at")[:100]
                return response.Response({"rows": [{"date": a.created_at, "title": getattr(a, "title", str(a)),
                                                    "severity": getattr(a, "severity", ""), "resolved_at": getattr(a, "resolved_at", None)}
                                                   for a in rows]})
        except Exception as exc:  # noqa: BLE001 — show the router's own reason (offline, not readable…)
            return response.Response({"error": str(exc)[:300], "rows": [], "checks": []}, status=200)
        raise ValidationError("Unknown tool.")

    def post(self, request, pk, tool):
        from apps.network import mikrotik

        router = _router(pk)
        if tool == "reboot":
            need(request.user, "network.change", "network.provision")  # same right as restarting dishes and APs
            r = mikrotik.call(router, "reboot")
            audit("network.router_reboot", category="network", target=router)
            return response.Response(r)
        if tool == "hotspot":
            from . import activations

            if request.data.get("enabled") in (True, "true", 1, "1"):
                return response.Response(activations.resume_hotspot(router, request.user))
            return response.Response(activations.pause_hotspot(router, request.data.get("minutes"), request.data.get("reason", ""), request.user))
        if tool == "auto-reboot":
            need(request.user, "network.manage")
            t = request.data.get("time")
            from apps.network.models import Router

            Router.objects.filter(pk=router.pk).update(auto_reboot_at=t or None)
            audit("network.auto_reboot_set", category="network", target=router, metadata={"time": t})
            return response.Response({"auto_reboot_at": t or None})
        if tool == "import":
            need(request.user, "customers.create")
            from apps.catalog.models import Product

            pkg = get_object_or_404(Product, pk=request.data.get("package"), category="internet")
            until = _dt(request.data.get("active_until"), "active_until") if request.data.get("active_until") else None
            n = services.import_logins(router, request.data.get("rows") or [], pkg, request.user,
                                       request.data.get("default_password", ""), until, request.data.get("reason", ""))
            return response.Response({"created": n})
        raise ValidationError("Unknown tool.")


class CustomerListsView(views.APIView):
    """Online, offline, active, expired, grace, fair-usage and roaming lists for home and Wi-Fi users."""

    def get(self, request, view):
        # Field technicians may look up who is online or offline (read-only) to help on site.
        if view in ("online", "offline") and request.user.has_code("network.view"):
            pass
        else:
            need(request.user, "subscriptions.view")
        from . import activations

        qp = request.query_params
        if view == "roaming":
            rows = services.roaming_users()
            if qp.get("status") == "active":
                rows = [r for r in rows if r.get("status") in ("active", "grace")]
            elif qp.get("status") == "expired":
                rows = [r for r in rows if r.get("status") not in ("active", "grace")]
            if qp.get("router"):
                rows = [r for r in rows if str(r.get("now_on_id")) == qp["router"]]
            return response.Response({"count": len(rows), "results": rows})
        router = _router(qp["router"]) if qp.get("router") else None
        return response.Response(activations.lists(view, stype=qp.get("type", ""), router=router, q=qp.get("q", "").strip(),
                                                   fup_source=qp.get("fup_source", ""), status=qp.get("status", "")))

    def post(self, request, view):
        """/ops/lists/sync/ · /ops/lists/disconnect/ · /ops/lists/reconnect-sms/"""
        from . import activations

        d = request.data
        if view == "sync":
            return response.Response(activations.sync_all(request.user, _router(d["router"]) if d.get("router") else None))
        if view == "disconnect":
            return response.Response(activations.disconnect(d.get("id"), request.user))
        if view == "reconnect-sms":
            return response.Response(activations.reconnection_sms(d.get("ids") or [], request.user, d.get("channel") or ""))
        raise ValidationError("Unknown action.")


class WifiCodeHistoryView(views.APIView):
    """/ops/wifi-codes/<code>/history/ — the full story of one Wi-Fi code."""

    def get(self, request, code):
        if not (request.user.has_code("subscriptions.view") or request.user.has_code("hotspot.view")):
            raise PermissionDenied("This isn't part of your role.")
        from . import activations

        return response.Response(activations.wifi_code_history(code))


class HotspotPausesView(views.APIView):
    """Routers whose Wi-Fi login page is switched off (free internet there) — shown as a red notice."""

    def get(self, request):
        from . import activations

        return response.Response({"results": activations.paused_list()})


class RadiusLogView(views.APIView):
    def get(self, request):
        need(request.user, "network.view")
        from django.conf import settings

        url = (settings.RADIUS or {}).get("DATABASE_URL")
        if not url:
            return response.Response({"rows": [], "note": "RADIUS server not connected yet."})
        try:
            import psycopg

            with psycopg.connect(url, connect_timeout=5) as conn, conn.cursor() as cur:
                cur.execute("SELECT username, reply, authdate FROM radpostauth ORDER BY id DESC LIMIT 300")
                rows = [{"username": u, "result": r, "at": a} for u, r, a in cur.fetchall()]
            return response.Response({"rows": rows})
        except Exception as exc:  # noqa: BLE001
            return response.Response({"rows": [], "note": f"Couldn't read the RADIUS log: {str(exc)[:120]}"})


class ReportsView(views.APIView):
    def post(self, request, name):
        if name != "refresh-online":
            raise ValidationError("Unknown action.")
        need(request.user, "dashboard.view", "network.view")
        return response.Response(reports.refresh_online(to_int(request.data.get("router"), 0) or None))

    def get(self, request, name):
        q = request.query_params
        if name == "dashboard":
            need(request.user, "dashboard.view", "network.view")
            return response.Response(reports.dashboard(to_int(q.get("router"), 0) or None, request.user))
        need(request.user, "reports.view", "finance.view", "network.view")
        if name in ("income", "period", "transactions"):
            need(request.user, "finance.view")  # company income
        router = to_int(q.get("router"), 0) or None
        if name == "heavy-users":
            from datetime import date

            from .usage_insights import heavy_users

            try:
                day = date.fromisoformat(q["day"]) if q.get("day") else None
            except ValueError:
                raise ValidationError({"day": "Use a date like 2026-12-23."})
            return response.Response(heavy_users(day, to_int(q.get("min_gb"), 0) or extras.notify_settings()["heavy_min_gb"], 3))
        if name == "busy-hours":
            from .usage_insights import busy_hours

            return response.Response(busy_hours(to_int(q.get("days"), 7) or 7))
        if name == "data-usage":
            return response.Response(reports.data_usage(q.get("period", "daily"), router, q.get("type") or None,
                                                        q.get("order", "highest"), q.get("q", "")))
        if name == "income":
            return response.Response(reports.income_overview(q.get("granularity", "daily"), q.get("service") or None, router))
        if name == "period":
            start = _dt(q.get("from") or (timezone.now() - timedelta(days=7)).isoformat(), "from")
            end = _dt(q.get("to") or timezone.now().isoformat(), "to")
            return response.Response(reports.by_period(start, end, q.get("service") or None, router))
        if name == "activations":
            rows = reports.activations(to_int(q.get("days"), 30))
            if not (request.user.has_code("finance.view") or services.is_owner(request.user)):
                rows = [{k: v for k, v in r.items() if k != "price"} for r in rows]
            return response.Response({"results": rows})
        if name == "transactions":
            return response.Response(reports.transactions_graph())
        if name == "stk":
            return response.Response(reports.stk_status())
        raise ValidationError("Unknown report.")


class MySessionsView(views.APIView):
    """Every place your account is signed in; sign out the others."""

    def get(self, request):
        from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

        black = set(BlacklistedToken.objects.filter(token__user=request.user).values_list("token_id", flat=True))
        rows = OutstandingToken.objects.filter(user=request.user, expires_at__gt=timezone.now()).order_by("-created_at")[:50]
        return response.Response([{"id": t.id, "signed_in_at": t.created_at, "expires_at": t.expires_at,
                                   "active": t.id not in black} for t in rows])

    def post(self, request):
        from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

        keep = str(request.data.get("keep_refresh") or "")
        n = 0
        for t in OutstandingToken.objects.filter(user=request.user, expires_at__gt=timezone.now()):
            if keep and t.token == keep:
                continue
            _, created = BlacklistedToken.objects.get_or_create(token=t)
            n += int(created)
        audit("auth.signed_out_elsewhere", category="security", metadata={"sessions": n})
        return response.Response({"signed_out": n})


class PlanOptionsView(views.APIView):
    """Per-package options copied from hotspot panels: when it's offered (night plans), TV/device pass, app-only bundle."""

    def get(self, request):
        need(request.user, "hotspot.view", "catalog.view")
        from apps.catalog.models import Product

        rows = []
        for p in Product.objects.filter(category__in=("hotspot", "internet")).select_related("internet").order_by("category", "price"):
            pkg = getattr(p, "internet", None)
            rows.append({"id": p.id, "name": p.name, "category": p.category, "price": p.price, "minutes": p.service_minutes,
                         "is_active": p.is_active, "visible_from": p.visible_from, "visible_until": p.visible_until,
                         "visible_days": p.visible_days, "device_pass": p.device_pass,
                         "allowed_apps": pkg.allowed_apps if pkg else [], "visible_now": services.package_visible(p)})
        return response.Response({"results": rows, "apps": list(services.APP_DOMAINS)})

    def post(self, request):
        need(request.user, "hotspot.manage", "catalog.manage")
        from apps.catalog.models import InternetPackage, Product

        p = get_object_or_404(Product, pk=request.data.get("id"))
        d = request.data
        changed = {}
        for f in ("visible_from", "visible_until"):
            if f in d:
                setattr(p, f, d[f] or None)
                changed[f] = d[f]
        if "visible_days" in d:
            p.visible_days = "".join(sorted({c for c in str(d["visible_days"] or "") if c in "0123456"}))
            changed["visible_days"] = p.visible_days
        if "device_pass" in d:
            p.device_pass = d["device_pass"] in (True, "true", 1, "1")
            changed["device_pass"] = p.device_pass
        p.save()
        if "allowed_apps" in d:
            apps = [a for a in (d.get("allowed_apps") or []) if a in services.APP_DOMAINS]
            InternetPackage.objects.filter(product=p).update(allowed_apps=apps)
            changed["allowed_apps"] = apps
        audit("catalog.plan_options", category="catalog", target=p, changes={k: str(v) for k, v in changed.items()})
        return self.get(request)


# ------------------------------------------------------------------------------------------------ "Favorites" batch
from rest_framework import throttling  # noqa: E402

from . import extras  # noqa: E402


class PublicThrottle(throttling.AnonRateThrottle):
    rate = "20/min"


class AutoNotificationsView(views.APIView):
    def get(self, request):
        need(request.user, "notifications.manage", "settings.manage")
        return response.Response({"messages": extras.auto_list(), "settings": extras.notify_settings()})

    def post(self, request):
        need(request.user, "notifications.manage", "settings.manage")
        extras.save_auto(request.data, request.user)
        return self.get(request)


class RenewView(views.APIView):
    """One-tap renew link from an SMS: see the plan and pay by M-Pesa without logging in."""

    permission_classes = [permissions.AllowAny]
    throttle_classes = [PublicThrottle]

    def get(self, request, token):
        sub = extras.sub_from_token(token)
        u = sub.customer.user
        phone = u.phone or ""
        return response.Response({"first_name": u.first_name, "account": sub.customer.account_number, "plan": sub.package.name,
                                  "price": sub.package.price, "status": sub.status, "expires_at": sub.expires_at,
                                  "phone_hint": f"{phone[:4]}•••{phone[-3:]}" if len(phone) > 7 else ""})

    def post(self, request, token):
        pay = extras.renew_pay(token, request.data.get("phone"))
        return response.Response({"payment_id": pay.id, "status": pay.status, "message": pay.result_description, "demo": pay.is_demo}, status=201)


class RenewStatusView(views.APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [PublicThrottle]

    def get(self, request, token, pk):
        from apps.payments.models import Payment
        from apps.payments.services import check_pending_now

        sub = extras.sub_from_token(token)
        pay = get_object_or_404(Payment, pk=pk, subscription=sub)
        if pay.status in ("processing", "pending"):
            check_pending_now(pay)
            pay.refresh_from_db()
        sub.refresh_from_db()
        return response.Response({"status": pay.status, "reason": pay.result_description, "expires_at": sub.expires_at, "plan_status": sub.status})


class VoucherBulkView(views.APIView):
    def post(self, request):
        need(request.user, "hotspot.view")
        action = request.data.get("action")
        out = extras.voucher_bulk(request.data.get("ids") or [], action, request.user, request.data.get("filters"))
        if action == "export":
            from django.http import HttpResponse

            resp = HttpResponse(out, content_type="text/csv")
            resp["Content-Disposition"] = 'attachment; filename="vouchers.csv"'
            return resp
        return response.Response({"deleted": out})


class PrintVouchersView(views.APIView):
    def get(self, request):
        need(request.user, "hotspot.view")
        return response.Response(extras.printable(request.query_params))

    def post(self, request):
        need(request.user, "hotspot.view")
        from apps.hotspot.models import VoucherBatch

        ids = [int(i) for i in request.data.get("batches") or [] if str(i).isdigit()]
        n = VoucherBatch.objects.filter(pk__in=ids, printed_at__isnull=True).update(printed_at=timezone.now())
        audit("hotspot.vouchers_printed", category="hotspot", metadata={"batches": ids})
        return response.Response({"marked": n})


class ImportCsvView(views.APIView):
    def post(self, request):
        need(request.user, "customers.create")
        f = request.FILES.get("file")
        if not f or not f.name.lower().endswith(".csv"):
            raise ValidationError({"file": "Choose a .csv file (Excel: File → Save As → CSV)."})
        router = _router(request.data.get("router"))
        exp = _dt(f"{request.data.get('expiry_date')}T{request.data.get('expiry_time') or '23:59'}", "expiry_date") \
            if request.data.get("expiry_mode") == "date" and request.data.get("expiry_date") else None
        unit = {"months": 43200, "days": 1440, "hrs": 60, "mins": 1}.get(str(request.data.get("validity_unit", "months")).lower(), 43200)
        res = extras.csv_import(f, router, request.data.get("service_type", "pppoe"), request.user,
                                request.data.get("default_password", ""), max(1, to_int(request.data.get("default_validity"), 1)) * unit,
                                request.data.get("expiry_mode", "validity"), exp, request.data.get("update_existing") in ("true", "1", True),
                                commit=request.data.get("commit") in ("true", "1", True))
        return response.Response(res)


class SelfInstallView(views.APIView):
    def post(self, request):
        need(request.user, "network.manage")
        from apps.network.models import Router

        if request.data.get("router"):
            router = _router(request.data.get("router"))
        else:
            name = str(request.data.get("name") or "").strip()[:100]
            if not name:
                raise ValidationError({"name": "Name the new router (e.g. the site's name)."})
            # Pressing "Start router setup" again with the same name (a retry, a second try after a failed paste)
            # continues with that router instead of making a duplicate that never reports in.
            router = Router.objects.filter(name__iexact=name).order_by("id").first()
            if router is None:
                router = Router.objects.create(name=name, host="0.0.0.0", role="distribution", management="agent",
                                               provisioning_method="radius", is_managed=True)
        return response.Response({"router": router.id, "name": router.name, **extras.install_command(router, request.user)})


class InstallScriptView(views.APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [PublicThrottle]

    def get(self, request, token):
        from django.http import HttpResponse

        return HttpResponse(extras.install_script(token), content_type="text/plain; charset=utf-8")


class ExpiredCheckView(views.APIView):
    def get(self, request, pk):
        need(request.user, "network.view")
        router = _router(pk)
        return response.Response({**extras.expired_check(router), "script": extras.expired_pool_script(router)})

    def post(self, request, pk):
        need(request.user, "network.provision", "network.manage")
        return response.Response(extras.expired_fix(_router(pk), request.user))


class RouterManagedView(views.APIView):
    def post(self, request, pk):
        need(request.user, "network.manage")
        from apps.network.models import Router

        on = request.data.get("enabled") in (True, "true", 1, "1")
        Router.objects.filter(pk=pk).update(is_managed=on)
        audit("network.router_enabled" if on else "network.router_disabled", category="network", target=_router(pk))
        return response.Response({"is_managed": on})


class LeadConvertView(views.APIView):
    def post(self, request, pk):
        need(request.user, "customers.create", "sales.manage")
        from apps.coverage.models import Lead

        c = extras.convert_lead(get_object_or_404(Lead, pk=pk), request.user)
        return response.Response({"customer": c.id, "account": c.account_number})


class LeadStatsView(views.APIView):
    def get(self, request):
        need(request.user, "sales.manage", "coverage.view")
        from django.db.models import Count

        from apps.coverage.models import Lead

        by = dict(Lead.objects.values_list("stage").annotate(n=Count("id")))
        due = Lead.objects.filter(appointment_at__lte=timezone.now(), stage__in=("new", "contacted", "survey", "quoted")).count()
        return response.Response({"total": sum(by.values()), "new": by.get("new", 0), "follow_ups_due": due, "converted": by.get("won", 0),
                                  "lost": by.get("lost", 0)})


class CleanupView(views.APIView):
    def post(self, request):
        d = request.data
        return response.Response(extras.cleanup_accounts(d.get("criteria", "expired"), d.get("service_type", ""),
                                                         to_int(d.get("router"), 0) or None, to_int(d.get("older_days"), 90),
                                                         request.user, commit=d.get("commit") in (True, "true", 1, "1")))


class ApRefreshView(views.APIView):
    def post(self, request):
        need(request.user, "network.manage", "hotspot.manage")
        return response.Response({"updated": extras.refresh_ap_ips()})


class DevicePassToolsView(views.APIView):
    def post(self, request, tool):
        need(request.user, "hotspot.manage")
        if tool == "correct":
            b = extras.correct_binding(request.data.get("code_or_mac"), request.data.get("new_mac"), request.user)
            return response.Response({"id": b.id, "mac_address": b.mac_address})
        if tool == "sync":
            from .models import DeviceBinding

            q = DeviceBinding.objects.filter(status="active")
            if request.data.get("router"):
                q = q.filter(location__router=request.data.get("router"))
            q.update(on_router=False)
            return response.Response(services.sync_bindings())
        raise ValidationError("Unknown tool.")


class UsersDirectoryView(views.APIView):
    """All customers with their plan, balance, IP/MAC and router — tabs like other ISP panels."""

    def get(self, request):
        need(request.user, "customers.view")
        from django.db.models import Q

        from apps.customers.models import Customer

        q = request.query_params
        tab, router, text = q.get("tab", "all"), to_int(q.get("router"), 0), (q.get("q") or "").strip()
        qs = Customer.objects.select_related("user").prefetch_related("subscriptions__package__internet", "subscriptions__pppoe__router")
        if tab == "active":
            qs = qs.filter(subscriptions__status__in=("active", "grace"))
        elif tab == "expired":
            qs = qs.filter(subscriptions__status__in=("expired", "suspended")).exclude(subscriptions__status__in=("active", "grace"))
        elif tab in ("hotspot", "pppoe", "static"):
            qs = qs.filter(subscriptions__package__internet__service_type=tab)
        elif tab == "new":
            qs = qs.filter(created_at__gte=timezone.now() - timedelta(days=7))
        if router:
            qs = qs.filter(subscriptions__pppoe__router=router)
        if text:
            from apps.accounts.validators import phone_search_part

            qs = qs.filter(Q(user__first_name__icontains=text) | Q(user__last_name__icontains=text) | Q(user__phone__icontains=phone_search_part(text) or text)
                           | Q(user__email__icontains=text) | Q(account_number__icontains=text) | Q(subscriptions__pppoe__username__icontains=text))
        qs = qs.distinct().order_by("-created_at")
        page, size = max(1, to_int(q.get("page"), 1)), min(100, to_int(q.get("page_size"), 25))
        total = qs.count()
        online = services.online_logins() if q.get("online") == "1" else {}
        rows = []
        for c in qs[(page - 1) * size: page * size]:
            sub = next(iter(sorted(c.subscriptions.all(), key=lambda s: (s.status not in ("active", "grace"), -s.pk))), None)
            acct = getattr(sub, "pppoe", None) if sub else None
            rows.append({"id": c.id, "username": acct.username if acct else c.account_number, "name": c.display_name, "account": c.account_number, "balance": c.account_balance,
                         "phone": c.user.phone, "email": c.user.email, "package": sub.package.name if sub else "",
                         "service_type": getattr(getattr(sub.package, "internet", None), "service_type", "") if sub else "",
                         "status": sub.status if sub else "no plan", "created_at": c.created_at,
                         "ip": (online.get(acct.username, {}) or {}).get("address") if acct else None,
                         "mac": (online.get(acct.username, {}) or {}).get("mac") if acct else None,
                         "router": str(getattr(acct, "router", "") or "") if acct else "", "subscription": sub.id if sub else None})
        return response.Response({"count": total, "results": rows})


# ------------------------------------------------------------------------------------------------ customers (add, 360° page)
from . import customer360 as c360  # noqa: E402
from .models import CustomerFup, FupProfile  # noqa: E402,F401


class FupProfileViewSet(NetPilotViewSet):
    queryset = FupProfile.objects.select_related("switch_plan")
    serializer_class = S(FupProfile, switch_plan_name=serializers.CharField(source="switch_plan.name", read_only=True))
    module = "customers"
    view_code = "customers.view"
    manage_code = "customers.manage"

    def _check(self, serializer, instance=None):
        from apps.catalog.plans_api import _kind_of, fup_switch_problem

        sw = serializer.validated_data.get("switch_plan", getattr(instance, "switch_plan", None))
        st = serializer.validated_data.get("service_type", getattr(instance, "service_type", ""))
        if sw and st and _kind_of(sw) != st:
            raise ValidationError({"switch_plan": f"{sw.name} isn't a {st} plan. Pick a slower plan of the same type."})
        if instance is not None:
            for i in instance.plans.select_related("product__internet"):
                why = fup_switch_problem(sw, i.product)
                if why:
                    raise ValidationError({"switch_plan": why})

    def perform_create(self, serializer):
        self._check(serializer)
        super().perform_create(serializer)

    def perform_update(self, serializer):
        self._check(serializer, serializer.instance)
        super().perform_update(serializer)


class CustomerFormOptionsView(views.APIView):
    """Everything the Add / Edit / Recharge forms choose from."""

    def get(self, request):
        need(request.user, "customers.view", "customers.create")
        from apps.catalog.models import Product
        from apps.hotspot.models import HotspotLocation
        from apps.network.models import Router

        plans = []
        for p in Product.objects.filter(is_active=True, category__in=("internet", "hotspot")).select_related("internet").order_by("price"):
            st = "hotspot" if p.category == "hotspot" else getattr(getattr(p, "internet", None), "service_type", "")
            if not st:
                continue
            routers = list(HotspotLocation.objects.filter(packages=p).exclude(router=None).values_list("router_id", flat=True).distinct()) if st == "hotspot" else []
            plans.append({"id": p.id, "name": p.name, "price": p.price, "type": st, "routers": routers,
                          "speed": f"{p.internet.download_mbps:g}/{p.internet.upload_mbps:g} Mbps" if getattr(p, "internet", None) else ""})
        return response.Response({
            "routers": [{"id": r.id, "name": r.name, "status": r.status} for r in Router.objects.filter(is_managed=True).order_by("name")],
            "plans": plans,
            "sms_groups": [{"id": g.id, "name": g.name} for g in SmsGroup.objects.order_by("name")],
            "fup_profiles": [{"id": f.id, "name": f.name, "label": f"{f.limit_value:g} {f.unit} {dict(c360_fup_periods())[f.period]}"} for f in FupProfile.objects.all()],
            "can": {"finance": services.is_owner(request.user) or request.user.has_code("finance.manage"),
                    "subscriptions": services.is_owner(request.user) or request.user.has_code("subscriptions.manage"),
                    "manage": services.is_owner(request.user) or request.user.has_code("customers.manage")},
            "suggested_password": c360.new_password(),
        })


def c360_fup_periods():
    from .models import FUP_PERIODS

    return FUP_PERIODS


class CustomerAddView(views.APIView):
    def post(self, request):
        return response.Response(c360.add_user(request.data, request.user), status=201)


class CustomerDuplicatesView(views.APIView):
    def get(self, request):
        need(request.user, "customers.view", "customers.create")
        q = request.query_params
        return response.Response({"results": c360.duplicates(q.get("phone", ""), q.get("email", ""), q.get("username", ""), q.get("name", ""))})


class RouterFreeIpsView(views.APIView):
    def get(self, request, pk):
        need(request.user, "customers.create", "customers.manage", "network.view")
        from apps.catalog.models import Product

        plan = Product.objects.filter(pk=request.query_params.get("plan") or 0).select_related("internet").first()
        pool = getattr(getattr(plan, "internet", None), "static_ip_range", "") if plan else ""
        return response.Response({"results": c360.free_ips(_router(pk), pool=pool)})


class CustomerActionView(views.APIView):
    """/ops/customers/<id>/<action>/ — profile, traffic (GET); passwords, recharge, edit, sync, message, fup, delete (POST)."""

    def _customer(self, pk):
        from apps.customers.models import Customer

        return get_object_or_404(Customer.objects.select_related("user"), pk=pk)

    def get(self, request, pk, action):
        c = self._customer(pk)
        if action == "profile":
            return response.Response(c360.profile(c, request.user))
        if action == "traffic":
            need(request.user, "customers.view")
            return response.Response(c360.traffic(c))
        raise ValidationError("Unknown action.")

    def post(self, request, pk, action):
        c = self._customer(pk)
        d = request.data
        if action == "passwords":
            return response.Response(c360.reveal_passwords(c, request.user))
        if action == "recharge":
            return response.Response(c360.recharge(c, d, request.user))
        if action == "edit":
            return response.Response(c360.edit(c, d, request.user))
        if action == "sync":
            return response.Response(c360.sync(c, request.user))
        if action == "message":
            return response.Response({"results": c360.send_message(c, d.get("channel", "sms"), d.get("text", ""), request.user)})
        if action == "fup":
            return response.Response(c360.set_fup(c, d, request.user))
        if action == "custom-plan":
            return response.Response(c360.custom_plan(c, d, request.user), status=201)
        if action == "delete":
            return response.Response(c360.delete_customer(c, request.user))
        raise ValidationError("Unknown action.")


class AgentSalesView(views.APIView):
    def get(self, request):
        need(request.user, "hotspot.view", "finance.view")
        qp = request.query_params
        d = services.agent_sales(request.user, agent=qp.get("agent") or None, status=qp.get("status", ""), date_kind=qp.get("date", "issued"),
                                 start=qp.get("from") or None, end=qp.get("to") or None, product=qp.get("plan") or None,
                                 batch=qp.get("batch") or None, q=qp.get("q", "").strip())
        d["batches"] = [{"id": i, "name": n} for i, n in d["batches"]]
        d["money_visible"] = request.user.has_code("finance.view")
        if not d["money_visible"]:  # counts and each agent's float only, no sales totals
            d["tiles"] = {k: v for k, v in d["tiles"].items() if k in ("issued", "sold", "unsold", "float_balance")}
        return response.Response(d)


class InsightsView(views.APIView):
    """/ops/insights/dashboard/ · /ops/insights/analytics/?year= · /ops/insights/company-progress/?year=&samples=show|hide

    Company income is only sent to staff who may see financial reports; others get the same page without amounts."""

    def get(self, request, name):
        need(request.user, "dashboard.view", "reports.view")
        from . import insights

        qp = request.query_params
        can_see_money = request.user.has_code("finance.view") or services.is_owner(request.user)
        if name == "dashboard":
            return response.Response(insights.dashboard_extras(request.user, to_int(qp.get("router"), 0) or None))
        if name == "analytics":
            return response.Response(insights.analytics(qp.get("year"), show_money=can_see_money))
        if name == "company-progress":
            return response.Response({**insights.company_progress(qp.get("year"), qp.get("samples"), show_money=can_see_money),
                                      "can_set_goals": services.is_owner(request.user)})
        raise ValidationError("Unknown report.")

    def post(self, request, name):
        """/ops/insights/company-goals/ — monthly targets and customer milestones (owner only)."""
        if name != "company-goals":
            raise ValidationError("Unknown action.")
        if not services.is_owner(request.user):
            raise PermissionDenied("Only the owner can change the company targets.")
        from . import insights

        return response.Response(insights.save_goals(request.data, request.user))


class SparePlanViewSet(NetPilotViewSet):
    """How many spares to keep for each equipment model (Devices → Spare parts)."""
    queryset = SparePlan.objects.select_related("stock_item")
    serializer_class = S(SparePlan)
    module = "network"


class DeviceCareView(views.APIView):
    """/ops/device-care/<tool>/ — automatic checks settings, fibre signal check, uptime report, spare parts."""

    def get(self, request, tool):
        need(request.user, "network.view")
        from . import device_care as dc

        if tool == "settings":
            return response.Response(dc.settings_get())
        if tool == "fibre":
            return response.Response(dc.fibre_status())
        if tool == "uptime":
            return response.Response(dc.uptime(max(1, min(to_int(request.query_params.get("days"), 7), 90))))
        if tool == "spares":
            return response.Response(dc.spares())
        if tool == "equipment":
            return response.Response(dc.equipment())
        raise ValidationError("Unknown tool.")

    def post(self, request, tool):
        need(request.user, "network.manage")
        from . import device_care as dc

        if tool == "settings":
            return response.Response(dc.settings_save(request.data, request.user))
        if tool == "fibre-check":  # read the next boxes now instead of waiting for the hourly round
            from .extras import once

            if not once(f"fibre_now:{timezone.localtime():%Y%m%d%H%M}"):
                raise ValidationError("Already started a minute ago — the readings arrive over the next few minutes.")
            return response.Response({"asked": dc.fibre_round(force=True)})
        if tool == "serial":
            o = dc.set_serial(request.data.get("kind"), to_int(request.data.get("id"), 0), request.data.get("serial"), request.user)
            return response.Response({"serial": o.serial_number})
        raise ValidationError("Unknown tool.")


class DevicesView(views.APIView):
    """/ops/devices/?type=&health=&q= — every network device with its health and performance (read-only)."""

    def get(self, request):
        need(request.user, "network.view")
        from . import devices

        qp = request.query_params
        kind = qp.get("type") or None
        if kind and kind not in devices.TYPES:
            raise ValidationError("Unknown device type.")
        everything = devices.collect()
        samples = sum(1 for r in everything if r["sample"])
        real = len(everything) - samples
        if qp.get("samples") == "hide":  # sample (demo) devices left over from setup, shown only when asked
            everything = [r for r in everything if not r["sample"]]
        rows = [r for r in everything if not kind or r["type"] == kind]
        if qp.get("health"):
            rows = [r for r in rows if r["health"] == qp["health"]]
        q = (qp.get("q") or "").strip().lower()
        if q:
            rows = [r for r in rows if q in f"{r['name']} {r['where']} {r['model']} {r['ip']}".lower()]
        return response.Response({"summary": devices.summary(everything), "results": rows[:1000], "count": len(rows),
                                  "samples": samples, "real": real})


class OLTSerializer(serializers.ModelSerializer):
    community = serializers.CharField(write_only=True, required=False, allow_blank=True)
    cli_password = serializers.CharField(write_only=True, required=False, allow_blank=True)
    enable_password = serializers.CharField(write_only=True, required=False, allow_blank=True)
    has_cli_password = serializers.SerializerMethodField()
    manage_label = serializers.CharField(source="get_manage_via_display", read_only=True)
    commands_checked = serializers.SerializerMethodField()
    has_community = serializers.SerializerMethodField()
    router_name = serializers.CharField(source="router.name", read_only=True)
    router_management = serializers.CharField(source="router.management", read_only=True)
    node_name = serializers.CharField(source="node.name", default="", read_only=True)
    brand_label = serializers.CharField(source="get_brand_display", read_only=True)
    poll_target = serializers.SerializerMethodField()

    class Meta:
        model = OLT
        exclude = ["_community", "_cli_password", "_enable_password"]
        read_only_fields = ["public_id", "created_at", "updated_at", "is_demo", "status", "last_seen_at", "last_checked_at",
                            "last_error", "sys_name", "sys_descr", "uptime_seconds", "onus_total", "onus_online", "forward_set_at"]

    def get_has_community(self, obj):
        return bool(obj._community)

    def get_has_cli_password(self, obj):
        return bool(obj._cli_password)

    def get_commands_checked(self, obj):
        from .onu_jobs import needs_checking

        return not needs_checking(obj)

    def get_poll_target(self, obj):
        from .olt import poll_target

        try:
            h, p = poll_target(obj)
            return f"{h}:{p}"
        except (TypeError, ValueError):
            return ""

    def validate(self, attrs):
        router = attrs.get("router") or getattr(self.instance, "router", None)
        port = attrs.get("external_port", getattr(self.instance, "external_port", None))
        if router and port and OLT.objects.filter(router=router, external_port=port).exclude(pk=getattr(self.instance, "pk", None)).exists():
            raise serializers.ValidationError({"external_port": f"Port {port} on {router.name} is already used by another OLT."})
        if port is not None and not (1024 <= port <= 65535):
            raise serializers.ValidationError({"external_port": "Use a port between 1024 and 65535."})
        pa = attrs.get("public_address", "")
        if pa and ":" in pa and not pa.rsplit(":", 1)[1].isdigit():
            raise serializers.ValidationError({"public_address": "Write it as host or host:port, e.g. 41.72.203.6:8084."})
        return attrs


class OLTViewSet(NetPilotViewSet):
    """OLTs watched over SNMP through their router (BNG). The SNMP community is generated if left blank and shown
    once; after that it is never shown again (it can be replaced with a new one)."""

    queryset = OLT.objects.select_related("router", "node")
    serializer_class = OLTSerializer
    module = "network"
    filterset_fields = ["router", "brand", "status", "node"]
    search_fields = ["name", "lan_ip", "router__name"]

    def perform_create(self, serializer):
        from . import olt as olt_svc

        d = serializer.validated_data
        community = d.pop("community", "") or olt_svc.new_community()
        cli_pw, en_pw = d.pop("cli_password", None), d.pop("enable_password", None)
        obj = serializer.save(external_port=d.get("external_port") or olt_svc.next_port(d["router"]))
        obj.community = community
        if cli_pw:
            obj.cli_password = cli_pw
        if en_pw:
            obj.enable_password = en_pw
        obj.save(update_fields=["_community", "_cli_password", "_enable_password"])
        audit("network.olt_added", category="network", target=obj, metadata={"router": obj.router.name, "brand": obj.brand})
        self._once = community

    def create(self, request, *args, **kwargs):
        resp = super().create(request, *args, **kwargs)
        resp.data["community_once"] = getattr(self, "_once", "")
        from .olt import forward_command, olt_snmp_command

        o = OLT.objects.get(pk=resp.data["id"])
        resp.data["forward_command"] = forward_command(o)
        resp.data["olt_command"] = olt_snmp_command(o)
        return resp

    def perform_update(self, serializer):
        community = serializer.validated_data.pop("community", None)
        cli_pw = serializer.validated_data.pop("cli_password", None)
        en_pw = serializer.validated_data.pop("enable_password", None)
        obj = serializer.save()
        if community:
            obj.community = community
        if cli_pw:
            obj.cli_password = cli_pw
        if en_pw:
            obj.enable_password = en_pw
        if community or cli_pw or en_pw:
            obj.save(update_fields=["_community", "_cli_password", "_enable_password"])
        audit("network.update", category="network", target=obj, changes={k: str(v)[:100] for k, v in serializer.validated_data.items()
                                                                           if k != "cli_templates"})

    @decorators.action(detail=True, methods=["get", "put"])
    def commands(self, request, pk=None):
        """The command lines NetPilot sends to this OLT for each job (built-in for Huawei/ZTE; yours for others)."""
        from .onu_jobs import BUILT_IN, JOB_LABEL, JOBS, needs_checking, templates

        o = self.get_object()
        if request.method == "PUT":
            self.require("network.manage")
            mine = {}
            for job in JOBS:
                lines = request.data.get(job)
                if isinstance(lines, str):
                    lines = lines.splitlines()
                if lines:
                    clean = [str(x).rstrip()[:300] for x in lines if str(x).strip()][:60]
                    if clean:
                        mine[job] = clean
            o.cli_templates = mine
            o.save(update_fields=["cli_templates", "updated_at"])
            audit("network.olt_commands_saved", category="network", target=o, metadata={"jobs": sorted(mine)})
        return response.Response({"templates": templates(o), "built_in": o.brand in BUILT_IN, "checked": not needs_checking(o),
                                  "custom": sorted((o.cli_templates or {}).keys()), "labels": JOB_LABEL,
                                  "values": ["sn", "frame", "slot", "pon", "onu_id", "vlan", "line_profile", "service_profile",
                                             "onu_type", "gemport", "desc"]})

    @decorators.action(detail=True, methods=["post"], url_path="find-new")
    def find_new(self, request, pk=None):
        """Ask the OLT which fibre boxes are plugged in but not authorised yet."""
        need(request.user, "network.provision", "network.manage")
        from .onu_jobs import JobError, start_for_olt

        try:
            return response.Response(start_for_olt(self.get_object(), "find_new", by=request.user))
        except JobError as exc:
            raise ValidationError({"detail": str(exc)})

    @decorators.action(detail=True, methods=["post"])
    def check(self, request, pk=None):
        from .olt import poll

        r = poll(self.get_object())
        if not r["ok"]:
            raise ValidationError({"detail": f"The OLT didn't answer: {r['error']}"})
        return response.Response({**r, "detail": f"OLT answered — {r['onus_online'] if r['onus_online'] is not None else '?'} of {r['onus_total']} ONUs online."})

    @decorators.action(detail=True, methods=["post"])
    def forward(self, request, pk=None):
        self.require("network.manage")
        from apps.core.exceptions import IntegrationError

        from .olt import set_forward

        try:
            return response.Response(set_forward(self.get_object(), request.user))
        except IntegrationError as exc:
            from .olt import forward_command

            return response.Response({"done": False, "command": forward_command(self.get_object()),
                                      "detail": f"Couldn't change the router ({exc}). Paste this line into its Terminal instead."})

    @decorators.action(detail=True, methods=["post"], url_path="new-community")
    def new_community(self, request, pk=None):
        """Replace the SNMP community (e.g. if it leaked). Shown once."""
        self.require("network.manage")
        from .olt import new_community, olt_snmp_command

        o = self.get_object()
        c = new_community()
        o.community = c
        o.save(update_fields=["_community", "updated_at"])
        audit("network.olt_community_replaced", category="network", target=o)
        return response.Response({"community_once": c, "olt_command": olt_snmp_command(o),
                                  "detail": "New community made. Set it on the OLT now — it won't be shown again."})

    @decorators.action(detail=True, methods=["get"])
    def setup(self, request, pk=None):
        from .olt import forward_command, olt_snmp_command

        o = self.get_object()
        return response.Response({"forward_command": forward_command(o), "olt_command": olt_snmp_command(o)})


# ------------------------------------------------------------------------------------------------ renewals & customer tools
from . import renewals  # noqa: E402


class RenewalsView(views.APIView):
    """GET expiring|winback lists; POST remind (WhatsApp/SMS/Telegram) or renew-now (M-Pesa request to the customer)."""

    def get(self, request, kind):
        need(request.user, "customers.view", "subscriptions.view")
        days = to_int(request.query_params.get("days"), 3 if kind == "expiring" else 30)
        if kind == "expiring":
            return response.Response({"results": renewals.expiring(days)})
        if kind == "winback":
            return response.Response({"results": renewals.winback(days)})
        raise ValidationError("Unknown list.")

    def post(self, request, kind):
        d = request.data
        if kind == "remind":
            return response.Response(renewals.remind(d.get("ids") or [], d.get("channel", ""), d.get("text", ""), request.user,
                                                     d.get("kind") or "expiring"))
        if kind == "renew-now":
            return response.Response(renewals.renew_now(d.get("subscription"), request.user))
        raise ValidationError("Unknown action.")


class CustomerMapView(views.APIView):
    def get(self, request):
        need(request.user, "customers.view")
        return response.Response({"results": renewals.map_points()})


class CustomerBulkView(views.APIView):
    """Ticked customers in the customer list: send a message, move to a router, or move to a plan."""

    def post(self, request):
        d = request.data
        ids = [int(i) for i in (d.get("customers") or []) if str(i).isdigit()][:2000]
        if not ids:
            raise ValidationError("Tick at least one customer.")
        action = d.get("action")
        if action == "message":
            from apps.customers.models import Customer

            need(request.user, "customers.manage", "notifications.manage")
            out = {"sent": 0, "failed": 0, "problems": []}
            for c in Customer.objects.filter(pk__in=ids).select_related("user"):
                try:
                    res = c360.send_message(c, d.get("channel", "sms"), d.get("text", ""), request.user)
                    ok = all(r["status"] in ("sent", "simulated", "delivered") for r in res)
                    out["sent" if ok else "failed"] += 1
                    if not ok:
                        out["problems"].append(f"{c.display_name}: {res[0].get('error') or res[0]['status']}"[:160])
                except ValidationError as exc:
                    out["failed"] += 1
                    det = exc.detail
                    msg = next(iter(det.values())) if isinstance(det, dict) else det
                    out["problems"].append(f"{c.display_name}: {msg[0] if isinstance(msg, list) else msg}"[:160])
            out["problems"] = out["problems"][:20]
            return response.Response(out)
        if action in ("router", "plan"):
            need(request.user, "subscriptions.manage", "network.manage")
            params = {"router": d.get("router")} if action == "router" else {"plan": d.get("plan")}
            bc = services.bulk_apply(action, {"customers": ids}, params, d.get("reason", ""), request.user)
            return response.Response({"affected": bc.affected, "skipped": getattr(bc, "skipped", 0), "id": bc.id})
        raise ValidationError("Choose what to do.")


class FibreCareView(views.APIView):
    """/ops/fibre-care/<tool>/ — settings, boxes filling up, weak TR-069 signal, likely fibre cuts, run the checks now."""

    def get(self, request, tool):
        from . import fibre_care as fc

        need(request.user, "network.view")
        if tool == "settings":
            return response.Response(fc.settings_get())
        if tool == "boxes":
            return response.Response({"rows": fc.box_usage(), "limit": fc.settings_get()["box_free_ports"]})
        if tool == "weak":
            return response.Response({"rows": fc.weak_routers()})
        if tool == "cuts":
            return response.Response({"rows": fc.cuts_now()})
        raise ValidationError("Unknown tool.")

    def post(self, request, tool):
        from . import fibre_care as fc

        need(request.user, "network.manage")
        if tool == "settings":
            if "welcome_setup" in request.data and not services.is_owner(request.user):
                raise PermissionDenied("Only the owner can switch on automatic router set-up.")
            return response.Response(fc.settings_save(request.data, request.user))
        if tool == "check":
            return response.Response(fc.run())
        raise ValidationError("Unknown tool.")


class MyWifiView(views.APIView):
    """/ops/my-wifi/ — a customer sees their home router and changes its Wi-Fi name/password themselves."""

    def _customer(self, request):
        c = getattr(request.user, "customer", None)
        if not c:
            raise PermissionDenied("This is for customers with a home router.")
        return c

    def get(self, request):
        from . import fibre_care as fc

        c = self._customer(request)
        rows = [{"id": d.id, "ssid": d.ssid, "model": " ".join(x for x in (d.manufacturer, d.model) if x),
                 "online": bool(d.online) and not _quiet("tr069", d.last_inform_at), "last_inform_at": d.last_inform_at,
                 "sample": d.is_demo,
                 "last_change": next(({"at": p.get("at"), "state": p.get("state")} for p in reversed(d.pending or [])
                                      if p.get("kind") == "wifi"), None)} for d in fc.my_routers(c)]
        return response.Response({"enabled": fc.settings_get()["self_wifi"], "routers": rows})

    def post(self, request):
        from . import acs, fibre_care as fc

        self._customer(request)
        try:
            d, state = fc.my_wifi_change(request.user, request.data.get("router"), request.data)
        except acs.AcsError as exc:
            raise ValidationError({"detail": str(exc)})
        msg = {"done": "Done — your router has the new Wi-Fi details. Reconnect your phones with the new name/password.",
               "queued": "Saved — your router will take the new Wi-Fi details as soon as it's back online.",
               "sample": "Saved (demo router — nothing was sent)."}[state]
        return response.Response({"state": state, "detail": msg, "ssid": d.ssid})


class ScheduledBulkSerializer(S(__import__("apps.ops.models", fromlist=["ScheduledBulkChange"]).ScheduledBulkChange)):
    by_name = serializers.CharField(source="by", default="", read_only=True)
    kind_label = serializers.SerializerMethodField()

    def get_kind_label(self, o) -> str:
        from .models import BulkChange as BC

        return dict(BC.KIND_CHOICES).get(o.kind, o.kind)


class ScheduledBulkChangeViewSet(NetPilotViewSet):
    """Bulk changes waiting to run later; Cancel before they run."""

    from .models import ScheduledBulkChange as _SB

    queryset = _SB.objects.select_related("by", "bulk")
    serializer_class = ScheduledBulkSerializer
    module = "subscriptions"
    filterset_fields = ["status", "kind"]
    http_method_names = ["get", "post", "head", "options"]

    def create(self, request, *args, **kwargs):
        raise ValidationError("Schedule a change from its Bulk actions page.")

    @decorators.action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        from . import bulk_more

        bulk_more.cancel(self.get_object(), request.user)
        return response.Response({"cancelled": True})


class MakeGoodView(views.APIView):
    """/ops/bulk/makegood/ — GET: recent outages; POST {incident, days, preview|reason, notify}."""

    def get(self, request):
        from apps.network.models import NetworkIncident

        need(request.user, "subscriptions.manage")
        since = timezone.now() - timedelta(days=30)
        rows = [{"id": i.pk, "reference": i.reference, "title": i.title, "status": i.status, "started_at": i.started_at,
                 "resolved_at": i.resolved_at, "credited": i.service_credit_applied}
                for i in NetworkIncident.objects.filter(is_planned=False, started_at__gte=since).order_by("-started_at")[:50]]
        return response.Response({"results": rows})

    def post(self, request):
        from apps.network.models import NetworkIncident

        from . import bulk_more

        need(request.user, "subscriptions.manage")
        inc = get_object_or_404(NetworkIncident, pk=request.data.get("incident") or 0)
        if request.data.get("preview"):
            return response.Response(bulk_more.makegood_preview(inc, request.data.get("days")))
        bc = bulk_more.makegood_apply(inc, request.data.get("days"), request.data.get("reason", ""), request.user,
                                      notify=request.data.get("notify") in (True, "true", 1, "1", "on"))
        return response.Response({"affected": bc.affected, "notified": bc.notified, "id": bc.pk})
