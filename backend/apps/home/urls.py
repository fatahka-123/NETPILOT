from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("family", views.FamilyMemberViewSet)
router.register("devices", views.HouseholdDeviceViewSet)
router.register("filters", views.ContentFilterViewSet)
router.register("schedules", views.InternetScheduleViewSet)
router.register("guest-passes", views.GuestPassViewSet)
router.register("wifi-requests", views.WiFiSettingsRequestViewSet)
router.register("wifi-surveys", views.WiFiSurveyViewSet)
urlpatterns = [path("guest-passes/check/", views.GuestPassCheckView.as_view())] + router.urls
