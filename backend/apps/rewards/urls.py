from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("referrals", views.ReferralViewSet)
router.register("campaigns", views.CampaignViewSet)
router.register("rules", views.RewardRuleViewSet)
router.register("items", views.RewardItemViewSet)
router.register("points", views.PointsTransactionViewSet)
router.register("redemptions", views.RedemptionViewSet)
urlpatterns = [
    path("dashboard/", views.LoyaltyDashboardView.as_view()),
    path("referral-qr/", views.ReferralQRView.as_view()),
    path("redeem/", views.RedeemView.as_view()),
    path("report/", views.LoyaltyReportView.as_view()),
] + router.urls
