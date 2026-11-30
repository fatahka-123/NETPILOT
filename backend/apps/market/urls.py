from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("vendors", views.VendorViewSet)
router.register("categories", views.MarketCategoryViewSet)
router.register("listings", views.ListingViewSet)
router.register("favorites", views.FavoriteViewSet)
router.register("quotes", views.QuoteRequestViewSet)
router.register("inquiries", views.InquiryViewSet)
router.register("orders", views.OrderViewSet)
router.register("reviews", views.ReviewViewSet)
router.register("disputes", views.DisputeViewSet)
router.register("payouts", views.VendorPayoutViewSet)
router.register("ads", views.AdvertisementViewSet)
urlpatterns = [path("stats/", views.MarketStatsView.as_view())] + router.urls
