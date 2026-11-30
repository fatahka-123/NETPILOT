from django.urls import path

from . import views

urlpatterns = [
    path("executive/", views.ExecutiveDashboardView.as_view()),
    path("bi/", views.BusinessIntelligenceView.as_view()),
    path("reports/<str:kind>/", views.ReportView.as_view()),
]
