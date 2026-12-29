import re

from apps.catalog.pricing import price_now
import os
import logging
import secrets
from datetime import timedelta

from django.shortcuts import get_object_or_404
from django.db.models import Count, Q
from django.db import transaction
from django.utils import timezone
from rest_framework import decorators, permissions, response, throttling, views
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.validators import normalize_ke_phone, validate_ke_phone
from apps.core.api import NetPilotViewSet
from apps.core.audit import audit
from apps.core.middleware import client_ip
from apps.core.numbers import to_int
from apps.core.reports import export

from . import services
from .models import (
    HotspotGuest,
    HotspotLocation,
    HotspotPurchase,
    HotspotSession,
    Voucher,
    VoucherBatch,
)
from .serializers import (
    HotspotLocationSerializer,
    HotspotSessionSerializer,
    NearbySerializer,
    PortalLocationSerializer,
    VoucherBatchSerializer,
    VoucherSerializer,
)

logger = logging.getLogger(__name__)


class PortalThrottle(throttling.SimpleRateThrottle):
    """Wi-Fi sign-in page limits, counted per device rather than per internet address.

    Every customer at a venue reaches NetPilot through the venue's one Starlink address, so a plain per-address limit
    let two or three people buying at the same time lock everyone else at that venue out ("Request was throttled").
    Each phone (its MAC, or its sign-in/purchase token) gets its own 20 a minute; the whole venue address still has a
    ceiling of 6,000 a minute so nobody can flood the page. OTP texts keep their own per-phone limit (issue_otp)."""

    scope = "portal"
    rate = "20/min"
    # Venue-wide flood guard only, set far above what a crowded market's real customers use (each purchase is about
    # 10 requests, so 6,000 a minute is several hundred people buying in the same minute).
    venue_rate = os.environ.get("NETPILOT_PORTAL_VENUE_RATE", "6000/min")

    def _device(self, request):
        data = getattr(request, "data", None) or {}
        q = request.query_params
        for key in ("mac", "guest_token", "token"):
            try:
                v = str(data.get(key) or q.get(key) or "").strip()
            except AttributeError:
                v = str(q.get(key) or "").strip()
            if v:
                return f"{key}:{v.upper()[:64]}"
        return ""

    def get_cache_key(self, request, view):
        ident = self.get_ident(request)
        device = self._device(request)
        return self.cache_format % {"scope": self.scope, "ident": f"{ident}|{device}"}

    def allow_request(self, request, view):
        if not super().allow_request(request, view):
            return False
        # The venue-wide ceiling, kept in its own counter.
        venue = throttling.SimpleRateThrottle.__new__(throttling.SimpleRateThrottle)
        venue.rate = self.venue_rate
        venue.num_requests, venue.duration = self.parse_rate(self.venue_rate)
        venue.timer = self.timer
        venue.cache = self.cache
        venue.key = self.cache_format % {"scope": "portal_venue", "ident": self.get_ident(request)}
        venue.history = venue.cache.get(venue.key, [])
        venue.now = venue.timer()
        while venue.history and venue.history[-1] <= venue.now - venue.duration:
            venue.history.pop()
        if len(venue.history) >= venue.num_requests:
            self.wait = lambda: venue.duration - (venue.now - venue.history[-1])
            return False
        venue.history.insert(0, venue.now)
        venue.cache.set(venue.key, venue.history, venue.duration)
        return True


class HotspotLocationViewSet(NetPilotViewSet):
    queryset = HotspotLocation.objects.select_related("partner", "router").prefetch_related("packages")
    serializer_class = HotspotLocationSerializer
    module = "hotspot"
    public_actions = {"nearby"}
    filterset_fields = ["status", "venue_type", "partner"]
    search_fields = ["name", "address"]

    def staff_queryset(self, qs, user):
        return qs

    def is_staff_reader(self, user):
        # Finance filters hotspot revenue and payments by location, so it can read the list of locations.
        # Network staff need it to tell hotspot routers from home routers (Disable hotspot server).
        return super().is_staff_reader(user) or (user.is_authenticated and (user.has_code("finance.view") or user.has_code("network.view")))

    def get_queryset(self):
        u = self.request.user
        if u.is_authenticated and not u.has_code("hotspot.view") and u.has_code("hotspot.partner"):
            return HotspotLocation.objects.filter(partner__user=u)
        return super().get_queryset()

    def is_allowed(self, action, user):
        if action in ("list", "retrieve", "stats") and user.has_code("hotspot.partner"):
            return True
        return super().is_allowed(action, user)

    def is_allowed_object(self, action, user, obj):
        if user.has_code("hotspot.view"):
            return super().is_allowed_object(action, user, obj)
        return action in ("retrieve", "stats") and obj.partner and obj.partner.user_id == user.pk

    @decorators.action(detail=False, methods=["get"], permission_classes=[permissions.AllowAny])
    def nearby(self, request):
        from apps.coverage.services import haversine_km

        lat, lng = request.query_params.get("lat"), request.query_params.get("lng")
        qs = HotspotLocation.objects.filter(is_public=True).exclude(latitude=None)
        rows = NearbySerializer(qs, many=True).data
        if lat and lng:
            for r in rows:
                r["distance_km"] = round(haversine_km(lat, lng, r["latitude"], r["longitude"]), 2)
            rows.sort(key=lambda r: r["distance_km"])
        return response.Response(rows[:50])

    @decorators.action(detail=True, methods=["get"])
    def stats(self, request, pk=None):
        from django.db.models import Count, Sum

        loc = self.get_object()
        since = timezone.now() - timedelta(days=to_int(request.query_params.get("days"), 30))
        purchases = loc.purchases.filter(status="paid", created_at__gte=since)
        from apps.payments.income import can_see

        # A venue partner sees their own venue's income; staff need access to financial reports.
        own = bool(loc.partner and loc.partner.user_id == request.user.pk)
        see = own or can_see(request.user)
        return response.Response({
            "active_sessions": loc.sessions.filter(status="active").count(),
            "sessions": loc.sessions.filter(started_at__gte=since).count(),
            **({"revenue": purchases.aggregate(s=Sum("amount"))["s"] or 0} if see else {}),
            "purchases": purchases.count(),
            "by_package": list(purchases.values("product__name").annotate(n=Count("id"), **({"total": Sum("amount")} if see else {}))),
            "data_gb": round(sum(loc.sessions.filter(started_at__gte=since).values_list("bytes_in", flat=True)) / 1e9, 2),
        })

    @decorators.action(detail=True, methods=["get"])
    def active_sessions(self, request, pk=None):
        loc = self.get_object()
        live = []
        if loc.router:
            from apps.network import mikrotik

            try:
                live = mikrotik.call(loc.router, "active_hotspot")
            except Exception as exc:  # noqa: BLE001
                live = [{"error": str(exc)}]
        return response.Response({"sessions": HotspotSessionSerializer(loc.sessions.filter(status="active"), many=True).data,
                                  "router_active": live})


class VoucherBatchViewSet(NetPilotViewSet):
    # Codes left / used per batch are counted in the same query, so the list stays fast with many batches.
    queryset = VoucherBatch.objects.select_related("product", "location", "created_by").annotate(
        n_left=Count("vouchers", filter=Q(vouchers__first_used_at__isnull=True, vouchers__status__in=("available", "sold"))),
        n_used=Count("vouchers", filter=Q(vouchers__first_used_at__isnull=False)))
    serializer_class = VoucherBatchSerializer
    module = "hotspot"
    filterset_fields = ["location", "product"]

    def is_staff_reader(self, user):
        # Finance releases batches, so it can see them (not the codes).
        return super().is_staff_reader(user) or (user.is_authenticated and user.has_code("finance.vouchers"))

    def is_allowed(self, action, user):
        if action == "release":
            return user.has_code("finance.vouchers")
        if action == "export" and not user.has_code("hotspot.view"):
            return False
        return super().is_allowed(action, user)

    def is_allowed_object(self, action, user, obj):
        if action == "release":
            return user.has_code("finance.vouchers")
        if action == "export" and not user.has_code("hotspot.view"):
            return False
        return super().is_allowed_object(action, user, obj)

    def create(self, request, *args, **kwargs):
        self.require("hotspot.manage")
        from apps.catalog.models import Product

        product = get_object_or_404(Product, pk=request.data.get("product"))
        loc = HotspotLocation.objects.filter(pk=request.data.get("location")).first()
        batch = services.generate_batch(product, to_int(request.data.get("quantity"), 0), request.user, loc,
                                        to_int(request.data.get("valid_days"), 90), request.data.get("name", ""),
                                        prefix=request.data.get("prefix", ""), length=to_int(request.data.get("length"), 8),
                                        code_format=request.data.get("code_format") or "upper")
        return response.Response(VoucherBatchSerializer(batch).data, status=201)

    @decorators.action(detail=True, methods=["post"])
    def release(self, request, pk=None):
        b = services.release_batch(self.get_object(), request.user)
        return response.Response(VoucherBatchSerializer(b).data)

    @decorators.action(detail=True, methods=["get"])
    def export(self, request, pk=None):
        b = self.get_object()
        return export(request, f"vouchers-{b.pk}", f"Vouchers — {b.name}", ["Code", "Password", "Package", "Valid until", "Status"],
                      ((v.code, v.password, b.product.name,
                        timezone.localtime(v.valid_until).strftime("%Y-%m-%d %H:%M") if v.valid_until else "", v.get_status_display())
                       for v in b.vouchers.all()))


class VoucherViewSet(NetPilotViewSet):
    queryset = Voucher.objects.select_related("product", "location")
    serializer_class = VoucherSerializer
    module = "hotspot"
    owner_field = "user"
    http_method_names = ["get", "post"]
    filterset_fields = ["status", "batch", "location", "product"]
    search_fields = ["code", "phone"]

    def create(self, request, *args, **kwargs):
        raise ValidationError("Use voucher batches.")

    def filter_queryset(self, qs):
        qs = super().filter_queryset(qs)
        used = self.request.query_params.get("used")
        if used == "1":  # used = someone signed in with it
            qs = qs.filter(first_used_at__isnull=False).order_by("-first_used_at")
        elif used == "0":  # unused = printed/issued codes nobody has used yet
            qs = qs.filter(first_used_at__isnull=True, status="available", batch__isnull=False)
        if self.request.query_params.get("router"):
            qs = qs.filter(location__router=self.request.query_params["router"])
        return qs

    @decorators.action(detail=True, methods=["post"])
    def revoke(self, request, pk=None):
        self.require("hotspot.manage")
        v = self.get_object()
        v.status = "revoked"
        v.save(update_fields=["status"])
        HotspotSession.objects.filter(voucher=v, status="active").update(status="terminated", ended_at=timezone.now(),
                                                                        end_reason="revoked", ended_by=request.user)
        from .services import cut_off

        routers = {loc.router for loc in HotspotLocation.objects.filter(Q(sessions__voucher=v) | Q(pk=v.location_id)).distinct() if loc.router}
        pending = []
        for router in routers:  # removes the login from the router and RADIUS, and signs out every device
            try:
                cut_off(v, router)
            except Exception as exc:  # noqa: BLE001 — discovery kicks it if it's seen online later
                pending.append(str(router))
                logger.warning("Revoke %s: router %s unreachable (%s)", v.code, router, exc)
        audit("hotspot.voucher_revoked", target=v, metadata={"routers_pending": pending})
        return response.Response(VoucherSerializer(v).data)


class HotspotSessionViewSet(NetPilotViewSet):
    queryset = HotspotSession.objects.select_related("location", "voucher")
    serializer_class = HotspotSessionSerializer
    module = "hotspot"
    owner_field = "voucher__user"
    http_method_names = ["get"]
    filterset_fields = ["status", "location"]


# ------------------------------------------------------------------ captive portal (public)
class PortalView(views.APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request, slug):
        loc = get_object_or_404(HotspotLocation.objects.prefetch_related("packages__internet"), slug=slug)
        data = PortalLocationSerializer(loc).data
        data["privacy_notice"] = ("NetPilot collects your phone number and device MAC address to provide Wi-Fi access, prevent "
                                  "abuse and meet legal obligations. Connection logs are retained per our data retention policy.")
        return response.Response(data)


class PortalOTPView(views.APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [PortalThrottle]

    def post(self, request):
        phone = request.data.get("phone", "")
        try:
            validate_ke_phone(phone)
        except Exception:
            raise ValidationError({"phone": "Enter a valid phone number."})
        if not request.data.get("accept_terms"):
            raise ValidationError({"accept_terms": "You must accept the terms and privacy notice."})
        phone = normalize_ke_phone(phone)
        from apps.ops.services import refuse_if_blocked

        refuse_if_blocked(phone)
        # SMS codes are no longer used (each one cost the ISP an SMS, and anyone could request them): buying is
        # confirmed by the M-Pesa PIN, and later visits by the M-Pesa code from Safaricom's payment SMS.
        raise ValidationError("Enter the M-Pesa code from your payment SMS instead.")


class PortalVerifyView(views.APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [PortalThrottle]

    def post(self, request):
        try:
            validate_ke_phone(request.data.get("phone", ""))
        except Exception:
            raise ValidationError({"phone": "Enter a valid phone number."})
        phone = normalize_ke_phone(request.data.get("phone", ""))
        receipt = re.sub(r"[^A-Za-z0-9]", "", str(request.data.get("receipt") or request.data.get("code") or "")).upper()
        if not _paid_with(phone, receipt):
            raise ValidationError({"receipt": "We couldn't find a Wi-Fi payment from this number with that M-Pesa code. "
                                              "Check the code in the M-Pesa SMS (e.g. SLK4ABC123)."})
        guest = HotspotGuest.objects.create(phone=phone, verified_at=timezone.now(), accepted_terms_at=timezone.now(),
                                            marketing_consent=bool(request.data.get("marketing_consent")),
                                            token=secrets.token_urlsafe(32),
                                            last_location=HotspotLocation.objects.filter(slug=request.data.get("location")).first())
        return response.Response({"guest_token": guest.token})


def _paid_with(phone, receipt):
    """Proof a phone is the customer's without sending an SMS: a successful Wi-Fi M-Pesa payment from it in the last
    60 days, named by the receipt code in Safaricom's payment SMS (only the payer has it)."""
    if not phone or len(receipt) < 8:
        return False
    from apps.payments.models import Payment

    return Payment.objects.filter(mpesa_receipt__iexact=receipt, status="completed",
                                  created_at__gte=timezone.now() - timedelta(days=60)).filter(
        Q(phone=phone) | Q(payer_phone=phone)).exists()


def guest_for_payer(phone, location=None):
    """A sign-in for a phone that has just paid with its M-Pesa PIN (that proves the number, no SMS needed)."""
    return HotspotGuest.objects.create(phone=phone, verified_at=timezone.now(), accepted_terms_at=timezone.now(),
                                       token=secrets.token_urlsafe(32), last_location=location)


def _buyer_phone(request):
    """The phone an M-Pesa prompt goes to. No SMS code: the prompt itself can only be completed with the owner's PIN.
    Terms must be accepted; prompts to one number are limited (see PortalPurchaseView) so nobody can pester a stranger."""
    token = str(request.data.get("guest_token") or "")
    guest = HotspotGuest.objects.filter(token=token, verified_at__gte=timezone.now() - timedelta(hours=24)).first() if token else None
    raw = request.data.get("phone", "") or (guest.phone if guest else "")
    try:
        validate_ke_phone(raw)
    except Exception:
        raise ValidationError({"phone": "Enter a valid phone number, e.g. 0712345678."})
    phone = normalize_ke_phone(raw)
    if not (guest and guest.phone == phone) and not request.data.get("accept_terms"):
        raise ValidationError({"accept_terms": "You must accept the terms of use to continue."})
    return phone


def _verified_guest(request, phone=None):
    """The guest must have proved the phone number (paid with its M-Pesa PIN, or gave a receipt code) in the last 24 hours."""
    token = str(request.data.get("guest_token") or "")
    guest = HotspotGuest.objects.filter(token=token, verified_at__gte=timezone.now() - timedelta(hours=24)).first() if token else None
    if not guest or (phone and guest.phone != phone):
        raise PermissionDenied("Enter your phone number and the M-Pesa code from your payment SMS first.")
    return guest


def _purchase_for(request, pk):
    """A purchase can only be read or simulated with its own secret (or by signed-in staff)."""
    p = get_object_or_404(HotspotPurchase, pk=pk)
    token = str(request.query_params.get("token") or request.data.get("token") or "")
    staff = request.user.is_authenticated and request.user.has_code("hotspot.view")
    if not staff and not (p.access_token and token and secrets.compare_digest(token, p.access_token)):
        raise PermissionDenied()
    return p


class PortalPurchaseView(views.APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [PortalThrottle]

    def post(self, request):
        loc = get_object_or_404(HotspotLocation, slug=request.data.get("location"))
        product = loc.packages.filter(pk=request.data.get("package"), is_active=True).first()
        if not product:
            raise ValidationError({"package": "Package not available at this location."})
        phone = _buyer_phone(request)
        from apps.ops.services import package_visible, refuse_if_blocked

        refuse_if_blocked(phone, request.data.get("mac"))
        from apps.catalog.plans_api import settings_get

        if (product.device_pass and settings_get()["tv_hide_main"]) or not package_visible(product) or not product.self_purchase:
            raise ValidationError({"package": "This package isn't on sale right now."})
        tv_mac = ""
        if request.data.get("tv_mac"):
            from apps.ops.models import DeviceBinding
            from apps.ops.services import _norm_mac

            if not product.tv_combo or not loc.allow_device_pass:
                raise ValidationError({"tv_mac": "This package can't include a TV."})
            tv_mac = _norm_mac(request.data.get("tv_mac"))
            if not tv_mac:
                raise ValidationError({"tv_mac": "Enter the TV's MAC address (TV: Settings → Network → About)."})
            refuse_if_blocked(phone, tv_mac)
            if DeviceBinding.objects.filter(mac_address=tv_mac, status="active", expires_at__gt=timezone.now()).exists():
                raise ValidationError({"tv_mac": "This TV already has a pass running."})
        # Prompts to one number are limited, so nobody can pester a stranger with M-Pesa requests.
        recent = HotspotPurchase.objects.filter(phone=phone, created_at__gte=timezone.now() - timedelta(minutes=10))
        if recent.filter(status="pending").count() >= 2 or recent.count() >= 5 or \
                HotspotPurchase.objects.filter(phone=phone, created_at__gte=timezone.now() - timedelta(days=1)).count() >= 30:
            raise ValidationError("Too many payment attempts for this number. Wait a few minutes and try again.")
        user = request.user if request.user.is_authenticated else None
        purchase = HotspotPurchase.objects.create(location=loc, product=product, phone=phone,
                                                  mac_address=request.data.get("mac", "")[:17], ip_address=client_ip(request),
                                                  user=user, amount=price_now(product), access_token=secrets.token_urlsafe(32),
                                                  tv_mac=tv_mac)
        from apps.payments.services import initiate_payment

        customer = getattr(user, "customer", None) if user else None
        pay = initiate_payment(customer=customer, purpose="hotspot", amount=purchase.amount, product=product, phone=phone,
                               hotspot_purchase=purchase, description="NetPilot WiFi")
        return response.Response({"purchase_id": purchase.id, "token": purchase.access_token, "payment_id": pay.id,
                                  "payment_status": pay.status, "demo": pay.is_demo, "environment": pay.environment,
                                  "message": pay.result_description},
                                 status=201)


class PortalPurchaseStatusView(views.APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [PortalThrottle]

    def get(self, request, pk):
        p = _purchase_for(request, pk)
        pay = p.payments.order_by("-created_at").first()
        if pay and pay.status in ("processing", "pending"):
            # The guest is waiting at the venue: ask Safaricom directly rather than wait for its message.
            from apps.payments.services import check_pending_now

            if check_pending_now(pay) == "completed":
                p.refresh_from_db()
            pay.refresh_from_db()
        data = {"status": p.status, "payment_status": pay.status if pay else None, "demo": bool(pay and pay.is_demo)}
        if pay and pay.status in ("failed", "cancelled", "timeout"):
            data["reason"] = pay.result_description  # e.g. "Wrong M-Pesa PIN entered." — shown to the guest at once
        if p.status == "paid" and p.voucher:
            data["voucher"] = {"code": p.voucher.code, "password": p.voucher.password}
            # Paying with the M-Pesa PIN proved the number: this device can use Reconnect / Move my plan without SMS.
            # One sign-in per payment, reused on every check (the page asks every few seconds).
            g = HotspotGuest.objects.filter(phone=p.phone, last_location=p.location, verified_at__gte=p.updated_at - timedelta(minutes=1)
                                            ).order_by("-verified_at").first() or guest_for_payer(p.phone, p.location)
            data["guest_token"] = g.token
            data["phone"] = p.phone
        return response.Response(data)


class PortalPurchaseSimulateView(views.APIView):
    """Demo mode only: lets a guest complete the simulated STK prompt from the captive portal."""

    permission_classes = [permissions.AllowAny]
    throttle_classes = [PortalThrottle]

    def post(self, request, pk):
        p = _purchase_for(request, pk)
        pay = p.payments.order_by("-created_at").first()
        if not pay or not pay.is_demo:
            raise PermissionDenied("Simulation is only available for demo-mode payments.")
        from apps.payments.services import simulate_demo_callback

        simulate_demo_callback(pay, success=request.data.get("success", True) is not False)
        p.refresh_from_db()
        return response.Response({"status": p.status})


class PortalLoginView(views.APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [PortalThrottle]

    def post(self, request):
        loc = get_object_or_404(HotspotLocation, slug=request.data.get("location"))
        from apps.ops.services import refuse_if_blocked

        refuse_if_blocked(None, request.data.get("mac"))
        mac, ip = request.data.get("mac", "")[:17], client_ip(request)
        code = str(request.data.get("code", "")).strip()
        if code and not Voucher.objects.filter(code__iexact=code).exists():
            # An M-Pesa transaction code (from the payment SMS) finds the code that payment bought at this hotspot.
            from apps.payments.models import Payment

            pay = (Payment.objects.filter(mpesa_receipt__iexact=code, status="completed", hotspot_purchase__location=loc,
                                          hotspot_purchase__voucher__isnull=False)
                   .select_related("hotspot_purchase__voucher").first())
            if pay:
                code = pay.hotspot_purchase.voucher.code
        try:
            return response.Response(services.voucher_login(code, loc, mac, ip))
        except services.WrongCode:
            services.record_wrong_code(loc, mac, ip)  # outside the sign-in transaction, so it's kept
            raise
        except services.TooManyDevices as exc:
            from .insights import note_extra_device

            note_extra_device(exc.voucher, mac=exc.mac, where=loc.name)  # kept: repeated tries flag a shared code
            raise


class PortalFreeAccessView(views.APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [PortalThrottle]

    def post(self, request):
        with transaction.atomic():
            return self._grant(request)

    def _grant(self, request):
        loc = get_object_or_404(HotspotLocation, slug=request.data.get("location"))
        # Locked: two taps (or two scripted requests) at the same moment can't both get the day's free time.
        guest = HotspotGuest.objects.select_for_update().filter(token=str(request.data.get("guest_token") or "") or None,
                                                                verified_at__gte=timezone.now() - timedelta(hours=24)).first()
        from .models import HotspotTrial

        trial = HotspotTrial.objects.filter(router_id=loc.router_id, is_enabled=True).select_related("plan").first() if loc.router_id else None
        minutes = trial.uptime_limit_minutes if trial else loc.free_minutes
        if not minutes:
            raise ValidationError("Free access is not offered here.")
        if not guest:
            if not (request.data.get("mac") or "").strip():
                raise ValidationError("Connect to the Wi-Fi first, then open this page again.")
            guest = HotspotGuest(phone=_buyer_phone(request))  # no SMS: limited per device as well as per number
        from apps.ops.services import refuse_if_blocked

        refuse_if_blocked(guest.phone, request.data.get("mac"))
        today = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
        if trial:  # a trial comes back after its reset period (counted per phone and per device)
            today = timezone.now() - timedelta(days=max(1, trial.reset_days))
        mac = (request.data.get("mac", "") or "")[:17]
        used = HotspotSession.objects.filter(location=loc, is_free_access=True, started_at__gte=today)
        # Once a day per phone number AND per device, so switching SIM cards doesn't give endless free time.
        if used.filter(phone=guest.phone).exists() or (mac and used.filter(mac_address__iexact=mac).exists()):
            raise ValidationError("Free access already used today. Choose a package to continue.")
        from apps.catalog.models import Product

        product = (trial.plan if trial else None) or loc.packages.order_by("price").first() or Product.objects.filter(category="hotspot").order_by("price").first()
        v = Voucher.objects.create(code=Voucher.new_code(), password=Voucher.new_code()[:6], product=product, location=loc,
                                   status="sold", phone=guest.phone)
        now = timezone.now()
        v.first_used_at, v.expires_at, v.status = now, now + timedelta(minutes=minutes), "active"
        v.save()
        # Router gets the free minutes (not the package time), for this one device only.
        services.provision_voucher(v, loc, seconds=minutes * 60, devices=1)
        HotspotSession.objects.create(voucher=v, location=loc, phone=guest.phone, mac_address=mac,
                                      ip_address=client_ip(request), started_at=now, expires_at=v.expires_at, is_free_access=True)
        return response.Response({"username": v.code, "password": v.password, "expires_at": v.expires_at,
                                  "login_url": loc.login_url})


def _plans_for(phone, location):
    """Codes this phone bought that still have time on them (unused ones included)."""
    now = timezone.now()
    return (Voucher.objects.filter(phone=phone, status__in=["sold", "active"])
            .filter(Q(location__isnull=True) | Q(location=location))
            .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
            .exclude(valid_until__lt=now, first_used_at__isnull=True)
            .select_related("product").order_by("-created_at")[:10])


class PortalMeView(views.APIView):
    """Everything the Reconnect, Move my plan, My TVs and Loyalty tabs show — only for a phone confirmed by SMS."""

    permission_classes = [permissions.AllowAny]
    throttle_classes = [PortalThrottle]

    def post(self, request):
        from apps.ops.models import DeviceBinding, LoyaltyAccount

        loc = get_object_or_404(HotspotLocation, slug=request.data.get("location"))
        guest = _verified_guest(request)
        now = timezone.now()
        plans = [{"id": v.id, "name": v.product.name, "status": "running" if v.first_used_at else "not started",
                  "expires_at": v.expires_at,
                  "remaining_seconds": max(0, int((v.expires_at - now).total_seconds())) if v.expires_at else None}
                 for v in _plans_for(guest.phone, loc)]
        tvs = [{"id": b.id, "name": b.name or "My TV", "mac": b.mac_address, "status": b.status, "expires_at": b.expires_at,
                "plan": b.product.name}
               for b in DeviceBinding.objects.filter(phone=guest.phone, location=loc).exclude(status__in=["pending", "removed"])
               .select_related("product").order_by("-created_at")[:10]]
        acct = LoyaltyAccount.objects.filter(phone=guest.phone).first()
        return response.Response({"phone": guest.phone, "plans": plans, "tvs": tvs,
                                  "loyalty": {"points": acct.points if acct else 0,
                                              "rewards_issued": acct.rewards_issued if acct else 0}})


class PortalUsePlanView(views.APIView):
    """Reconnect: sign this device in again with a plan the phone already paid for.
    move=true ("Move my plan here"): if the plan's device limit is full, the other device is signed out first."""

    permission_classes = [permissions.AllowAny]
    throttle_classes = [PortalThrottle]

    def post(self, request):
        with transaction.atomic():
            return self._use(request)

    def _use(self, request):
        loc = get_object_or_404(HotspotLocation, slug=request.data.get("location"))
        guest = _verified_guest(request)
        mac = (request.data.get("mac") or "")[:17]
        from apps.ops.services import refuse_if_blocked

        refuse_if_blocked(guest.phone, mac)
        plans = list(_plans_for(guest.phone, loc))
        want = to_int(request.data.get("plan"), None)
        v = next((p for p in plans if p.id == want), None) if want else (plans[0] if plans else None)
        if not v:
            raise ValidationError({"plan": "No active plan was found for this phone number. Choose a package to buy one."})
        if request.data.get("move"):
            if not mac:
                raise ValidationError({"mac": "We can't see this device on the Wi-Fi yet. Turn Wi-Fi off and on, then open this page again."})
            others = HotspotSession.objects.filter(voucher=v, status="active").exclude(mac_address__iexact=mac)
            pkg = getattr(v.product, "internet", None)
            limit = 1 if services.is_free_code(v) else (pkg.max_devices if pkg and pkg.max_devices else loc.max_devices_per_voucher)
            if others.count() >= limit:
                from apps.network import mikrotik

                for s_ in others.order_by("started_at")[: others.count() - limit + 1]:
                    router = s_.location.router if s_.location_id else None
                    if router and s_.mac_address:
                        try:
                            mikrotik.call(router, "kick_hotspot_device", s_.mac_address)
                        except Exception:  # noqa: BLE001 — the old device's router session ends on its own timeout
                            logger.info("Move plan %s: could not kick %s", v.code, s_.mac_address)
                    s_.status, s_.ended_at, s_.end_reason = "terminated", timezone.now(), "moved"
                    s_.save(update_fields=["status", "ended_at", "end_reason"])
                audit("hotspot.plan_moved", target=v, metadata={"to_mac": mac, "phone": guest.phone})
        return response.Response(services.voucher_login(v.code, loc, mac, client_ip(request), phone=guest.phone))


class MyHotspotView(views.APIView):
    """Customer view: my vouchers, active sessions and remaining time."""

    def get(self, request):
        mine = Q(user=request.user)
        if request.user.phone and request.user.phone_verified:
            # Only a confirmed phone number: anyone can type someone else's number into their profile.
            mine |= Q(phone=normalize_ke_phone(request.user.phone)) | Q(phone=request.user.phone)
        vs = Voucher.objects.filter(mine).select_related("product", "location").order_by("-created_at")[:20]
        now = timezone.now()
        return response.Response([{"code": v.code, "package": v.product.name, "status": v.status,
                                   "remaining_seconds": max(0, int((v.expires_at - now).total_seconds())) if v.expires_at else None,
                                   "location": getattr(v.location, "name", "Any")} for v in vs])


class PortalDevicePassView(views.APIView):
    """Smart TV / decoder pass: the guest pays by M-Pesa for one device (MAC) to be online without the sign-in page."""

    permission_classes = [permissions.AllowAny]
    throttle_classes = [PortalThrottle]

    def post(self, request):
        from apps.ops.models import DeviceBinding
        from apps.ops.services import _norm_mac, refuse_if_blocked
        from apps.payments.services import initiate_payment

        loc = get_object_or_404(HotspotLocation, slug=request.data.get("location"))
        if not loc.allow_device_pass:
            raise ValidationError("Device passes aren't offered here.")
        tv = loc.packages.filter(is_active=True, device_pass=True)
        product = (tv if tv.exists() else loc.packages.filter(is_active=True)).filter(pk=request.data.get("package")).first()
        if not product:
            raise ValidationError({"package": "Choose a TV / device pass."})
        from apps.ops.services import package_visible as _visible

        if not product.self_purchase or not _visible(product):
            # Same rule as buying a code: staff-only or hidden packages can't be bought here either.
            raise ValidationError({"package": "This package isn't on sale right now."})
        mac = _norm_mac(request.data.get("device_mac"))
        if not mac:
            raise ValidationError({"device_mac": "Enter the device's MAC address (TV: Settings → Network → About)."})
        phone = _buyer_phone(request)
        refuse_if_blocked(phone, mac)
        from apps.ops.models import DeviceBinding as _DB

        if _DB.objects.filter(phone=phone, created_at__gte=timezone.now() - timedelta(minutes=10)).count() >= 5:
            raise ValidationError("Too many payment attempts for this number. Wait a few minutes and try again.")
        if DeviceBinding.objects.filter(mac_address=mac, status="active", expires_at__gt=timezone.now()).exists():
            raise ValidationError({"device_mac": "This device already has a pass running."})
        b = DeviceBinding.objects.create(location=loc, mac_address=mac, name=str(request.data.get("name") or "")[:80],
                                         phone=phone, product=product, access_token=secrets.token_urlsafe(24))
        pay = initiate_payment(purpose="other", amount=price_now(product), product=product, phone=phone,
                               description=f"NetPilot device pass {mac}")
        b.payment = pay
        b.save(update_fields=["payment", "updated_at"])
        return response.Response({"id": b.id, "token": b.access_token, "payment_status": pay.status, "demo": pay.is_demo,
                                  "message": pay.result_description}, status=201)

    def get(self, request):
        from apps.ops.models import DeviceBinding

        b = get_object_or_404(DeviceBinding, pk=request.query_params.get("id"))
        if not b.access_token or not secrets.compare_digest(str(request.query_params.get("token") or ""), b.access_token):
            raise PermissionDenied()
        if b.status == "pending" and b.payment and b.payment.status in ("processing", "pending"):
            from apps.payments.services import check_pending_now

            check_pending_now(b.payment)
            b.refresh_from_db()
        return response.Response({"status": b.status, "expires_at": b.expires_at,
                                  "payment_status": b.payment.status if b.payment else None})


class VoucherStockRuleViewSet(NetPilotViewSet):
    """Automatic voucher stock rules (see apps/hotspot/stock.py)."""

    from .models import VoucherStockRule as _M

    queryset = _M.objects.select_related("product", "location")
    module = "hotspot"
    view_code = "hotspot.view"
    manage_code = "hotspot.manage"

    def get_serializer_class(self):
        from rest_framework import serializers as drf

        from .models import VoucherStockRule

        class Ser(drf.ModelSerializer):
            product_name = drf.CharField(source="product.name", read_only=True)
            location_name = drf.SerializerMethodField()

            class Meta:
                model = VoucherStockRule
                fields = "__all__"
                read_only_fields = ("created_by", "last_run_at", "last_result")
                validators = []  # the one-rule-per-package-and-place check is below, in plain words

            def get_location_name(self, o):
                return o.location.name if o.location_id else "Any location"

            def validate(self, d):
                from .models import Voucher

                product = d.get("product") or getattr(self.instance, "product", None)
                if product is not None and product.category != "hotspot":
                    raise ValidationError({"product": "Choose a Wi-Fi (hotspot) package."})
                fmt = d.get("code_format") or getattr(self.instance, "code_format", "upper")
                length = d.get("length") or getattr(self.instance, "length", 10)
                if length < Voucher.MIN_LENGTH.get(fmt, 8):
                    raise ValidationError({"length": f"{dict(VoucherStockRule.FORMATS)[fmt]} codes need at least {Voucher.MIN_LENGTH[fmt]} characters so they can't be guessed."})
                if length + len(d.get("prefix") or getattr(self.instance, "prefix", "") or "") > 16:
                    raise ValidationError({"length": "Prefix + code can be at most 16 characters."})
                lo = d.get("min_stock", getattr(self.instance, "min_stock", 20))
                hi = d.get("max_stock", getattr(self.instance, "max_stock", 500))
                if hi < lo or hi > 5000:
                    raise ValidationError({"max_stock": "Maximum must be at least the minimum (and at most 5000)."})
                location = d["location"] if "location" in d else getattr(self.instance, "location", None)
                same = VoucherStockRule.objects.filter(product=product, location=location)
                if self.instance:
                    same = same.exclude(pk=self.instance.pk)
                if product is not None and same.exists():
                    raise ValidationError({"product": f"There's already a stock rule for {product.name} at "
                                                      f"{location.name if location else 'any location'}. Edit that one instead."})
                user = self.context["request"].user
                was = getattr(self.instance, "auto_release", False)
                if d.get("auto_release", was) and not was and getattr(user, "role", "") not in ("super_admin", "isp_owner"):
                    raise ValidationError({"auto_release": "Only the owner can let refills work without finance releasing them."})
                return d

        return Ser

    def perform_create(self, serializer):
        rule = self._save_safely(serializer, created_by=self.request.user)
        audit("hotspot.voucher_stock_rule", target=rule, metadata={"auto_release": rule.auto_release})
        return rule

    @decorators.action(detail=True, methods=["get"])
    def preview(self, request, pk=None):
        from . import stock

        return response.Response(stock.forecast(self.get_object()))

    @decorators.action(detail=True, methods=["post"])
    def run(self, request, pk=None):
        self.require("hotspot.manage")
        from . import stock

        return response.Response(stock.run_rule(self.get_object()))


# ------------------------------------------------------------------------------------------------ voucher insights
class VoucherReportView(views.APIView):
    """GET the daily voucher report (?date=YYYY-MM-DD, default yesterday); POST send it to me now.
    settings: GET / PUT whether it goes out every morning, and on which channels."""

    def _need(self, user, *codes):
        if not any(user.has_code(c) for c in codes):
            raise PermissionDenied("You don't have access to voucher reports.")

    def get(self, request, part=""):
        from . import insights

        if part == "settings":
            self._need(request.user, "hotspot.view", "finance.view")
            return response.Response(insights.settings_get())
        self._need(request.user, "hotspot.view", "finance.view")
        raw = request.query_params.get("date")
        try:
            day = timezone.datetime.fromisoformat(raw).date() if raw else None
        except ValueError:
            raise ValidationError({"date": "Use a date like 2026-12-21."})
        if day and day > timezone.localdate():
            raise ValidationError({"date": "That day hasn't happened yet."})
        r = insights.daily_report(day)
        from apps.payments.income import can_see

        if not can_see(request.user):
            return response.Response({**insights.without_money(r), "money_visible": False})
        return response.Response({**r, "text": insights.report_text(r), "money_visible": True})

    def post(self, request, part=""):
        from . import insights

        if part == "settings":
            self._need(request.user, "permissions.manage", "hotspot.manage")
            return response.Response(insights.settings_set(request.data, request.user))
        self._need(request.user, "finance.view")  # the message contains the day's income
        raw = request.data.get("date")
        try:
            day = timezone.datetime.fromisoformat(raw).date() if raw else None
        except ValueError:
            raise ValidationError({"date": "Use a date like 2026-12-21."})
        insights.send_daily(force=True, day=day, to=request.user)
        return response.Response({"sent": True, "channels": insights.settings_get()["channels"]})


class SharedCodesView(views.APIView):
    def get(self, request):
        from . import insights

        if not request.user.has_code("hotspot.view"):
            raise PermissionDenied()
        return response.Response({"results": insights.shared_codes(to_int(request.query_params.get("days"), 7))})
