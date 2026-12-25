from rest_framework import serializers

from apps.core.api import model_serializer

from .models import (ChatMessage, ChatSession, InstallationRequest, MaintenanceSchedule, SLAPolicy, Ticket, TicketMessage,
                     WorkOrder, WorkOrderPhoto)


class TicketMessageSerializer(serializers.ModelSerializer):
    author_name = serializers.SerializerMethodField()
    is_staff = serializers.SerializerMethodField()

    class Meta:
        model = TicketMessage
        fields = "__all__"
        read_only_fields = ["ticket", "author", "is_ai", "public_id", "is_demo"]

    def get_author_name(self, obj):
        return "NetPilot AI" if obj.is_ai else (obj.author.get_full_name() if obj.author else "System")

    def get_is_staff(self, obj):
        return bool(obj.author and obj.author.is_staff_member)


class TicketSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source="customer.display_name", read_only=True, default=None)
    customer_account = serializers.CharField(source="customer.account_number", read_only=True, default=None)
    assigned_to_name = serializers.SerializerMethodField()
    messages = serializers.SerializerMethodField()

    class Meta:
        model = Ticket
        fields = "__all__"
        read_only_fields = ["number", "status", "assigned_to", "escalation_level", "first_response_at", "resolved_at",
                            "response_due_at", "resolution_due_at", "resolution_summary", "satisfaction_rating",
                            "satisfaction_comment", "sentiment", "network_incident", "public_id", "is_demo"]

    def get_assigned_to_name(self, obj):
        return obj.assigned_to.get_full_name() if obj.assigned_to else None

    def get_messages(self, obj):
        if self.context.get("view") and getattr(self.context["view"], "action", "") == "list":
            return None
        request = self.context.get("request")
        qs = obj.messages.select_related("author")
        if not (request and request.user.has_code("support.view")):
            qs = qs.filter(is_internal=False)
        return TicketMessageSerializer(qs, many=True).data


class TicketCreateSerializer(serializers.Serializer):
    subject = serializers.CharField(max_length=200)
    description = serializers.CharField(max_length=5000)
    category = serializers.ChoiceField(choices=[c[0] for c in Ticket.CATEGORY_CHOICES], default="other")
    contact_preference = serializers.ChoiceField(choices=["", "call", "whatsapp", "sms", "email"], default="", required=False)
    priority = serializers.ChoiceField(choices=[c[0] for c in Ticket.PRIORITY_CHOICES], default="normal")
    subscription = serializers.IntegerField(required=False, allow_null=True)
    customer = serializers.IntegerField(required=False, allow_null=True, help_text="Staff only")
    channel = serializers.ChoiceField(choices=[c[0] for c in Ticket.CHANNEL_CHOICES], default="portal")
    attach_diagnostics = serializers.BooleanField(default=False)
    attachments = serializers.ListField(child=serializers.IntegerField(), required=False)


SLAPolicySerializer = model_serializer(SLAPolicy)
ChatMessageSerializer = model_serializer(ChatMessage, read_only=("session", "author"))
ChatSessionSerializer = model_serializer(ChatSession, read_only=("customer_user", "agent", "status"))
WorkOrderPhotoSerializer = model_serializer(WorkOrderPhoto, read_only=("uploaded_by",))
MaintenanceScheduleSerializer = model_serializer(MaintenanceSchedule)


class InstallationRequestSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source="customer.display_name", read_only=True)

    class Meta:
        model = InstallationRequest
        fields = "__all__"
        read_only_fields = ["number", "customer", "status", "coverage_result", "preliminary_assessment", "installation_fee",
                            "fee_paid", "approved_by", "customer_signed_off_at", "subscription", "public_id", "is_demo"]


class WorkOrderSerializer(serializers.ModelSerializer):
    """Technicians see only the customer details needed for the job."""

    customer_contact = serializers.SerializerMethodField()
    site = serializers.SerializerMethodField()
    photos = WorkOrderPhotoSerializer(many=True, read_only=True)
    technician_name = serializers.SerializerMethodField()

    class Meta:
        model = WorkOrder
        exclude = ["confirm_code_hash"]  # never sent anywhere
        read_only_fields = ["number", "started_at", "completed_at", "customer_confirmed_at", "public_id", "is_demo",
                            "confirm_code_sent_at", "confirm_code_sends", "confirm_attempts", "proof_override_reason"]

    def validate_status(self, value):
        # A job is finished only through "Complete job" (report, photo and the customer's code) — not by editing it.
        current = self.instance.status if self.instance else None
        if value == "completed" and current != "completed":
            raise serializers.ValidationError("Use Complete job to finish a job (it needs a report, a photo and the customer's code).")
        if current == "cancelled" and value != current:
            raise serializers.ValidationError("This job was cancelled.")
        if current == "completed" and value not in ("completed", "open"):
            raise serializers.ValidationError("This job is finished — reopen it first.")
        return value

    def get_technician_name(self, obj):
        return obj.technician.get_full_name() if obj.technician else None

    def get_customer_contact(self, obj):
        if not obj.customer:
            return None
        u = obj.customer.user
        return {"name": obj.customer.display_name, "phone": u.phone, "account_number": obj.customer.account_number}

    def get_site(self, obj):
        loc = obj.location
        if not loc:
            return None
        return {"address": loc.address_line, "estate": loc.estate, "town": loc.town, "landmark": loc.landmark,
                "latitude": loc.latitude, "longitude": loc.longitude}
