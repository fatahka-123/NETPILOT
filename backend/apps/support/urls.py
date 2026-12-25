from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("tickets", views.TicketViewSet)
router.register("sla-policies", views.SLAPolicyViewSet)
router.register("chats", views.ChatSessionViewSet)
router.register("installations", views.InstallationRequestViewSet)
router.register("work-orders", views.WorkOrderViewSet)
router.register("maintenance-schedules", views.MaintenanceScheduleViewSet)
urlpatterns = [path("analytics/", views.SupportAnalyticsView.as_view()),
               path("rate/<str:token>/", views.RateTicketView.as_view())] + router.urls
