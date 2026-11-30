from django.utils.text import slugify
from rest_framework import decorators, permissions, response, throttling, views
from rest_framework.exceptions import PermissionDenied

from apps.core.api import NetPilotViewSet
from apps.core.numbers import to_int

from . import predictive
from .assistants import chat
from .feedback import feedback_insights
from .knowledge import index_document, search
from .models import AIConversation, AIToolExecution, Forecast, KnowledgeDocument
from .serializers import (
    AIConversationSerializer,
    AIToolExecutionSerializer,
    ChatSerializer,
    ForecastSerializer,
    KnowledgeDocumentSerializer,
)

ASSISTANT_PERMS = {"customer": None, "learning": None, "career": None, "network": "ai.network", "business": "ai.business",
                   "technician": "ai.use_staff", "marketing": "notifications.manage"}


class AIThrottle(throttling.UserRateThrottle):
    rate = "30/min"


class ChatView(views.APIView):
    throttle_classes = [AIThrottle]

    def post(self, request):
        s = ChatSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        perm = ASSISTANT_PERMS[s.validated_data["assistant"]]
        if perm and not request.user.has_code(perm):
            raise PermissionDenied("You don't have access to this assistant.")
        return response.Response(chat(request.user, s.validated_data["assistant"], s.validated_data["message"],
                                      s.validated_data.get("conversation")))


class ConversationViewSet(NetPilotViewSet):
    queryset = AIConversation.objects.prefetch_related("messages")
    serializer_class = AIConversationSerializer
    module = "ai"
    owner_field = "user"
    owner_actions = {"list", "retrieve", "destroy"}
    view_code = "ai.manage"
    http_method_names = ["get", "delete"]

    def get_queryset(self):
        if self.request.user.has_code("ai.manage") and self.request.query_params.get("all"):
            return super().get_queryset()
        return AIConversation.objects.filter(user=self.request.user).prefetch_related("messages")


class ToolExecutionViewSet(NetPilotViewSet):
    queryset = AIToolExecution.objects.select_related("user")
    serializer_class = AIToolExecutionSerializer
    module = "ai"
    view_code = "audit.view"
    http_method_names = ["get"]
    filterset_fields = ["tool", "status", "requires_approval"]


class KnowledgeDocumentViewSet(NetPilotViewSet):
    queryset = KnowledgeDocument.objects.all()
    serializer_class = KnowledgeDocumentSerializer
    module = "ai"
    view_code = "ai.manage"
    public_actions = {"list", "retrieve", "search", "vote"}
    filterset_fields = ["category", "audience", "language"]
    search_fields = ["title", "content", "tags"]
    lookup_field = "slug"

    def public_queryset(self, qs):
        return qs.filter(is_published=True, audience="public")

    def get_queryset(self):
        user = self.request.user
        if user.is_authenticated and not user.has_code("ai.manage"):
            from .knowledge import audiences_for

            return KnowledgeDocument.objects.filter(is_published=True, audience__in=audiences_for(user))
        return super().get_queryset()

    def perform_create(self, serializer):
        doc = serializer.save(slug=serializer.validated_data.get("slug") or slugify(serializer.validated_data["title"])[:200])
        index_document(doc)

    def perform_update(self, serializer):
        index_document(serializer.save())

    @decorators.action(detail=False, methods=["get"], permission_classes=[permissions.AllowAny])
    def search(self, request):
        return response.Response({"results": search(request.query_params.get("q", ""), request.user)})

    @decorators.action(detail=True, methods=["post"], permission_classes=[permissions.AllowAny])
    def vote(self, request, slug=None):
        doc = self.get_object()
        field = "helpful_votes" if request.data.get("helpful", True) else "unhelpful_votes"
        KnowledgeDocument.objects.filter(pk=doc.pk).update(**{field: getattr(doc, field) + 1})
        return response.Response(status=204)


class ForecastViewSet(NetPilotViewSet):
    queryset = Forecast.objects.all()
    serializer_class = ForecastSerializer
    module = "ai"
    view_code = "ai.network"
    http_method_names = ["get"]
    filterset_fields = ["kind"]


class PredictiveView(views.APIView):
    def get(self, request, kind):
        u = request.user
        if kind in ("bandwidth", "anomalies") and not u.has_code("ai.network"):
            raise PermissionDenied()
        if kind in ("churn", "growth", "feedback") and not u.has_code("ai.business"):
            raise PermissionDenied()
        if kind == "bandwidth":
            return response.Response(predictive.bandwidth_forecast(to_int(request.query_params.get("days"), 30)))
        if kind == "anomalies":
            return response.Response(predictive.network_anomalies())
        if kind == "churn":
            return response.Response(predictive.churn_risk())
        if kind == "growth":
            return response.Response(predictive.growth_areas())
        if kind == "feedback":
            return response.Response(feedback_insights())
        return response.Response({"detail": "Unknown analysis"}, status=404)
