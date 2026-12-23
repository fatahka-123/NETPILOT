from django.urls import path
from rest_framework.routers import DefaultRouter

from . import plans_api as P
from . import views

router = DefaultRouter()
router.register("products", views.ProductViewSet)
router.register("bundles", views.BundleViewSet)
router.register("promotions", views.PromotionViewSet)
urlpatterns = [
    path("plans/", P.PlansView.as_view()),
    path("plans/bulk/<str:action>/", P.PlansBulkView.as_view()),
    path("plans/bandwidth/", P.BandwidthView.as_view()),
    path("plans/bandwidth/<int:pk>/", P.BandwidthView.as_view()),
    path("plans/pools/", P.PoolsView.as_view()),
    path("plans/pools/<int:pk>/", P.PoolsView.as_view()),
    path("plans/settings/", P.PlanSettingsView.as_view()),
    path("plans/trials/", P.TrialsView.as_view()),
    path("plans/trial-profiles/", P.TrialProfilesView.as_view()),
    path("plans/trial-profiles/switch/", P.TrialProfilesView.as_view(), {"action": "router"}),
    path("plans/trial-profiles/<int:pk>/", P.TrialProfilesView.as_view()),
    path("plans/router-pools/", P.RouterPoolsView.as_view()),
    path("plans/options/", P.PlanOptionsBatchView.as_view()),
    path("plans/fup/", P.FupPlansView.as_view()),
    path("plans/social/", P.SocialView.as_view()),
    path("plans/sales/", P.PlanSalesView.as_view()),
    path("plans/price-history/", P.PriceHistoryView.as_view()),
    path("plans/price-history/<int:pk>/undo/", P.PriceHistoryView.as_view()),
    path("plans/bulk-price/", P.BulkPriceView.as_view()),
    path("plans/capacity/", P.CapacityView.as_view()),
    path("plans/<int:pk>/", P.PlanDetailView.as_view()),
    path("plans/<int:pk>/<str:action>/", P.PlanDetailView.as_view()),
] + router.urls
