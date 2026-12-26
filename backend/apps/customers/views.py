import csv
import io

from django.db import transaction
from django.db.models import Prefetch
from django.utils import timezone
from rest_framework import decorators, parsers, response, status
from rest_framework.exceptions import ValidationError

from apps.accounts.models import User
from apps.core.api import NetPilotViewSet
from apps.core.audit import audit
from apps.core.reports import export
from apps.subscriptions.models import Subscription

from .models import Customer, CustomerEquipment, CustomerNote, IdentityDocument, ServiceLocation
from .serializers import (CustomerCreateSerializer, CustomerEquipmentSerializer, CustomerNoteSerializer,
                          CustomerSelfSerializer, CustomerSerializer, IdentityDocumentSerializer,
                          ServiceLocationSerializer)
from .services import create_customer_for_user


class CustomerViewSet(NetPilotViewSet):
    queryset = Customer.objects.select_related("user", "coverage_zone").prefetch_related(
        "locations",
        Prefetch("subscriptions", to_attr="_np_live_subs",
                 queryset=Subscription.objects.filter(status__in=["active", "grace"]).select_related("package")))
    module = "customers"
    owner_field = "user"
    owner_actions = {"list", "retrieve", "partial_update", "update", "me", "overview"}
    audit_category = "customer"
    filterset_fields = ["status", "customer_type", "verification_status", "coverage_zone", "sales_agent", "partner"]
    search_fields = ["account_number", "user__first_name", "user__last_name", "user__email", "user__phone", "business_name"]
    ordering_fields = ["created_at", "account_number", "account_balance"]

    def paginate_queryset(self, queryset):
        page = super().paginate_queryset(queryset)
        if self.action == "list" and page is not None and self.request.user.has_code("customers.view"):
            from apps.ops.renewals import service_states

            self._service_states = service_states([c.pk for c in page])
        return page

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if getattr(self, "_service_states", None) is not None:
            ctx["service_states"] = self._service_states
        return ctx

    def get_serializer_class(self):
        if self.action == "create":
            return CustomerCreateSerializer
        user = self.request.user
        if user.is_authenticated and not user.has_code("customers.manage"):
            return CustomerSelfSerializer
        return CustomerSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        u = self.request.user
        if u.is_authenticated and u.has_code("customers.create") and not (
                self.is_staff_reader(u) or u.has_code("customers.manage")):
            # Agents who register customers can follow up on the ones they signed up.
            return (qs | self.base_queryset().filter(sales_agent=u)).distinct()
        return qs

    def is_allowed(self, action, user):
        if action == "create" and user.has_code("customers.create"):
            return True
        return super().is_allowed(action, user)

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        s = CustomerCreateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        role = {"residential": "residential_customer", "business": "business_customer",
                "institutional": "institutional_customer", "hotspot": "hotspot_customer"}[d["customer_type"]]
        user = User.objects.create_user(email=d["email"], phone=d["phone"], first_name=d["first_name"],
                                        last_name=d["last_name"], role=role)
        user.set_unusable_password()
        user.save()
        extra = {"business_name": d.get("business_name", "")}
        if request.user.role == "sales_agent":
            extra["sales_agent"] = request.user
        customer = create_customer_for_user(user, d["customer_type"], **extra)
        if d.get("address_line"):
            ServiceLocation.objects.create(customer=customer, address_line=d["address_line"], town=d.get("town", ""),
                                           latitude=d.get("latitude"), longitude=d.get("longitude"),
                                           gps_consent=d.get("gps_consent", False))
        from apps.accounts.services import issue_otp
        from apps.notifications.services import notify

        code = issue_otp(user.email, "password_reset", user, ttl_minutes=60 * 24)
        notify(user, "account_created_by_staff", {"name": user.first_name, "account_number": customer.account_number,
                                                  "otp": code}, channels=["sms", "email"])
        audit("customer.register", category="customer", target=customer)
        return response.Response(CustomerSerializer(customer).data, status=status.HTTP_201_CREATED)

    @decorators.action(detail=False, methods=["get", "patch"])
    def me(self, request):
        customer = Customer.objects.filter(user=request.user).first()
        if not customer:
            return response.Response({"detail": "No customer account."}, status=404)
        if request.method == "PATCH":
            s = CustomerSelfSerializer(customer, data=request.data, partial=True)
            s.is_valid(raise_exception=True)
            s.save()
        return response.Response(CustomerSerializer(customer).data)

    @decorators.action(detail=True, methods=["get"])
    def overview(self, request, pk=None):
        """Everything about one customer: subscriptions, payments, usage, devices, tickets, communications."""
        c = self.get_object()
        from apps.payments.serializers import PaymentSerializer
        from apps.subscriptions.serializers import SubscriptionSerializer
        from apps.support.serializers import TicketSerializer

        staff = request.user.has_code("customers.view")
        data = {
            "customer": CustomerSerializer(c).data,
            "subscriptions": SubscriptionSerializer(c.subscriptions.select_related("package")[:20], many=True).data,
            "payments": PaymentSerializer(c.payments.all()[:20], many=True).data,
            "tickets": TicketSerializer(c.tickets.all()[:20], many=True).data,
            "equipment": CustomerEquipmentSerializer(c.equipment.all(), many=True).data,
            "locations": ServiceLocationSerializer(c.locations.all(), many=True).data,
        }
        if staff:
            data["communications"] = CustomerNoteSerializer(c.communications.all()[:50], many=True).data
        from apps.network.services import customer_usage_summary

        data["usage"] = customer_usage_summary(c)
        return response.Response(data)

    @decorators.action(detail=True, methods=["post"])
    def suspend(self, request, pk=None):
        self.require("customers.manage")
        from apps.subscriptions.services import suspend_subscription

        c = self.get_object()
        reason = request.data.get("reason", "Suspended by administrator")
        for sub in c.subscriptions.filter(status__in=["active", "grace"]):
            suspend_subscription(sub, reason=reason, actor=request.user)
        c.status = "suspended"
        c.save(update_fields=["status"])
        audit("customer.suspend", category="customer", target=c, metadata={"reason": reason})
        return response.Response(CustomerSerializer(c).data)

    @decorators.action(detail=True, methods=["post"])
    def activate(self, request, pk=None):
        self.require("customers.manage")
        from apps.subscriptions.services import restore_subscription

        c = self.get_object()
        restored = 0
        for sub in c.subscriptions.filter(status="suspended"):
            if sub.expires_at and sub.expires_at > timezone.now():
                restore_subscription(sub, actor=request.user)
                restored += 1
        c.status = "active" if restored or c.subscriptions.filter(status="active").exists() else c.status
        c.save(update_fields=["status"])
        audit("customer.activate", category="customer", target=c, metadata={"restored": restored})
        return response.Response(CustomerSerializer(c).data)

    @decorators.action(detail=False, methods=["get"])
    def export(self, request):
        self.require("customers.export")
        qs = self.filter_queryset(self.get_queryset())
        audit("customer.export", category="data_access", metadata={"count": qs.count()})
        return export(request, "customers", "Customers",
                      ["Account", "Name", "Email", "Phone", "Type", "Status", "Balance", "Joined"],
                      ((c.account_number, c.display_name, c.user.email, c.user.phone, c.customer_type, c.status,
                        c.account_balance, c.created_at.date()) for c in qs))

    @decorators.action(detail=False, methods=["post"], parser_classes=[parsers.MultiPartParser])
    def import_csv(self, request):
        """CSV columns: email, phone, first_name, last_name, customer_type, business_name, address_line, town."""
        self.require("customers.export")
        f = request.FILES.get("file")
        if not f or not f.name.lower().endswith(".csv"):
            raise ValidationError({"file": "Upload a .csv file."})
        reader = csv.DictReader(io.StringIO(f.read().decode("utf-8-sig")))
        created, errors = 0, []
        for i, row in enumerate(reader, start=2):
            s = CustomerCreateSerializer(data={k: (v or "").strip() for k, v in row.items() if k})
            if not s.is_valid():
                errors.append({"row": i, "errors": s.errors})
                continue
            d = s.validated_data
            with transaction.atomic():
                user = User.objects.create_user(email=d["email"], phone=d["phone"], first_name=d["first_name"],
                                                last_name=d["last_name"], role=f"{d['customer_type']}_customer"
                                                if d["customer_type"] != "residential" else "residential_customer")
                user.set_unusable_password()
                user.save()
                c = create_customer_for_user(user, d["customer_type"], business_name=d.get("business_name", ""))
                if d.get("address_line"):
                    ServiceLocation.objects.create(customer=c, address_line=d["address_line"], town=d.get("town", ""))
            created += 1
        audit("customer.import", category="customer", metadata={"created": created, "errors": len(errors)})
        return response.Response({"created": created, "errors": errors})


class ServiceLocationViewSet(NetPilotViewSet):
    queryset = ServiceLocation.objects.select_related("customer")
    serializer_class = ServiceLocationSerializer
    module = "customers"
    owner_field = "customer__user"
    owner_actions = {"list", "retrieve", "create", "partial_update", "update"}
    owner_create = True
    filterset_fields = ["customer", "coverage_zone", "access_point"]

    def set_owner(self, serializer):
        return {"customer": self.request.user.customer}

    def get_serializer_class(self):
        from .serializers import ServiceLocationSelfSerializer

        u = self.request.user
        if u.is_authenticated and not u.has_code("customers.manage"):
            return ServiceLocationSelfSerializer
        return ServiceLocationSerializer


class IdentityDocumentViewSet(NetPilotViewSet):
    queryset = IdentityDocument.objects.select_related("customer")
    serializer_class = IdentityDocumentSerializer
    module = "customers"
    owner_field = "customer__user"
    owner_create = True
    parser_classes = [parsers.MultiPartParser, parsers.JSONParser]
    filterset_fields = ["status", "customer"]
    audit_category = "data_access"

    def set_owner(self, serializer):
        return {"customer": self.request.user.customer}

    def perform_create(self, serializer):
        from apps.core.uploads import validate_upload

        validate_upload(self.request.FILES["file"], kinds=("image", "document"), max_mb=10)
        super().perform_create(serializer)

    @decorators.action(detail=True, methods=["post"])
    def review(self, request, pk=None):
        self.require("customers.verify")
        doc = self.get_object()
        decision = request.data.get("status")
        if decision not in ("verified", "rejected"):
            raise ValidationError({"status": "Must be verified or rejected."})
        doc.status = decision
        doc.reviewed_by = request.user
        doc.reviewed_at = timezone.now()
        doc.review_notes = request.data.get("notes", "")[:255]
        doc.save()
        doc.customer.verification_status = decision
        doc.customer.save(update_fields=["verification_status"])
        audit(f"customer.kyc_{decision}", category="customer", target=doc.customer)
        return response.Response(IdentityDocumentSerializer(doc).data)


class CustomerEquipmentViewSet(NetPilotViewSet):
    queryset = CustomerEquipment.objects.select_related("customer")
    serializer_class = CustomerEquipmentSerializer
    module = "customers"
    owner_field = "customer__user"
    filterset_fields = ["customer", "equipment_type", "ownership"]
    search_fields = ["serial_number", "mac_address"]


class CustomerNoteViewSet(NetPilotViewSet):
    queryset = CustomerNote.objects.select_related("customer", "author")
    serializer_class = CustomerNoteSerializer
    module = "customers"
    manage_code = "customers.view"  # any staff who can view customers may log communications
    filterset_fields = ["customer", "kind"]

    def perform_create(self, serializer):
        serializer.save(author=self.request.user)
