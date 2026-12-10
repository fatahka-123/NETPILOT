from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
for prefix, vs in [("blocked", views.BlockedBuyerViewSet), ("agents", views.VoucherAgentViewSet),
                   ("device-passes", views.DeviceBindingViewSet), ("compensations", views.CompensationRunViewSet),
                   ("sms-groups", views.SmsGroupViewSet), ("messages", views.MessageJobViewSet),
                   ("router-backups", views.RouterConfigBackupViewSet), ("fiber-nodes", views.FiberNodeViewSet),
                   ("fiber-routes", views.FiberRouteViewSet), ("onus", views.OpticalUnitViewSet),
                   ("acs-devices", views.ManagedDeviceViewSet), ("stock-movements", views.StockMovementViewSet),
                   ("purchase-orders", views.PurchaseOrderViewSet), ("assets", views.AssetViewSet), ("budgets", views.BudgetViewSet),
                   ("recurring-expenses", views.RecurringExpenseViewSet), ("shop-sales", views.ShopSaleViewSet),
                   ("quotes", views.QuoteViewSet), ("pay-profiles", views.StaffPayProfileViewSet),
                   ("salaries", views.SalaryPaymentViewSet), ("notes", views.StaffNoteViewSet),
                   ("recycle-bin", views.DeletedRecordViewSet), ("pages", views.SitePageViewSet),
                   ("sms-forwarders", views.SmsForwarderViewSet)]:
    router.register(prefix, vs)

urlpatterns = [
    path("loyalty/", views.LoyaltyView.as_view()),
    path("plan-options/", views.PlanOptionsView.as_view()),
    path("bulk/<str:kind>/", views.BulkView.as_view()),
    path("technicians/locations/", views.TechnicianLocationView.as_view()),
    path("sms-in/", views.SmsInView.as_view()),
    path("routers/<int:pk>/<str:tool>/", views.RouterToolsView.as_view()),
    path("lists/<str:view>/", views.CustomerListsView.as_view()),
    path("radius-log/", views.RadiusLogView.as_view()),
    path("reports/<str:name>/", views.ReportsView.as_view()),
    path("sessions/", views.MySessionsView.as_view()),
] + router.urls
