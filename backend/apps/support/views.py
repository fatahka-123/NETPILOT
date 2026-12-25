from datetime import timedelta

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import decorators, parsers, permissions, response, views
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.api import HasCode, NetPilotViewSet
from apps.core.audit import audit
from apps.core.numbers import to_int
from apps.core.reports import export

from . import analytics, services
from .models import (
    ChatMessage,
    ChatSession,
    InstallationRequest,
    MaintenanceSchedule,
    SLAPolicy,
    Ticket,
    WorkOrder,
    WorkOrderPhoto,
)
from .serializers import (
    ChatMessageSerializer,
    ChatSessionSerializer,
    InstallationRequestSerializer,
    MaintenanceScheduleSerializer,
    SLAPolicySerializer,
    TicketCreateSerializer,
    TicketMessageSerializer,
    TicketSerializer,
    WorkOrderPhotoSerializer,
    WorkOrderSerializer,
)


class TicketViewSet(NetPilotViewSet):
    queryset = Ticket.objects.select_related("customer__user", "assigned_to").prefetch_related("messages")
    serializer_class = TicketSerializer
    module = "support"
    owner_field = "customer__user"
    owner_create = True
    owner_actions = {"list", "retrieve", "create", "reply", "rate", "request_technician", "reopen"}
    filterset_fields = ["status", "priority", "category", "assigned_to", "customer", "channel"]
    search_fields = ["number", "subject", "customer__account_number"]
    ordering_fields = ["created_at", "priority", "resolution_due_at"]

    def is_read_only_action(self, action):
        if action == "replies" and getattr(self, "request", None) is not None and self.request.method == "GET":
            return True
        return super().is_read_only_action(action)

    def staff_queryset(self, qs, user):
        if user.role == "field_technician":
            return qs.filter(work_orders__technician=user).distinct()
        return qs

    def create(self, request, *args, **kwargs):
        s = TicketCreateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        if d.get("customer") and request.user.has_code("support.manage"):
            from apps.customers.models import Customer

            customer = get_object_or_404(Customer, pk=d["customer"])
        else:
            customer = getattr(request.user, "customer", None)
            if not customer:
                raise ValidationError("Customer account required.")
            d["channel"] = "portal"
            if d.get("priority") == "urgent":
                d["priority"] = "high"  # "urgent" is for staff to decide; customers can't jump the queue
            # The same problem already reported and still open: add to that ticket instead of a duplicate.
            same = (Ticket.objects.filter(customer=customer, category=d["category"], created_at__gte=timezone.now() - timedelta(days=3))
                    .exclude(status__in=("resolved", "closed")).order_by("-created_at").first())
            if same:
                services.add_message(same, request.user, f"{d['subject']}\n\n{d['description']}".strip())
                if d.get("attachments"):
                    from apps.core.models import Attachment

                    same.attachments.add(*Attachment.objects.filter(pk__in=d["attachments"], owner=request.user))
                out = TicketSerializer(same, context={"request": request}).data
                out["merged"] = True
                return response.Response(out, status=200)
        sub = customer.subscriptions.filter(pk=d.get("subscription")).first() if d.get("subscription") else \
            customer.subscriptions.filter(status__in=["active", "grace", "suspended"]).first()
        report = None
        if d["attach_diagnostics"] and sub:
            from apps.network.diagnostics import run_diagnostics
            from apps.quality.models import DiagnosticReport

            report = DiagnosticReport.objects.get(pk=run_diagnostics(sub)["report_id"])
        t = services.open_ticket(customer=customer, subject=d["subject"], description=d["description"], category=d["category"],
                                 priority=d["priority"], channel=d["channel"], author=request.user, subscription=sub,
                                 diagnostic_report=report)
        if d.get("contact_preference"):
            t.contact_preference = d["contact_preference"]
            t.save(update_fields=["contact_preference"])
        if d.get("attachments"):
            from apps.core.models import Attachment

            t.attachments.set(Attachment.objects.filter(pk__in=d["attachments"], owner=request.user))
        return response.Response(TicketSerializer(t, context={"request": request}).data, status=201)

    @decorators.action(detail=True, methods=["get"])
    def summary(self, request, pk=None):
        """The customer at a glance: plan, online now, last payment, router, signal, outage."""
        self.require("support.view")
        from .desk import summary

        return response.Response(summary(self.get_object(), request.user))

    @decorators.action(detail=True, methods=["post"])
    def fix(self, request, pk=None):
        """One-tap fixes: line check, reconnect (unpaid customers stay off), M-Pesa prompt for their own plan."""
        self.require("support.manage")
        from .desk import fix

        return response.Response(fix(self.get_object(), str(request.data.get("action") or ""), request.user,
                                     phone=str(request.data.get("phone") or "")))

    @decorators.action(detail=False, methods=["get", "put"])
    def replies(self, request):
        """Ready-made replies in English and Swahili."""
        from .desk import canned_get, canned_save

        if request.method == "PUT":
            self.require("support.manage")
            return response.Response(canned_save(request.data.get("replies"), request.user))
        self.require("support.view")
        return response.Response(canned_get())

    @decorators.action(detail=True, methods=["post"])
    def reply(self, request, pk=None):
        t = self.get_object()
        body = (request.data.get("body") or "").strip()
        if not body:
            raise ValidationError({"body": "Message cannot be empty."})
        internal = bool(request.data.get("is_internal")) and request.user.has_code("support.view")
        msg = services.add_message(t, request.user, body, internal=internal)
        return response.Response(TicketMessageSerializer(msg).data, status=201)

    @decorators.action(detail=True, methods=["post"])
    def assign(self, request, pk=None):
        self.require("support.assign")
        from apps.accounts.models import User

        t = self.get_object()
        who = get_object_or_404(User, pk=request.data.get("user"), is_active=True)
        if not (who.is_staff_member and who.has_code("support.view")):
            raise ValidationError({"user": "Tickets can only be given to staff who work on support."})
        t.assigned_to = who
        t.status = "assigned" if t.status == "open" else t.status
        t.save()
        audit("support.ticket_assigned", target=t, metadata={"to": t.assigned_to_id})
        return response.Response(TicketSerializer(t, context={"request": request}).data)

    @decorators.action(detail=True, methods=["post"])
    def escalate(self, request, pk=None):
        self.require("support.manage")
        services.escalate(self.get_object(), request.user, request.data.get("reason", "Escalated by agent"))
        return response.Response(TicketSerializer(self.get_object(), context={"request": request}).data)

    @decorators.action(detail=True, methods=["post"])
    def set_status(self, request, pk=None):
        self.require("support.manage")
        t = self.get_object()
        st = request.data.get("status")
        if st not in dict(Ticket.STATUS_CHOICES):
            raise ValidationError({"status": "Invalid status."})
        if st == "resolved":
            services.resolve_ticket(t, request.user, request.data.get("summary", ""))
        else:
            t.status = st
            t.save(update_fields=["status"])
        return response.Response(TicketSerializer(t, context={"request": request}).data)

    @decorators.action(detail=True, methods=["post"])
    def rate(self, request, pk=None):
        t = self.get_object()
        if t.status not in ("resolved", "closed"):
            raise ValidationError("You can rate a ticket after it is resolved.")
        rating = to_int(request.data.get("rating"), 0)
        if not 1 <= rating <= 5:
            raise ValidationError({"rating": "Rating must be 1–5."})
        t.satisfaction_rating, t.satisfaction_comment, t.status = rating, request.data.get("comment", ""), "closed"
        t.save()
        return response.Response(TicketSerializer(t, context={"request": request}).data)

    @decorators.action(detail=True, methods=["post"])
    def reopen(self, request, pk=None):
        t = self.get_object()
        if t.status not in ("resolved", "closed"):
            raise ValidationError("Ticket is not resolved.")
        t.status = "open"
        t.save(update_fields=["status"])
        services.add_message(t, request.user, request.data.get("reason", "Customer reopened the ticket."))
        return response.Response(TicketSerializer(t, context={"request": request}).data)

    @decorators.action(detail=True, methods=["post"])
    def request_technician(self, request, pk=None):
        t = self.get_object()
        if t.work_orders.exclude(status__in=["completed", "cancelled"]).exists():
            raise ValidationError("A technician visit is already scheduled for this ticket.")
        wo = services.create_work_order(work_type="repair", title=f"Visit for {t.number}: {t.subject}", customer=t.customer,
                                        location=t.customer.primary_location if t.customer else None, ticket=t,
                                        priority=t.priority, description=t.description)
        services.add_message(t, None, f"Technician visit requested ({wo.number}). Our team will schedule it shortly.")
        return response.Response(WorkOrderSerializer(wo).data, status=201)

    @decorators.action(detail=False, methods=["get"])
    def report(self, request):
        self.require("support.view")
        qs = self.filter_queryset(self.get_queryset())[:10000]
        return export(request, "tickets", "Support tickets",
                      ["Number", "Customer", "Category", "Priority", "Status", "Opened", "Resolved", "CSAT"],
                      ((t.number, getattr(t.customer, "account_number", ""), t.get_category_display(), t.get_priority_display(),
                        t.get_status_display(), t.created_at, t.resolved_at, t.satisfaction_rating) for t in qs))


class RateTicketView(views.APIView):
    """The 1-5 rating link sent on WhatsApp after a ticket is resolved. The signed link is the only key: it opens one
    ticket, shows only its number and subject, and can be used once."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_scope = "anon"

    def get(self, request, token):
        from .desk import ticket_from_token

        t = ticket_from_token(token)
        return response.Response({"number": t.number, "subject": t.subject, "rated": bool(t.satisfaction_rating),
                                  "rating": t.satisfaction_rating, "open": t.status not in ("resolved", "closed")})

    def post(self, request, token):
        from .desk import rate

        t = rate(token, request.data.get("rating"), request.data.get("comment", ""))
        return response.Response({"number": t.number, "rated": True, "rating": t.satisfaction_rating})


class SLAPolicyViewSet(NetPilotViewSet):
    queryset = SLAPolicy.objects.all()
    serializer_class = SLAPolicySerializer
    module = "support"
    manage_code = "support.assign"


class ChatSessionViewSet(NetPilotViewSet):
    queryset = ChatSession.objects.select_related("customer_user", "agent")
    serializer_class = ChatSessionSerializer
    module = "support"
    owner_field = "customer_user"
    owner_create = True
    owner_actions = {"list", "retrieve", "create", "messages", "send", "close"}
    filterset_fields = ["status", "agent"]

    def set_owner(self, serializer):
        return {"customer_user": self.request.user}

    @decorators.action(detail=True, methods=["post"])
    def accept(self, request, pk=None):
        self.require("support.manage")
        s = self.get_object()
        if s.status != "waiting":
            raise ValidationError("Chat already taken.")
        s.agent, s.status = request.user, "active"
        s.save()
        return response.Response(ChatSessionSerializer(s).data)

    @decorators.action(detail=True, methods=["get"])
    def messages(self, request, pk=None):
        s = self.get_object()
        since = request.query_params.get("after")
        qs = s.messages.all()
        if since:
            qs = qs.filter(pk__gt=since)
        return response.Response(ChatMessageSerializer(qs, many=True).data)

    @decorators.action(detail=True, methods=["post"])
    def send(self, request, pk=None):
        s = self.get_object()
        if s.status == "closed":
            raise ValidationError("Chat closed.")
        if request.user.is_staff_member and s.agent_id != request.user.pk:
            raise PermissionDenied("Accept the chat first.")
        m = ChatMessage.objects.create(session=s, author=request.user, body=request.data.get("body", "")[:4000])
        from apps.core.consumers import broadcast

        other = s.agent_id if request.user.pk == s.customer_user_id else s.customer_user_id
        if other:
            broadcast(f"user-{other}", {"type": "chat", "session": s.id, "body": m.body})
        return response.Response(ChatMessageSerializer(m).data, status=201)

    @decorators.action(detail=True, methods=["post"])
    def close(self, request, pk=None):
        s = self.get_object()
        s.status = "closed"
        s.save(update_fields=["status"])
        return response.Response(ChatSessionSerializer(s).data)


class InstallationRequestViewSet(NetPilotViewSet):
    queryset = InstallationRequest.objects.select_related("customer__user", "location", "package")
    serializer_class = InstallationRequestSerializer
    module = "fieldops"
    owner_field = "customer__user"
    owner_create = True
    owner_actions = {"list", "retrieve", "create", "cancel", "estimate"}
    filterset_fields = ["status"]
    search_fields = ["number", "customer__account_number"]

    def create(self, request, *args, **kwargs):
        from apps.catalog.models import Product
        from apps.customers.models import Customer, ServiceLocation

        if request.user.has_code("fieldops.manage") and request.data.get("customer"):
            customer = get_object_or_404(Customer, pk=request.data["customer"])
        else:
            customer = getattr(request.user, "customer", None)
            if not customer:
                raise ValidationError("Customer account required.")
        loc_id = request.data.get("location")
        if loc_id:
            location = get_object_or_404(ServiceLocation, pk=loc_id, customer=customer)
        else:
            if not request.data.get("address_line"):
                raise ValidationError({"address_line": "Provide an address or an existing location."})
            location = ServiceLocation.objects.create(
                customer=customer, address_line=request.data["address_line"], town=request.data.get("town", ""),
                estate=request.data.get("estate", ""), landmark=request.data.get("landmark", ""),
                latitude=request.data.get("latitude") or None, longitude=request.data.get("longitude") or None,
                gps_consent=bool(request.data.get("gps_consent")))
        package = Product.objects.filter(pk=request.data.get("package")).first()
        req = services.submit_installation(customer, location, package, request.data.get("preferred_date") or None,
                                           request.data.get("notes", ""))
        return response.Response(InstallationRequestSerializer(req).data, status=201)

    @decorators.action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        self.require("fieldops.manage")
        req = self.get_object()
        if "installation_fee" in request.data:
            from decimal import Decimal, InvalidOperation

            try:
                fee = Decimal(str(request.data["installation_fee"]))
            except (InvalidOperation, ValueError):
                raise ValidationError({"installation_fee": "Enter the fee in KES."}) from None
            if fee < 0:
                raise ValidationError({"installation_fee": "The fee can't be negative."})
            if fee < (req.installation_fee or 0) and request.user.role not in ("super_admin", "isp_owner"):
                raise PermissionDenied("Only the owner can lower an installation fee (it's a discount).")
            req.installation_fee = fee
        req.status, req.approved_by = "approved", request.user
        req.save()
        audit("fieldops.installation_approved", target=req)
        from apps.notifications.services import notify

        notify(req.customer.user, "installation_update", {"number": req.number, "status": "approved", "message": ""}, channels=["in_app", "whatsapp", "push"])
        return response.Response(InstallationRequestSerializer(req).data)

    @decorators.action(detail=True, methods=["post"])
    def schedule(self, request, pk=None):
        """Allocate a technician & time → creates the installation (or survey) work order."""
        self.require("fieldops.manage")
        from django.utils.dateparse import parse_datetime

        from apps.accounts.models import User

        req = self.get_object()
        tech = get_object_or_404(User, pk=request.data.get("technician"), role="field_technician", is_active=True)
        when = parse_datetime(request.data.get("scheduled_start", ""))
        if not when:
            raise ValidationError({"scheduled_start": "ISO datetime required."})
        kind = request.data.get("work_type", "installation")
        wo = services.create_work_order(work_type=kind, title=f"{kind.replace('_', ' ').title()} {req.number}",
                                        customer=req.customer, location=req.location, installation=req, technician=tech,
                                        scheduled_start=when, fee=req.installation_fee,
                                        equipment_used=request.data.get("equipment", []))
        req.status = "survey_scheduled" if kind == "site_survey" else "scheduled"
        req.save(update_fields=["status"])
        return response.Response(WorkOrderSerializer(wo).data, status=201)

    @decorators.action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        self.require("fieldops.manage")
        req = self.get_object()
        reason = request.data.get("reason", "")
        req.status, req.notes = "not_feasible", (req.notes + "\n" + reason).strip()
        req.save()
        from apps.coverage.services import register_demand

        register_demand(req.location, req.customer)
        services.installation_closed(req, reason or "We can't install at this location yet.", by=request.user)
        return response.Response(InstallationRequestSerializer(req).data)

    @decorators.action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        req = self.get_object()
        if req.status in ("completed",):
            raise ValidationError("Completed requests cannot be cancelled.")
        req.status = "cancelled"
        req.save(update_fields=["status"])
        services.installation_closed(req, "The installation request was cancelled.", by=request.user)
        return response.Response(InstallationRequestSerializer(req).data)

    @decorators.action(detail=True, methods=["get"])
    def estimate(self, request, pk=None):
        req = self.get_object()
        return response.Response(services.installation_estimate(req.location, req.package))


class WorkOrderViewSet(NetPilotViewSet):
    queryset = WorkOrder.objects.select_related("customer__user", "location", "technician").prefetch_related("photos")
    serializer_class = WorkOrderSerializer
    module = "fieldops"
    filterset_fields = ["status", "work_type", "technician", "priority", "customer"]
    search_fields = ["number", "title", "customer__account_number"]
    ordering_fields = ["scheduled_start", "created_at", "priority"]
    audit_category = "general"

    @decorators.action(detail=False, methods=["get"])
    def technicians(self, request):
        """Field technicians to pick from when scheduling or assigning a job, busiest last."""
        if not request.user.has_code("fieldops.manage"):
            raise PermissionDenied("Only staff who schedule field work can see this list.")
        from django.contrib.auth import get_user_model
        from django.db.models import Count, Q

        open_states = ("open", "scheduled", "en_route", "on_site", "awaiting_parts")
        rows = (get_user_model().objects.filter(role="field_technician", is_active=True)
                .annotate(open_jobs=Count("work_orders", filter=Q(work_orders__status__in=open_states)))
                .order_by("open_jobs", "first_name"))
        return response.Response([{"id": u.pk, "name": u.get_full_name() or u.email, "open_jobs": u.open_jobs,
                                   "label": f"{u.get_full_name() or u.email} · {u.open_jobs} open job{'s' if u.open_jobs != 1 else ''}"}
                                  for u in rows])

    @decorators.action(detail=False, methods=["get"], url_path="field-summary")
    def field_summary(self, request):
        """Counters for the Field tickets page: open, in progress, resolved and installations."""
        qs = self.staff_queryset(self.get_queryset(), request.user)
        return response.Response({
            "open": qs.filter(status__in=("open", "scheduled")).count(),
            "in_progress": qs.filter(status__in=("en_route", "on_site", "awaiting_parts")).count(),
            "resolved": qs.filter(status="completed").count(),
            "installations": qs.filter(work_type="installation").count(),
        })

    @decorators.action(detail=False, methods=["post"], url_path="field-ticket")
    def field_ticket(self, request):
        """Quick field ticket: installation, fault, billing visit or upgrade — for a registered customer or just a
        name and phone. Assigning a technician sends them the job."""
        self.require("fieldops.manage")
        from django.contrib.auth import get_user_model

        from apps.customers.models import Customer

        d = request.data
        kind = d.get("work_type") or "installation"
        if kind not in dict(WorkOrder.TYPE_CHOICES):
            raise ValidationError({"work_type": "Pick a ticket type."})
        name = (d.get("contact_name") or "").strip()
        phone = (d.get("contact_phone") or "").strip()
        customer = None
        if d.get("customer"):
            customer = Customer.objects.filter(pk=d["customer"]).select_related("user").first()
        elif phone:
            from apps.accounts.validators import normalize_ke_phone

            try:
                norm = normalize_ke_phone(phone)
            except Exception:
                norm = phone
            customer = Customer.objects.filter(user__phone=norm).select_related("user").first()
        if not (customer or name or phone):
            raise ValidationError({"contact_name": "Enter the customer's name or phone."})
        if customer:
            name = name or customer.display_name
            phone = phone or customer.user.phone
        tech = None
        if d.get("technician"):
            tech = get_user_model().objects.filter(pk=d["technician"], is_active=True, role__in=("field_technician", "network_admin", "operations_manager")).first()
            if not tech:
                raise ValidationError({"technician": "That technician isn't available."})
        priority = {"medium": "normal"}.get(d.get("priority"), d.get("priority") or "normal")
        if priority not in dict(Ticket.PRIORITY_CHOICES):
            priority = "normal"
        try:
            meters = max(0, int(d.get("cable_meters") or 0))
        except (TypeError, ValueError):
            raise ValidationError({"cable_meters": "Enter cable length in metres."})
        label = dict(WorkOrder.TYPE_CHOICES)[kind]
        wo = services.create_work_order(
            work_type=kind, title=f"{label} – {name or phone}", customer=customer, technician=tech, priority=priority,
            description=(d.get("notes") or "")[:5000], contact_name=name[:120], contact_phone=phone[:20],
            area=(d.get("area") or "")[:150], cable_meters=meters, onu_serial=(d.get("onu_serial") or "")[:60])
        if tech:
            from apps.notifications.services import notify

            try:
                notify(tech, "generic", {"title": f"New job {wo.number}", "body": f"{label} for {name or phone} at {wo.area or 'site'}"}, channels=["in_app", "whatsapp", "push"])
            except Exception:  # noqa: BLE001 — never lose the ticket because a message failed
                pass
        audit("fieldops.ticket_created", target=wo, metadata={"type": kind})
        return response.Response(self.get_serializer(wo).data, status=201)

    def staff_queryset(self, qs, user):
        # Technicians only ever see their own jobs (and therefore only those customers).
        if not user.has_code("fieldops.manage"):
            return qs.filter(technician=user)
        return qs

    def is_allowed(self, action, user):
        tech_actions = {"start", "update_checklist", "add_photo", "complete", "send_code", "partial_update", "update", "en_route", "ai_help"}
        if action in tech_actions and user.has_code("fieldops.view"):
            return True
        return super().is_allowed(action, user)

    def is_allowed_object(self, action, user, obj):
        if user.has_code("fieldops.manage"):
            return True
        return user.has_code("fieldops.view") and obj.technician_id == user.pk

    def perform_update(self, serializer):
        user = self.request.user
        if not user.has_code("fieldops.manage"):
            allowed = {"repair_notes", "signal_readings", "equipment_used", "checklist", "status", "cable_meters", "onu_serial"}
            if set(serializer.validated_data) - allowed:
                raise PermissionDenied("Technicians can only update job notes, readings, equipment and checklist.")
        super().perform_update(serializer)

    @decorators.action(detail=True, methods=["post"])
    def en_route(self, request, pk=None):
        wo = self.get_object()
        wo.status = "en_route"
        wo.save(update_fields=["status"])
        if wo.customer_id:
            # The customer knows someone is coming and can be home / open the gate.
            from apps.notifications.services import notify

            tech = wo.technician.get_full_name() if wo.technician else "Our technician"
            notify(wo.customer.user, "generic", {"title": "Your technician is on the way",
                                                 "body": f"{tech} is on the way for {wo.title}. Please make sure someone is available."},
                   channels=["in_app", "whatsapp", "push"])
        return response.Response(WorkOrderSerializer(wo).data)

    @decorators.action(detail=True, methods=["post"])
    def start(self, request, pk=None):
        wo = self.get_object()
        wo.status, wo.started_at = "on_site", timezone.now()
        wo.save(update_fields=["status", "started_at"])
        return response.Response(WorkOrderSerializer(wo).data)

    @decorators.action(detail=True, methods=["post"])
    def update_checklist(self, request, pk=None):
        wo = self.get_object()
        items = request.data.get("checklist")
        if not isinstance(items, list):
            raise ValidationError({"checklist": "List required."})
        wo.checklist = [{"item": str(i.get("item"))[:200], "done": bool(i.get("done"))} for i in items]
        wo.save(update_fields=["checklist"])
        return response.Response(WorkOrderSerializer(wo).data)

    @decorators.action(detail=True, methods=["post"], parser_classes=[parsers.MultiPartParser])
    def add_photo(self, request, pk=None):
        wo = self.get_object()
        f = request.FILES.get("image")
        if not f:
            raise ValidationError({"image": "Image required."})
        from apps.core.uploads import validate_upload

        validate_upload(f, kinds=("image",), max_mb=15)
        p = WorkOrderPhoto.objects.create(work_order=wo, image=f, caption=request.data.get("caption", "")[:200],
                                          uploaded_by=request.user)
        return response.Response(WorkOrderPhotoSerializer(p).data, status=201)

    @decorators.action(detail=True, methods=["post"])
    def complete(self, request, pk=None):
        wo = self.get_object()
        report = (request.data.get("report") or "").strip()
        if not report:
            raise ValidationError({"report": "A completion report is required."})
        undone = [c["item"] for c in wo.checklist if not c.get("done")]
        if undone and not request.data.get("force"):
            raise ValidationError({"checklist": f"Incomplete checklist items: {undone}"})
        if wo.status in ("completed", "cancelled"):
            raise ValidationError("This job is already finished.")
        from .desk import check_proof

        check_proof(wo, request.user, request.data)
        services.complete_work_order(wo, request.user, report, request.data.get("customer_signature_name", ""))
        return response.Response(WorkOrderSerializer(wo).data)

    @decorators.action(detail=True, methods=["post"], url_path="send-code")
    def send_code(self, request, pk=None):
        """Send the customer a 6-digit code (WhatsApp + app) that they read to the technician when the job is done."""
        from .desk import send_code

        return response.Response(send_code(self.get_object(), request.user))

    @decorators.action(detail=True, methods=["post"])
    def assign(self, request, pk=None):
        self.require("fieldops.manage")
        from django.utils.dateparse import parse_datetime

        from apps.accounts.models import User

        wo = self.get_object()
        if wo.status in ("completed", "cancelled"):
            raise ValidationError("This job is already finished — it can't be re-assigned.")
        wo.technician = get_object_or_404(User, pk=request.data.get("technician"), role="field_technician", is_active=True)
        if request.data.get("scheduled_start"):
            wo.scheduled_start = parse_datetime(request.data["scheduled_start"])
        wo.status = "scheduled" if wo.scheduled_start else wo.status
        wo.save()
        from apps.notifications.services import notify

        notify(wo.technician, "generic", {"title": f"Job assigned {wo.number}", "body": wo.title}, channels=["in_app", "whatsapp", "push"])
        if wo.customer and wo.scheduled_start:
            notify(wo.customer.user, "technician_appointment", {"technician": wo.technician.get_full_name(), "job": wo.title,
                                                                "when": timezone.localtime(wo.scheduled_start).strftime("%a %d %b %H:%M")}, channels=["in_app", "whatsapp", "push"])
        return response.Response(WorkOrderSerializer(wo).data)

    @decorators.action(detail=True, methods=["post"])
    def ai_help(self, request, pk=None):
        from apps.ai.assistants import technician_assist

        return response.Response(technician_assist(request.user, self.get_object(), request.data.get("question", "")))


class MaintenanceScheduleViewSet(NetPilotViewSet):
    queryset = MaintenanceSchedule.objects.select_related("router", "node")
    serializer_class = MaintenanceScheduleSerializer
    module = "fieldops"
    filterset_fields = ["is_active", "work_type"]

    @decorators.action(detail=False, methods=["post"])
    def generate_due(self, request):
        """Create work orders for schedules that are due (also run daily by Celery)."""
        self.require("fieldops.manage")
        from .tasks import generate_maintenance_work_orders

        return response.Response({"created": generate_maintenance_work_orders()})


class SupportAnalyticsView(views.APIView):
    permission_classes = [HasCode.of("support.view", "fieldops.manage", "dashboard.view")]

    def get(self, request):
        return response.Response({"support": analytics.support_summary(to_int(request.query_params.get("days"), 30)),
                                  "technicians": analytics.technician_workload()})
