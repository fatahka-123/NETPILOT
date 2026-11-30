from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel

ASSISTANT_CHOICES = [("customer", "Customer assistant"), ("network", "Network assistant"), ("business", "Business assistant"),
                     ("technician", "Technician assistant"), ("learning", "Academy learning assistant"),
                     ("career", "Career assistant"), ("marketing", "Marketing assistant")]


class AIConversation(TimeStampedModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ai_conversations")
    assistant = models.CharField(max_length=15, choices=ASSISTANT_CHOICES, default="customer")
    title = models.CharField(max_length=200, blank=True)
    escalated_ticket = models.ForeignKey("support.Ticket", on_delete=models.SET_NULL, null=True, blank=True)
    provider_mode = models.CharField(max_length=10, default="demo")


class AIMessage(TimeStampedModel):
    conversation = models.ForeignKey(AIConversation, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=10, choices=[("user", "User"), ("assistant", "Assistant"), ("tool", "Tool")])
    content = models.TextField()
    tool_calls = models.JSONField(default=list, blank=True)
    citations = models.JSONField(default=list, blank=True)
    tokens_in = models.PositiveIntegerField(default=0)
    tokens_out = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["created_at"]


class AIToolExecution(TimeStampedModel):
    """Every tool the AI calls is logged. High-impact tools only create proposals that need human approval."""

    STATUS_CHOICES = [("completed", "Completed (read-only)"), ("executed", "Executed (permitted workflow)"),
                      ("proposed", "Proposed — awaiting approval"), ("approved", "Approved"), ("rejected", "Rejected"),
                      ("denied", "Denied — insufficient permission"), ("error", "Error")]
    conversation = models.ForeignKey(AIConversation, on_delete=models.CASCADE, related_name="tool_executions", null=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    tool = models.CharField(max_length=60)
    arguments = models.JSONField(default=dict)
    result_summary = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES)
    requires_approval = models.BooleanField(default=False)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    linked_object = models.CharField(max_length=100, blank=True)


class KnowledgeDocument(TimeStampedModel):
    CATEGORY_CHOICES = [("faq", "FAQ"), ("technical", "Technical documentation"), ("manual", "Equipment manual"),
                        ("procedure", "Support procedure"), ("sop", "Internal operating procedure"),
                        ("guide", "Customer guide"), ("policy", "Policy")]
    AUDIENCE_CHOICES = [("public", "Public / customers"), ("staff", "Staff only"), ("technician", "Technicians")]
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True)
    category = models.CharField(max_length=15, choices=CATEGORY_CHOICES, db_index=True)
    audience = models.CharField(max_length=12, choices=AUDIENCE_CHOICES, default="public")
    content = models.TextField(help_text="Markdown")
    tags = models.JSONField(default=list, blank=True)
    video_url = models.URLField(blank=True)
    is_published = models.BooleanField(default=True)
    helpful_votes = models.PositiveIntegerField(default=0)
    unhelpful_votes = models.PositiveIntegerField(default=0)
    language = models.CharField(max_length=5, default="en")

    def __str__(self):
        return self.title


class KnowledgeChunk(models.Model):
    document = models.ForeignKey(KnowledgeDocument, on_delete=models.CASCADE, related_name="chunks")
    position = models.PositiveIntegerField()
    text = models.TextField()
    terms = models.JSONField(default=dict, help_text="term frequencies for lexical retrieval")
    embedding = models.JSONField(null=True, blank=True, help_text="Optional vector from an embeddings provider")

    class Meta:
        ordering = ["document", "position"]


class Forecast(TimeStampedModel):
    KIND_CHOICES = [("bandwidth", "Bandwidth demand"), ("peak_hours", "Peak usage periods"), ("subscribers", "Subscriber growth"),
                    ("capacity", "Infrastructure requirement"), ("churn", "Churn risk"), ("growth_areas", "Growth areas")]
    kind = models.CharField(max_length=15, choices=KIND_CHOICES, db_index=True)
    scope = models.CharField(max_length=100, default="network")
    horizon_days = models.PositiveIntegerField(default=30)
    method = models.CharField(max_length=100)
    result = models.JSONField(default=dict)
    data_points_used = models.PositiveIntegerField(default=0)
    is_based_on_simulated_data = models.BooleanField(default=False)
