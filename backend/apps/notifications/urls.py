from django.urls import path
from rest_framework.routers import DefaultRouter

from . import telegram_views, views, whatsapp_views

router = DefaultRouter()
router.register("inbox", views.NotificationViewSet)
router.register("templates", views.TemplateViewSet)
router.register("deliveries", views.DeliveryViewSet)
router.register("push-subscriptions", views.PushSubscriptionViewSet)
router.register("broadcasts", views.BroadcastViewSet)
router.register("whatsapp/conversations", whatsapp_views.ConversationViewSet, basename="whatsapp-conversation")
urlpatterns = [
    path("preferences/", views.PreferenceView.as_view()),
    path("whatsapp/webhook/", whatsapp_views.WebhookView.as_view()),
    path("whatsapp/link/", whatsapp_views.CustomerLinkView.as_view()),
    path("whatsapp/settings/", whatsapp_views.SettingsView.as_view()),
    path("whatsapp/simulate/", whatsapp_views.SimulateView.as_view()),
    path("telegram/webhook/", telegram_views.WebhookView.as_view()),
    path("telegram/settings/", telegram_views.SettingsView.as_view()),
    path("telegram/link/", telegram_views.LinkView.as_view()),
] + router.urls
