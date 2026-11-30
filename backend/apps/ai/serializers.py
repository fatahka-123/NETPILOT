from rest_framework import serializers

from apps.core.api import model_serializer

from .models import AIConversation, AIMessage, AIToolExecution, Forecast, KnowledgeDocument

AIMessageSerializer = model_serializer(AIMessage)
AIToolExecutionSerializer = model_serializer(AIToolExecution)
ForecastSerializer = model_serializer(Forecast)
KnowledgeDocumentSerializer = model_serializer(KnowledgeDocument, read_only=("helpful_votes", "unhelpful_votes"))


class AIConversationSerializer(serializers.ModelSerializer):
    messages = AIMessageSerializer(many=True, read_only=True)

    class Meta:
        model = AIConversation
        fields = "__all__"
        read_only_fields = ["user", "escalated_ticket", "provider_mode", "public_id", "is_demo"]


class ChatSerializer(serializers.Serializer):
    message = serializers.CharField(max_length=4000)
    assistant = serializers.ChoiceField(choices=["customer", "network", "business", "technician", "marketing", "learning", "career"],
                                        default="customer")
    conversation = serializers.IntegerField(required=False, allow_null=True)
