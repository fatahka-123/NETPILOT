from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("inbox", views.NotificationViewSet)
router.register("templates", views.TemplateViewSet)
router.register("deliveries", views.DeliveryViewSet)
router.register("push-subscriptions", views.PushSubscriptionViewSet)
router.register("broadcasts", views.BroadcastViewSet)
urlpatterns = [path("preferences/", views.PreferenceView.as_view())] + router.urls
