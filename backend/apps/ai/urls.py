from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("conversations", views.ConversationViewSet)
router.register("tool-executions", views.ToolExecutionViewSet)
router.register("knowledge", views.KnowledgeDocumentViewSet)
router.register("forecasts", views.ForecastViewSet)
urlpatterns = [
    path("chat/", views.ChatView.as_view()),
    path("predictive/<str:kind>/", views.PredictiveView.as_view()),
] + router.urls
