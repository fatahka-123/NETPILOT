from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class Ticket(TimeStampedModel):
    CATEGORY_CHOICES = [("no_internet", "No internet"), ("slow", "Slow internet"), ("intermittent", "Intermittent connection"),
                        ("billing", "Billing / payment"), ("installation", "Installation"), ("router", "Router / Wi-Fi"),
                        ("account", "Account"), ("relocation", "Relocation"), ("complaint", "Complaint"),
                        ("hotspot", "Hotspot / vouchers"), ("security", "Security / CCTV"), ("payments", "Payments / M-Pesa"),
                        ("pppoe", "PPPoE / Static / OLT"), ("sms", "SMS"), ("feature", "Feature request"), ("general", "General"),
                        ("other", "Other")]
    PRIORITY_CHOICES = [("low", "Low"), ("normal", "Normal"), ("high", "High"), ("urgent", "Urgent")]
    STATUS_CHOICES = [("open", "Open"), ("assigned", "Assigned"), ("in_progress", "In progress"),
                      ("awaiting_customer", "Awaiting customer"), ("escalated", "Escalated"), ("resolved", "Resolved"),
                      ("closed", "Closed")]
    CHANNEL_CHOICES = [("portal", "Customer portal"), ("ai", "AI assistant"), ("chat", "Live chat"), ("email", "Email"),
                       ("whatsapp", "WhatsApp"), ("sms", "SMS"), ("phone", "Phone"), ("walk_in", "Walk-in"), ("system", "System")]
    number = models.CharField(max_length=20, unique=True)
    customer = models.ForeignKey("customers.Customer", on_delete=models.CASCADE, related_name="tickets", null=True, blank=True)
    business_account = models.ForeignKey("business.BusinessAccount", on_delete=models.SET_NULL, null=True, blank=True)
    subscription = models.ForeignKey("subscriptions.Subscription", on_delete=models.SET_NULL, null=True, blank=True)
    subject = models.CharField(max_length=200)
    description = models.TextField()
    category = models.CharField(max_length=15, choices=CATEGORY_CHOICES, default="other", db_index=True)
    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default="normal", db_index=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="open", db_index=True)
    channel = models.CharField(max_length=10, choices=CHANNEL_CHOICES, default="portal")
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="assigned_tickets")
    escalation_level = models.PositiveSmallIntegerField(default=0)
    network_incident = models.ForeignKey("network.NetworkIncident", on_delete=models.SET_NULL, null=True, blank=True)
    diagnostic_report = models.ForeignKey("quality.DiagnosticReport", on_delete=models.SET_NULL, null=True, blank=True)
    attachments = models.ManyToManyField("core.Attachment", blank=True)
    first_response_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    response_due_at = models.DateTimeField(null=True, blank=True)
    resolution_due_at = models.DateTimeField(null=True, blank=True)
    resolution_summary = models.TextField(blank=True)
    satisfaction_rating = models.PositiveSmallIntegerField(null=True, blank=True)
    satisfaction_comment = models.TextField(blank=True)
    contact_preference = models.CharField(max_length=10, blank=True, choices=[("", "Any"), ("call", "Phone call"), ("whatsapp", "WhatsApp"),
                                                                              ("sms", "SMS"), ("email", "Email")],
                                          help_text="How the customer prefers to be reached")
    sentiment = models.CharField(max_length=10, blank=True, help_text="AI feedback intelligence")

    def __str__(self):
        return f"{self.number} {self.subject}"


class TicketMessage(TimeStampedModel):
    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="messages")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    body = models.TextField()
    is_internal = models.BooleanField(default=False, help_text="Internal note, hidden from customer")
    is_ai = models.BooleanField(default=False)
    attachments = models.ManyToManyField("core.Attachment", blank=True)

    class Meta:
        ordering = ["created_at"]


class SLAPolicy(TimeStampedModel):
    priority = models.CharField(max_length=10, choices=Ticket.PRIORITY_CHOICES, unique=True)
    first_response_minutes = models.PositiveIntegerField()
    resolution_minutes = models.PositiveIntegerField()
    business_customers_factor = models.FloatField(default=0.5, help_text="Multiply targets for business priority support")


class ChatSession(TimeStampedModel):
    """Live chat queue between a customer and an agent (falls back from the AI assistant)."""

    STATUS_CHOICES = [("waiting", "Waiting for agent"), ("active", "Active"), ("closed", "Closed")]
    customer_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chat_sessions")
    agent = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="agent_chats")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="waiting", db_index=True)
    ticket = models.ForeignKey(Ticket, on_delete=models.SET_NULL, null=True, blank=True)
    topic = models.CharField(max_length=200, blank=True)
    ai_conversation = models.ForeignKey("ai.AIConversation", on_delete=models.SET_NULL, null=True, blank=True)


class ChatMessage(models.Model):
    session = models.ForeignKey(ChatSession, on_delete=models.CASCADE, related_name="messages")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


class InstallationRequest(TimeStampedModel):
    STATUS_CHOICES = [("submitted", "Submitted"), ("coverage_check", "Coverage check"), ("survey_scheduled", "Site survey scheduled"),
                      ("approved", "Approved"), ("scheduled", "Installation scheduled"), ("in_progress", "In progress"),
                      ("completed", "Completed"), ("not_feasible", "Not feasible"), ("cancelled", "Cancelled")]
    number = models.CharField(max_length=20, unique=True)
    customer = models.ForeignKey("customers.Customer", on_delete=models.CASCADE, related_name="installation_requests")
    location = models.ForeignKey("customers.ServiceLocation", on_delete=models.SET_NULL, null=True)
    package = models.ForeignKey("catalog.Product", on_delete=models.SET_NULL, null=True, blank=True)
    subscription = models.ForeignKey("subscriptions.Subscription", on_delete=models.SET_NULL, null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="submitted", db_index=True)
    coverage_result = models.JSONField(default=dict, blank=True)
    preliminary_assessment = models.JSONField(default=dict, blank=True, help_text="Smart installation estimator output")
    installation_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    fee_paid = models.BooleanField(default=False)
    preferred_date = models.DateField(null=True, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    customer_signed_off_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)


class WorkOrder(TimeStampedModel):
    TYPE_CHOICES = [("installation", "Installation"), ("site_survey", "Site survey"), ("repair", "Repair"),
                    ("maintenance", "Preventive maintenance"), ("inspection", "Router inspection"),
                    ("equipment_replacement", "Equipment replacement"), ("relocation", "Relocation"),
                    ("network_incident", "Network incident"), ("cctv_install", "CCTV installation"),
                    ("smart_home_install", "Smart home installation"), ("collection", "Equipment collection"),
                    ("fault", "Fault / outage"), ("billing", "Billing visit"), ("upgrade", "Upgrade")]
    STATUS_CHOICES = [("open", "Open"), ("scheduled", "Scheduled"), ("en_route", "En route"), ("on_site", "On site"),
                      ("completed", "Completed"), ("awaiting_parts", "Awaiting parts"), ("cancelled", "Cancelled")]
    number = models.CharField(max_length=20, unique=True)
    work_type = models.CharField(max_length=25, choices=TYPE_CHOICES, db_index=True)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default="open", db_index=True)
    priority = models.CharField(max_length=10, choices=Ticket.PRIORITY_CHOICES, default="normal")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    customer = models.ForeignKey("customers.Customer", on_delete=models.SET_NULL, null=True, blank=True, related_name="work_orders")
    location = models.ForeignKey("customers.ServiceLocation", on_delete=models.SET_NULL, null=True, blank=True)
    ticket = models.ForeignKey(Ticket, on_delete=models.SET_NULL, null=True, blank=True, related_name="work_orders")
    installation = models.ForeignKey(InstallationRequest, on_delete=models.SET_NULL, null=True, blank=True, related_name="work_orders")
    incident = models.ForeignKey("network.NetworkIncident", on_delete=models.SET_NULL, null=True, blank=True)
    router = models.ForeignKey("network.Router", on_delete=models.SET_NULL, null=True, blank=True)
    node = models.ForeignKey("network.DistributionNode", on_delete=models.SET_NULL, null=True, blank=True)
    technician = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="work_orders")
    scheduled_start = models.DateTimeField(null=True, blank=True, db_index=True)
    scheduled_end = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    checklist = models.JSONField(default=list, blank=True, help_text='[{"item": "...", "done": false}]')
    equipment_used = models.JSONField(default=list, blank=True)
    repair_notes = models.TextField(blank=True)
    completion_report = models.TextField(blank=True)
    signal_readings = models.JSONField(default=dict, blank=True)
    customer_confirmed_at = models.DateTimeField(null=True, blank=True)
    customer_signature_name = models.CharField(max_length=120, blank=True)
    # Proof the visit happened: the customer reads out a code sent to their phone (WhatsApp / app), or a manager closes
    # the job with a recorded reason.
    confirm_code_hash = models.CharField(max_length=128, blank=True)
    confirm_code_sent_at = models.DateTimeField(null=True, blank=True)
    confirm_code_sends = models.PositiveSmallIntegerField(default=0)
    confirm_attempts = models.PositiveSmallIntegerField(default=0)
    proof_override_reason = models.CharField(max_length=255, blank=True)
    fee = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    # Field ticket details (installations and faults, also for people not yet registered as customers)
    contact_name = models.CharField(max_length=120, blank=True)
    contact_phone = models.CharField(max_length=20, blank=True)
    area = models.CharField(max_length=150, blank=True, help_text="Estate / location")
    cable_meters = models.PositiveIntegerField(default=0, help_text="Cable used, in metres")
    onu_serial = models.CharField(max_length=60, blank=True)

    def __str__(self):
        return f"{self.number} {self.title}"


class WorkOrderPhoto(TimeStampedModel):
    work_order = models.ForeignKey(WorkOrder, on_delete=models.CASCADE, related_name="photos")
    image = models.ImageField(upload_to="workorders/%Y/%m/")
    caption = models.CharField(max_length=200, blank=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)


class MaintenanceSchedule(TimeStampedModel):
    name = models.CharField(max_length=150)
    work_type = models.CharField(max_length=25, choices=WorkOrder.TYPE_CHOICES, default="maintenance")
    router = models.ForeignKey("network.Router", on_delete=models.CASCADE, null=True, blank=True)
    node = models.ForeignKey("network.DistributionNode", on_delete=models.CASCADE, null=True, blank=True)
    interval_days = models.PositiveIntegerField(default=90)
    next_due = models.DateField()
    checklist_template = models.JSONField(default=list, blank=True)
    default_technician = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    notify_customers = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
