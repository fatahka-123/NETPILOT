from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
for prefix, vs in [("blocked", views.BlockedBuyerViewSet), ("agents", views.VoucherAgentViewSet),
                   ("device-passes", views.DeviceBindingViewSet), ("compensations", views.CompensationRunViewSet),
                   ("sms-groups", views.SmsGroupViewSet), ("messages", views.MessageJobViewSet),
                   ("router-backups", views.RouterConfigBackupViewSet), ("fiber-nodes", views.FiberNodeViewSet),
                   ("fiber-routes", views.FiberRouteViewSet), ("onus", views.OpticalUnitViewSet), ("olts", views.OLTViewSet),
                   ("acs-devices", views.ManagedDeviceViewSet), ("stock-movements", views.StockMovementViewSet),
                   ("purchase-orders", views.PurchaseOrderViewSet), ("assets", views.AssetViewSet), ("budgets", views.BudgetViewSet),
                   ("recurring-expenses", views.RecurringExpenseViewSet), ("shop-sales", views.ShopSaleViewSet),
                   ("quotes", views.QuoteViewSet), ("pay-profiles", views.StaffPayProfileViewSet),
                   ("salaries", views.SalaryPaymentViewSet), ("notes", views.StaffNoteViewSet),
                   ("recycle-bin", views.DeletedRecordViewSet), ("pages", views.SitePageViewSet),
                   ("sms-forwarders", views.SmsForwarderViewSet), ("fup-profiles", views.FupProfileViewSet)]:
    router.register(prefix, vs)
router.register("bulk-changes", views.BulkChangeViewSet)

urlpatterns = [
    path("loyalty/", views.LoyaltyView.as_view()),
    path("plan-options/", views.PlanOptionsView.as_view()),
    path("bulk/transfer-router/<str:step>/", views.TransferRouterView.as_view()),
    path("bulk/delete-all/", views.DeleteAllUsersView.as_view()),
    path("renewals/<str:kind>/", views.RenewalsView.as_view()),
    path("customer-map/", views.CustomerMapView.as_view()),
    path("customers/bulk/", views.CustomerBulkView.as_view()),
    path("bulk/<str:kind>/", views.BulkView.as_view()),
    path("technicians/locations/", views.TechnicianLocationView.as_view()),
    path("sms-in/", views.SmsInView.as_view()),
    path("routers/<int:pk>/<str:tool>/", views.RouterToolsView.as_view()),
    path("lists/<str:view>/", views.CustomerListsView.as_view()),
    path("wifi-codes/<str:code>/history/", views.WifiCodeHistoryView.as_view()),
    path("hotspot-pauses/", views.HotspotPausesView.as_view()),
    path("agent-sales/", views.AgentSalesView.as_view()),
    path("insights/<str:name>/", views.InsightsView.as_view()),
    path("devices/", views.DevicesView.as_view()),
    path("radius-log/", views.RadiusLogView.as_view()),
    path("reports/<str:name>/", views.ReportsView.as_view()),
    path("sessions/", views.MySessionsView.as_view()),
    path("auto-notifications/", views.AutoNotificationsView.as_view()),
    path("renew/<str:token>/", views.RenewView.as_view()),
    path("renew/<str:token>/payments/<int:pk>/", views.RenewStatusView.as_view()),
    path("voucher-bulk/", views.VoucherBulkView.as_view()),
    path("print-vouchers/", views.PrintVouchersView.as_view()),
    path("import-csv/", views.ImportCsvView.as_view()),
    path("self-install/", views.SelfInstallView.as_view()),
    path("install/<str:token>/", views.InstallScriptView.as_view()),
    path("router-expired/<int:pk>/", views.ExpiredCheckView.as_view()),
    path("router-managed/<int:pk>/", views.RouterManagedView.as_view()),
    path("leads/stats/", views.LeadStatsView.as_view()),
    path("leads/<int:pk>/convert/", views.LeadConvertView.as_view()),
    path("cleanup/", views.CleanupView.as_view()),
    path("access-points/refresh-ips/", views.ApRefreshView.as_view()),
    path("device-pass-tools/<str:tool>/", views.DevicePassToolsView.as_view()),
    path("users-directory/", views.UsersDirectoryView.as_view()),
    path("customers/form-options/", views.CustomerFormOptionsView.as_view()),
    path("customers/add/", views.CustomerAddView.as_view()),
    path("customers/duplicates/", views.CustomerDuplicatesView.as_view()),
    path("customers/<int:pk>/<str:action>/", views.CustomerActionView.as_view()),
    path("router-free-ips/<int:pk>/", views.RouterFreeIpsView.as_view()),
] + router.urls
