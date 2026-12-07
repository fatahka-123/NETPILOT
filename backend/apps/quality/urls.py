from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("servers", views.TestServerViewSet)
router.register("speed-tests", views.SpeedTestViewSet)
router.register("diagnostics", views.DiagnosticReportViewSet)
urlpatterns = [
    path("health-score/", views.HealthScoreView.as_view()),
    path("history/", views.PerformanceHistoryView.as_view()),
    path("speedtest/config/", views.SpeedTestConfigView.as_view()),
    path("speedtest/download/", views.SpeedTestDownloadView.as_view()),
    path("speedtest/upload/", views.SpeedTestUploadView.as_view()),
    path("speedtest/ping/", views.PingView.as_view()),
] + router.urls
