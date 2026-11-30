from apps.core.api import model_serializer

from .models import (Broadcast, Notification, NotificationDelivery, NotificationPreference, NotificationTemplate,
                     PushSubscription)

NotificationTemplateSerializer = model_serializer(NotificationTemplate)
NotificationSerializer = model_serializer(Notification, read_only=("user", "code", "category", "title", "body", "link"))
NotificationDeliverySerializer = model_serializer(NotificationDelivery)
NotificationPreferenceSerializer = model_serializer(NotificationPreference, read_only=("user",))
PushSubscriptionSerializer = model_serializer(PushSubscription, read_only=("user",))
BroadcastSerializer = model_serializer(Broadcast, read_only=("status", "created_by", "approved_by", "recipients", "sent_at"))
