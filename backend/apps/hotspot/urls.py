from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("locations", views.HotspotLocationViewSet)
router.register("voucher-batches", views.VoucherBatchViewSet)
router.register("vouchers", views.VoucherViewSet)
router.register("sessions", views.HotspotSessionViewSet)
urlpatterns = [
    path("portal/otp/", views.PortalOTPView.as_view()),
    path("portal/verify/", views.PortalVerifyView.as_view()),
    path("portal/purchase/", views.PortalPurchaseView.as_view()),
    path("portal/purchase/<int:pk>/", views.PortalPurchaseStatusView.as_view()),
    path("portal/purchase/<int:pk>/simulate/", views.PortalPurchaseSimulateView.as_view()),
    path("portal/login/", views.PortalLoginView.as_view()),
    path("portal/free/", views.PortalFreeAccessView.as_view()),
    path("portal/<slug:slug>/", views.PortalView.as_view()),
    path("me/", views.MyHotspotView.as_view()),
] + router.urls
