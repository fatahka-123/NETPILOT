from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("sites", views.SecuritySiteViewSet)
router.register("cameras", views.CameraViewSet)
router.register("devices", views.SecurityDeviceViewSet)
router.register("events", views.SecurityEventViewSet)
router.register("access-grants", views.CameraAccessGrantViewSet)
router.register("recordings", views.RecordingViewSet)
router.register("incident-reports", views.SecurityIncidentReportViewSet)
urlpatterns = [
    path("check/", views.SecurityCheckView.as_view()),
    path("webhook/", views.SecurityWebhookView.as_view()),
] + router.urls
