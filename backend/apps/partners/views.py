from django.conf import settings
from django.db import transaction
from django.db.models import Count, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework import decorators, permissions, response, views
from rest_framework.exceptions import ValidationError

from apps.core.api import NetPilotViewSet
from apps.core.audit import audit
from apps.core.reports import export

from .models import Commission, Partner, ResellerTier, Settlement, TrainingMaterial
from .serializers import (CommissionSerializer, PartnerSelfSerializer, PartnerSerializer, ResellerTierSerializer,
                          SettlementSerializer, TrainingMaterialSerializer)
from .services import build_settlement


class PartnerViewSet(NetPilotViewSet):
    queryset = Partner.objects.select_related("user", "tier")
    module = "partners"
    owner_field = "user"
    owner_actions = {"list", "retrieve", "partial_update", "dashboard", "refer", "my_leads"}
    public_actions = {"apply"}
    filterset_fields = ["partner_type", "status"]
    search_fields = ["business_name", "partner_code", "phone"]

    def get_serializer_class(self):
        u = self.request.user
        return PartnerSerializer if u.is_authenticated and u.has_code("partners.manage") else PartnerSelfSerializer

    @decorators.action(detail=False, methods=["post"], permission_classes=[permissions.AllowAny])
    @transaction.atomic
    def apply(self, request):
        """Public partner/reseller registration. Creates a pending partner (and login if new)."""
        s = PartnerSelfSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        if not request.data.get("accept_agreement"):
            raise ValidationError({"accept_agreement": "You must accept the partner agreement."})
        user = request.user if request.user.is_authenticated else None
        if user is None and request.data.get("password"):
            from apps.accounts.models import User

            if User.objects.filter(email__iexact=s.validated_data["email"]).exists():
                raise ValidationError({"email": "Account exists — sign in first, then apply."})
            from django.contrib.auth.password_validation import validate_password

            validate_password(request.data["password"])
            user = User.objects.create_user(email=s.validated_data["email"], password=request.data["password"],
                                            phone=s.validated_data["phone"], first_name=s.validated_data["contact_name"][:80],
                                            role="business_partner", privacy_consent_at=timezone.now())
        p = s.save(user=user, agreement_accepted_at=timezone.now())
        from apps.notifications.services import notify_staff

        notify_staff("partners.manage", "generic", {"title": "New partner application", "body": p.business_name})
        return response.Response(PartnerSerializer(p).data, status=201)

    @decorators.action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        self.require("partners.manage")
        p = self.get_object()
        p.status, p.approved_by = "active", request.user
        p.save()
        if p.user and p.user.role not in ("business_partner",) and p.user.is_customer:
            p.user.extra_permissions = list(set(p.user.extra_permissions + ["partners.portal", "hotspot.partner"]))
            p.user.save(update_fields=["extra_permissions"])
        elif p.user:
            p.user.role = "business_partner"
            p.user.save(update_fields=["role"])
        audit("partners.approved", target=p)
        return response.Response(PartnerSerializer(p).data)

    @decorators.action(detail=False, methods=["get"])
    def dashboard(self, request):
        p = get_object_or_404(Partner, user=request.user)
        from apps.coverage.models import Lead

        comms = p.commissions.all()
        return response.Response({
            "partner": PartnerSelfSerializer(p).data,
            "referral_link": f"{settings.PUBLIC_SITE_URL}/join?partner={p.partner_code}",
            "customers": p.customers.count(), "active_customers": p.customers.filter(status="active").count(),
            "leads": list(Lead.objects.filter(partner=p).values("stage").annotate(n=Count("id"))),
            "commission_pending": comms.filter(status__in=["pending", "approved"]).aggregate(s=Sum("amount"))["s"] or 0,
            "commission_paid": comms.filter(status="paid").aggregate(s=Sum("amount"))["s"] or 0,
            "hotspot_locations": p.hotspot_locations.count(),
            "sales_by_source": list(comms.values("source").annotate(total=Sum("base_amount"), n=Count("id"))),
        })


    @decorators.action(detail=False, methods=["post"])
    def refer(self, request):
        """Partner submits a prospect. Creates a sales lead attributed to the partner for commission tracking."""
        from apps.accounts.validators import normalize_ke_phone, validate_ke_phone
        from apps.coverage.models import Lead
        from apps.coverage.services import check_coverage

        p = get_object_or_404(Partner, user=request.user, status="active")
        name, phone = (request.data.get("name") or "").strip(), request.data.get("phone") or ""
        if not name:
            raise ValidationError({"name": "Required."})
        try:
            validate_ke_phone(phone)
        except Exception:
            raise ValidationError({"phone": "Enter a valid phone number."})
        lead = Lead(name=name[:120], phone=normalize_ke_phone(phone), email=request.data.get("email", ""),
                    business_name=request.data.get("business_name", "")[:150], interest=request.data.get("interest", "residential")[:30],
                    address=request.data.get("address", "")[:255], source="partner", partner=p, notes=request.data.get("notes", ""))
        lat, lng = request.data.get("latitude"), request.data.get("longitude")
        if lat and lng:
            lead.latitude, lead.longitude = lat, lng
            res = check_coverage(float(lat), float(lng))
            if res.get("zone_id"):
                lead.zone_id = res["zone_id"]
        lead.save()
        return response.Response({"id": lead.id, "stage": lead.stage}, status=201)

    @decorators.action(detail=False, methods=["get"])
    def my_leads(self, request):
        from apps.coverage.models import Lead

        p = get_object_or_404(Partner, user=request.user)
        return response.Response(list(Lead.objects.filter(partner=p).order_by("-created_at")
                                      .values("id", "name", "phone", "interest", "stage", "created_at")[:200]))


class ResellerTierViewSet(NetPilotViewSet):
    queryset = ResellerTier.objects.all()
    serializer_class = ResellerTierSerializer
    module = "partners"
    public_actions = {"list"}

    def public_queryset(self, qs):
        return qs


class CommissionViewSet(NetPilotViewSet):
    queryset = Commission.objects.select_related("partner", "payment")
    serializer_class = CommissionSerializer
    module = "partners"
    owner_field = "partner__user"
    owner_actions = {"list", "retrieve", "statement"}
    http_method_names = ["get"]
    filterset_fields = ["status", "partner", "source", "settlement"]

    @decorators.action(detail=False, methods=["get"])
    def statement(self, request):
        qs = self.filter_queryset(self.get_queryset())
        return export(request, "commission-statement", "Commission statement",
                      ["Date", "Source", "Base", "%", "Commission", "Status"],
                      ((c.created_at.date(), c.source, c.base_amount, c.percent, c.amount, c.status) for c in qs))


class SettlementViewSet(NetPilotViewSet):
    queryset = Settlement.objects.select_related("partner")
    serializer_class = SettlementSerializer
    module = "partners"
    owner_field = "partner__user"
    http_method_names = ["get", "post"]
    filterset_fields = ["status", "partner"]

    def create(self, request, *args, **kwargs):
        self.require("partners.manage")
        p = get_object_or_404(Partner, pk=request.data.get("partner"))
        s = build_settlement(p, parse_date(request.data["period_start"]), parse_date(request.data["period_end"]), request.user)
        return response.Response(SettlementSerializer(s).data, status=201)

    @decorators.action(detail=True, methods=["post"])
    def mark_paid(self, request, pk=None):
        self.require("finance.manage")
        s = self.get_object()
        s.status, s.paid_at, s.approved_by = "paid", timezone.now(), request.user
        s.payout_reference = request.data.get("reference", "")[:60]
        s.save()
        s.commissions.update(status="paid")
        audit("partners.settlement_paid", category="payment", target=s)
        return response.Response(SettlementSerializer(s).data)


class TrainingMaterialViewSet(NetPilotViewSet):
    queryset = TrainingMaterial.objects.all()
    serializer_class = TrainingMaterialSerializer
    module = "partners"

    def is_allowed(self, action, user):
        if action in ("list", "retrieve") and user.has_code("partners.portal"):
            return True
        return super().is_allowed(action, user)

    def get_queryset(self):
        u = self.request.user
        if u.has_code("partners.manage"):
            return TrainingMaterial.objects.all()
        return TrainingMaterial.objects.filter(is_published=True)
