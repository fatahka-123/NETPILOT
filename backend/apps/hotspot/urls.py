from django.urls import path
from rest_framework.routers import DefaultRouter

from . import admin_api as A
from . import views

router = DefaultRouter()
router.register("locations", views.HotspotLocationViewSet)
router.register("voucher-batches", views.VoucherBatchViewSet)
router.register("vouchers", views.VoucherViewSet)
router.register("sessions", views.HotspotSessionViewSet)
router.register("voucher-stock", views.VoucherStockRuleViewSet)
urlpatterns = [
    path("portal/otp/", views.PortalOTPView.as_view()),
    path("portal/verify/", views.PortalVerifyView.as_view()),
    path("portal/purchase/", views.PortalPurchaseView.as_view()),
    path("portal/purchase/<int:pk>/", views.PortalPurchaseStatusView.as_view()),
    path("portal/purchase/<int:pk>/simulate/", views.PortalPurchaseSimulateView.as_view()),
    path("portal/login/", views.PortalLoginView.as_view()),
    path("portal/free/", views.PortalFreeAccessView.as_view()),
    path("portal/device-pass/", views.PortalDevicePassView.as_view()),
    path("portal/me/", views.PortalMeView.as_view()),
    path("portal/use-plan/", views.PortalUsePlanView.as_view()),
    path("portal/<slug:slug>/", views.PortalView.as_view()),
    path("me/", views.MyHotspotView.as_view()),
    path("voucher-report/", views.VoucherReportView.as_view()),
    path("voucher-report/<str:part>/", views.VoucherReportView.as_view()),
    path("shared-codes/", views.SharedCodesView.as_view()),
    path("admin/overview/", A.OverviewView.as_view()),
    path("admin/revenue/", A.RevenueView.as_view()),
    path("admin/payments/", A.PaymentsView.as_view()),
    path("admin/payments/<int:pk>/recheck/", A.PaymentRecheckView.as_view()),
    path("admin/subscribers/", A.SubscribersView.as_view()),
    path("admin/subscribers/<str:phone>/", A.SubscriberDetailView.as_view()),
    path("admin/sessions/", A.LiveSessionsView.as_view()),
    path("admin/sessions/<int:pk>/disconnect/", A.DisconnectView.as_view()),
    path("admin/expired/", A.ExpiredView.as_view()),
    path("admin/packages/", A.PackagesView.as_view()),
    path("admin/packages/<int:pk>/", A.PackageDetailView.as_view()),
    path("admin/monitoring/", A.MonitoringView.as_view()),
    path("admin/locations/setup/", A.LocationSetupView.as_view()),
    path("admin/locations/<int:pk>/router-script/", A.RouterScriptView.as_view()),
    path("admin/setup-checklist/", A.SetupChecklistView.as_view()),
] + router.urls
