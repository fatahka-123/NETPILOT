from rest_framework import decorators, permissions, response, views

from apps.core.audit import audit
from apps.core.api import HasCode, NetPilotViewSet

from .models import CoverageZone, InfrastructureProject, InventoryItem, Lead, ServiceDemandRequest, SiteSurvey
from .serializers import (CoverageCheckSerializer, CoverageZoneSerializer, InfrastructureProjectSerializer,
                          InventoryItemSerializer, LeadSerializer, PublicZoneSerializer, ServiceDemandRequestSerializer,
                          SiteSurveySerializer)
from .services import check_coverage, expansion_priorities


class CoverageZoneViewSet(NetPilotViewSet):
    queryset = CoverageZone.objects.all()
    module = "coverage"
    public_actions = {"list", "retrieve"}
    filterset_fields = ["status", "county"]

    def get_serializer_class(self):
        u = self.request.user
        return CoverageZoneSerializer if u.is_authenticated and u.has_code("coverage.view") else PublicZoneSerializer

    def public_queryset(self, qs):
        return qs

    def get_queryset(self):
        if self.request.user.is_authenticated and not self.request.user.has_code("coverage.view"):
            return CoverageZone.objects.all()
        return super().get_queryset()


class CoverageCheckView(views.APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        s = CoverageCheckSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        result = check_coverage(s.validated_data["latitude"], s.validated_data["longitude"])
        if result.get("available") and request.data.get("phone") and request.data.get("name"):
            Lead.objects.create(name=request.data["name"][:120], phone=request.data["phone"][:15],
                                email=request.data.get("email", "")[:254], latitude=s.validated_data["latitude"],
                                longitude=s.validated_data["longitude"], zone_id=result.get("zone_id"),
                                source="coverage_check", interest=request.data.get("interest", "residential")[:30])
            result["lead_created"] = True
        return response.Response(result)


class DemandRequestViewSet(NetPilotViewSet):
    queryset = ServiceDemandRequest.objects.select_related("zone", "nearest_zone")
    serializer_class = ServiceDemandRequestSerializer
    module = "coverage"
    public_actions = {"create", "progress"}
    owner_field = "user"
    filterset_fields = ["status", "zone", "nearest_zone", "is_community_request"]

    def perform_create(self, serializer):
        d = serializer.validated_data
        cov = check_coverage(d.get("latitude"), d.get("longitude"))
        user = self.request.user if self.request.user.is_authenticated else None
        serializer.save(user=user, nearest_zone_id=cov.get("nearest_zone_id") or cov.get("zone_id"), distance_km=cov.get("distance_km"))

    def perform_update(self, serializer):
        """Staff update the request's status and link it to a project; the person who asked can't change those."""
        from rest_framework.exceptions import ValidationError

        extra = {}
        if self.request.user.has_code("coverage.manage"):
            st = self.request.data.get("status")
            if st:
                if st not in dict(ServiceDemandRequest.STATUS_CHOICES):
                    raise ValidationError({"status": "Unknown status."})
                extra["status"] = st
            if "project" in self.request.data:
                extra["project_id"] = self.request.data.get("project") or None
        serializer.save(**extra)

    @decorators.action(detail=False, methods=["get"], permission_classes=[permissions.AllowAny])
    def progress(self, request):
        """Public view of community expansion progress."""
        projects = InfrastructureProject.objects.filter(is_public=True)
        return response.Response([{"name": p.name, "zone": getattr(p.zone, "name", None), "status": p.status,
                                   "target_date": p.target_date, "note": p.public_progress_note,
                                   "interested_households": sum(p.demand.values_list("households_represented", flat=True))}
                                  for p in projects])


class LeadViewSet(NetPilotViewSet):
    queryset = Lead.objects.select_related("zone", "assigned_to", "created_by")
    serializer_class = LeadSerializer
    module = "sales"
    view_code = "sales.manage"
    filterset_fields = ["stage", "source", "zone", "assigned_to"]
    search_fields = ["name", "phone", "business_name"]

    def staff_queryset(self, qs, user):
        return qs.filter(assigned_to=user) if user.role == "sales_agent" else qs

    def perform_create(self, serializer):
        instance = self._save_safely(serializer, created_by=self.request.user if self.request.user.is_authenticated else None)
        audit(f"{self.module}.create", category=self.audit_category, target=instance)
        return instance

    @decorators.action(detail=False, methods=["get"])
    def stats(self, request):
        from django.db.models import Count

        qs = self.get_queryset()
        total = qs.count()
        won = qs.filter(stage="won").count()
        return response.Response({"total": total, "won": won, "conversion_rate": round(100 * won / total, 1) if total else None,
                                  "by_stage": list(qs.values("stage").annotate(n=Count("id"))),
                                  "by_agent": list(qs.values("assigned_to__email").annotate(n=Count("id"))),
                                  "by_source": list(qs.values("source").annotate(n=Count("id")))})


class SiteSurveyViewSet(NetPilotViewSet):
    queryset = SiteSurvey.objects.all()
    serializer_class = SiteSurveySerializer
    module = "coverage"

    def is_allowed(self, action, user):
        return super().is_allowed(action, user) or user.has_code("fieldops.view")

    def staff_queryset(self, qs, user):
        return qs if user.has_code("coverage.view") else qs.filter(surveyor=user)

    def perform_create(self, serializer):
        serializer.save(surveyor=self.request.user)


class InfrastructureProjectViewSet(NetPilotViewSet):
    queryset = InfrastructureProject.objects.select_related("zone")
    serializer_class = InfrastructureProjectSerializer
    module = "coverage"
    filterset_fields = ["status", "zone"]


class InventoryItemViewSet(NetPilotViewSet):
    queryset = InventoryItem.objects.all()
    serializer_class = InventoryItemSerializer
    module = "coverage"
    extra_view_codes = ("finance.view", "payments.view")  # Stock & assets and the shop till live in the finance menu
    extra_manage_codes = ("finance.manage",)
    filterset_fields = ["status", "category"]
    search_fields = ["sku", "name", "serial_number"]


class ExpansionPlanningView(views.APIView):
    permission_classes = [HasCode.of("coverage.view")]

    def get(self, request):
        return response.Response({"priorities": expansion_priorities()})


class CoverageMapView(views.APIView):
    """Staff map: zones, infrastructure, installations, incidents (restricted to coverage.view)."""

    permission_classes = [HasCode.of("coverage.view")]

    def get(self, request):
        from apps.customers.models import ServiceLocation
        from apps.network.models import AccessPoint, DistributionNode, NetworkIncident, Router

        return response.Response({
            "zones": CoverageZoneSerializer(CoverageZone.objects.all(), many=True).data,
            "nodes": list(DistributionNode.objects.exclude(latitude=None).values("id", "name", "node_type", "status", "latitude", "longitude")),
            "routers": list(Router.objects.exclude(latitude=None).values("id", "name", "status", "latitude", "longitude")),
            "access_points": list(AccessPoint.objects.exclude(latitude=None).values("id", "name", "status", "latitude", "longitude",
                                                                                    "connected_clients")),
            "installations": list(ServiceLocation.objects.filter(gps_consent=True).exclude(latitude=None)
                                  .values("id", "latitude", "longitude", "customer__status"))
            if request.user.has_code("customers.view") else [],
            "incidents": list(NetworkIncident.objects.exclude(status="resolved").values("id", "reference", "title", "severity")),
            "demand": list(ServiceDemandRequest.objects.exclude(latitude=None).values("id", "latitude", "longitude", "households_represented")),
        })


class ContactView(views.APIView):
    """Public contact / installation enquiry form → sales lead."""

    permission_classes = [permissions.AllowAny]
    throttle_scope = "anon"

    def post(self, request):
        from apps.accounts.validators import normalize_ke_phone, validate_ke_phone
        from django.core.exceptions import ValidationError as DjangoVE
        from rest_framework.exceptions import ValidationError

        d = request.data
        name, phone, message = (d.get("name") or "").strip(), d.get("phone") or "", (d.get("message") or "").strip()
        if not name or not message:
            raise ValidationError({"name": "Name and message are required."})
        try:
            validate_ke_phone(phone)
        except DjangoVE:
            raise ValidationError({"phone": "Enter a valid Kenyan phone number."})
        lead = Lead.objects.create(name=name[:120], phone=normalize_ke_phone(phone), email=(d.get("email") or "")[:254],
                                   interest=(d.get("interest") or "residential")[:30], address=(d.get("address") or "")[:255],
                                   source="website", notes=message[:2000])
        from apps.notifications.services import notify_staff

        notify_staff("sales.manage", "generic", {"title": "New website enquiry", "body": f"{name}: {message[:100]}"})
        return response.Response({"detail": "Thanks! Our team will contact you shortly.", "reference": f"L{lead.id:06d}"}, status=201)
