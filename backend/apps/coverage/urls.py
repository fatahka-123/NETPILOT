from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("zones", views.CoverageZoneViewSet)
router.register("demand", views.DemandRequestViewSet)
router.register("leads", views.LeadViewSet)
router.register("surveys", views.SiteSurveyViewSet)
router.register("projects", views.InfrastructureProjectViewSet)
router.register("inventory", views.InventoryItemViewSet)
urlpatterns = [
    path("check/", views.CoverageCheckView.as_view()),
    path("contact/", views.ContactView.as_view()),
    path("expansion/", views.ExpansionPlanningView.as_view()),
    path("map/", views.CoverageMapView.as_view()),
] + router.urls
