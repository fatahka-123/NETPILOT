from django.urls import path
from rest_framework.routers import DefaultRouter

from . import mpesa_dashboard, mpesa_settings, views

router = DefaultRouter()
router.register("payments", views.PaymentViewSet)
router.register("callbacks", views.PaymentCallbackViewSet)
router.register("invoices", views.InvoiceViewSet)
router.register("receipts", views.ReceiptViewSet)
router.register("refunds", views.RefundViewSet)
router.register("wallet", views.WalletViewSet)
router.register("suppliers", views.SupplierViewSet)
router.register("expenses", views.ExpenseViewSet)
router.register("reconciliations", views.ReconciliationViewSet)

urlpatterns = [
    # Safaricom rejects C2B (Paybill) URLs containing words such as "mpesa" or "safaricom",
    # so callbacks are registered on a neutral path. The old path stays for in-flight requests.
    path("pay/notify/<str:kind>/<str:token>/", views.MpesaCallbackView.as_view(), name="mpesa-callback"),
    path("mpesa/callback/<str:kind>/<str:token>/", views.MpesaCallbackView.as_view(), name="mpesa-callback-legacy"),
    path("paybill/", views.PaybillInfoView.as_view()),
    path("mpesa-settings/", mpesa_settings.MpesaSettingsView.as_view()),
    path("mpesa-overview/", mpesa_dashboard.MpesaOverviewView.as_view()),
    path("mpesa-settings/<slug:action>/", mpesa_settings.MpesaSettingsTestView.as_view()),
    path("paybill/simulate/", views.PaybillSimulateView.as_view()),
    path("summary/", views.FinanceSummaryView.as_view()),
    path("cash-flow/", views.CashFlowView.as_view()),
    path("statement/", views.FinancialStatementView.as_view()),
    path("tools/<slug:tool>/", views.MoneyToolsView.as_view()),
] + router.urls
