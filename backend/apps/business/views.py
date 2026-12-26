from rest_framework import decorators, response
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.api import NetPilotViewSet
from apps.core.numbers import to_int
from apps.core.reports import export

from .models import (
    Branch,
    BusinessAccount,
    BusinessAdmin,
    BusinessServiceRequest,
    EmployeeAccess,
    GuestNetwork,
    ProductivityService,
)
from .serializers import (
    BranchSerializer,
    BusinessAccountSerializer,
    BusinessAdminSerializer,
    BusinessServiceRequestSerializer,
    EmployeeAccessSerializer,
    GuestNetworkSerializer,
    ProductivityServiceSerializer,
)
from .services import business_dashboard, business_for_user, sla_report


class BusinessScopedViewSet(NetPilotViewSet):
    """Business customers manage their own records; staff with business.manage see all."""

    module = "business"
    business_path = "business"
    owner_actions = {"list", "retrieve", "create", "update", "partial_update", "destroy"}
    owner_create = True

    def get_queryset(self):
        u = self.request.user
        if u.has_code("business.manage"):
            return self.queryset.all()
        biz, role, branches = business_for_user(u)
        if not biz:
            return self.queryset.none()
        qs = self.queryset.filter(**{self.business_path: biz})
        if branches and hasattr(self.queryset.model, "branch"):
            qs = qs.filter(branch_id__in=branches)
        return qs

    def is_allowed(self, action, user):
        if user.has_code("business.manage"):
            return True
        return business_for_user(user)[0] is not None and action in self.owner_actions

    def is_allowed_object(self, action, user, obj):
        return True  # queryset already scoped

    def _enforce_scope(self, serializer):
        """Customers can only write records that belong to their own business/branches."""
        u = self.request.user
        if u.has_code("business.manage"):
            return {}
        biz, role, branches = business_for_user(u)
        if role == "billing":
            raise PermissionDenied("Billing-only admins cannot change network settings.")
        data = serializer.validated_data
        branch = data.get("branch")
        if branch is not None and (branch.business_id != biz.id or (branches and branch.id not in branches)):
            raise PermissionDenied("That branch is not part of your business.")
        sub, loc = data.get("subscription"), data.get("location")
        if (sub is not None and sub.customer_id != biz.customer_id) or (loc is not None and loc.customer_id != biz.customer_id):
            raise PermissionDenied("You can only link your own plans and addresses.")
        return {"business": biz} if "business" in serializer.fields else {}

    def perform_create(self, serializer):
        extra = self._enforce_scope(serializer)
        instance = serializer.save(**extra)
        from apps.core.audit import audit

        audit(f"{self.module}.create", target=instance)

    def perform_update(self, serializer):
        extra = self._enforce_scope(serializer)
        serializer.save(**extra)


class BusinessAccountViewSet(BusinessScopedViewSet):
    queryset = BusinessAccount.objects.select_related("customer")
    serializer_class = BusinessAccountSerializer
    business_path = "pk__in"
    owner_actions = {"list", "retrieve", "partial_update", "dashboard", "sla"}
    owner_create = False

    def get_serializer_class(self):
        from .serializers import BusinessAccountSelfSerializer

        u = getattr(self.request, "user", None)
        staff = u is None or not u.is_authenticated or u.has_code("business.manage")  # schema generation has no user
        return BusinessAccountSerializer if staff else BusinessAccountSelfSerializer

    def get_queryset(self):
        u = self.request.user
        if u.has_code("business.manage"):
            return BusinessAccount.objects.all()
        biz, _, _ = business_for_user(u)
        return BusinessAccount.objects.filter(pk=biz.pk) if biz else BusinessAccount.objects.none()

    @decorators.action(detail=False, methods=["get"])
    def dashboard(self, request):
        biz, _, branches = business_for_user(request.user)
        if not biz:
            raise ValidationError("No business account linked to this user.")
        return response.Response(business_dashboard(biz, branches))

    @decorators.action(detail=True, methods=["get"])
    def sla(self, request, pk=None):
        data = sla_report(self.get_object(), to_int(request.query_params.get("days"), 30))
        if request.query_params.get("export"):
            return export(request, "sla-report", "Service level report", ["Metric", "Value"], list(data.items()))
        return response.Response(data)


class BusinessAdminViewSet(BusinessScopedViewSet):
    queryset = BusinessAdmin.objects.select_related("user", "business")
    serializer_class = BusinessAdminSerializer


class BranchViewSet(BusinessScopedViewSet):
    queryset = Branch.objects.select_related("business", "subscription")
    serializer_class = BranchSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        _, _, branches = business_for_user(self.request.user)
        return qs.filter(id__in=branches) if branches and not self.request.user.has_code("business.manage") else qs


class _NeedsNocMixin:
    """Branch router changes (employee device rules, guest Wi-Fi) are applied by the NOC team: every change a business
    makes opens a router ticket with the details, so nothing saved here is forgotten."""

    def _ticket(self, obj, verb):
        from apps.support.services import open_ticket

        u = self.request.user
        if u.has_code("business.manage"):
            return  # staff changing it are the ones applying it
        biz = obj.branch.business
        open_ticket(customer=biz.customer, category="router", channel="portal", author=u,
                    subject=f"{self.ticket_kind} {verb}: {obj.branch.name}",
                    description=f"{self.ticket_kind} {verb} by {u.get_full_name() or u.email} for branch {obj.branch.name}.\n"
                                f"{self.describe(obj)}\nPlease apply it on the branch router and mark it done.")

    def perform_create(self, serializer):
        super().perform_create(serializer)
        self._ticket(serializer.instance, "added")

    def perform_update(self, serializer):
        super().perform_update(serializer)
        self._ticket(serializer.instance, "changed")

    def perform_destroy(self, instance):
        branch_obj = instance
        self._ticket(branch_obj, "removed")
        instance.delete()


class EmployeeAccessViewSet(_NeedsNocMixin, BusinessScopedViewSet):
    queryset = EmployeeAccess.objects.select_related("branch")
    serializer_class = EmployeeAccessSerializer
    business_path = "branch__business"
    ticket_kind = "Employee device rule"

    def perform_create(self, serializer):
        if not self.request.user.has_code("business.manage"):
            serializer.validated_data["synced_to_router"] = False  # only staff mark it applied
        super().perform_create(serializer)

    def perform_update(self, serializer):
        if not self.request.user.has_code("business.manage"):
            serializer.validated_data["synced_to_router"] = False  # changed: needs applying again
        super().perform_update(serializer)

    def describe(self, o):
        return f"Employee: {o.employee_name}; device: {o.device_label or '-'}; MAC: {o.mac_address or '-'}; policy: {o.policy}; active: {o.is_active}"


class GuestNetworkViewSet(_NeedsNocMixin, BusinessScopedViewSet):
    queryset = GuestNetwork.objects.select_related("branch")
    serializer_class = GuestNetworkSerializer
    business_path = "branch__business"
    ticket_kind = "Guest Wi-Fi"

    def describe(self, o):
        return (f"Network name: {o.ssid}; speed limit: {o.bandwidth_limit_mbps or 'none'} Mbps; client isolation: "
                f"{'on' if o.client_isolation else 'off'}; needs voucher: {'yes' if o.requires_voucher else 'no'}; enabled: {o.is_enabled}")


class ProductivityServiceViewSet(NetPilotViewSet):
    queryset = ProductivityService.objects.select_related("product")
    serializer_class = ProductivityServiceSerializer
    module = "business"
    public_actions = {"list", "retrieve"}
    filterset_fields = ["category"]

    def public_queryset(self, qs):
        return qs.filter(is_active=True)

    def get_queryset(self):
        if self.request.user.is_authenticated and not self.request.user.has_code("business.manage"):
            return self.public_queryset(ProductivityService.objects.all())
        return super().get_queryset()


class BusinessServiceRequestViewSet(BusinessScopedViewSet):
    queryset = BusinessServiceRequest.objects.select_related("business", "service")
    serializer_class = BusinessServiceRequestSerializer
    owner_actions = {"list", "retrieve", "create"}

    def perform_update(self, serializer):
        """Only staff (business.manage) change a request's status; the business can't mark its own as done."""
        from rest_framework.exceptions import PermissionDenied, ValidationError

        if not self.request.user.has_code("business.manage"):
            raise PermissionDenied("Our team updates service requests.")
        extra = {}
        st = self.request.data.get("status")
        if st:
            if st not in dict(BusinessServiceRequest.STATUS_CHOICES):
                raise ValidationError({"status": "Unknown status."})
            extra["status"] = st
        serializer.save(**extra)

    def perform_create(self, serializer):
        extra = self._enforce_scope(serializer)
        req = serializer.save(requested_by=self.request.user, **extra)
        from apps.notifications.services import notify_staff

        notify_staff("business.manage", "generic", {"title": "Business service request", "body": req.details[:120]})
