from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("properties", views.PropertyViewSet)
router.register("members", views.PropertyMemberViewSet)
router.register("rooms", views.RoomViewSet)
router.register("devices", views.SmartDeviceViewSet)
router.register("groups", views.DeviceGroupViewSet)
router.register("automations", views.AutomationViewSet)
urlpatterns = [path("hub-webhook/", views.HubWebhookView.as_view())] + router.urls
