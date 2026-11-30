from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("partners", views.ContentPartnerViewSet)
router.register("categories", views.ContentCategoryViewSet)
router.register("items", views.CatalogItemViewSet)
router.register("watchlist", views.WatchlistViewSet)
router.register("partner-links", views.PartnerAccountLinkViewSet)
router.register("packages", views.PromotionalPackageViewSet)
urlpatterns = [path("analytics/", views.EntertainmentAnalyticsView.as_view())] + router.urls
