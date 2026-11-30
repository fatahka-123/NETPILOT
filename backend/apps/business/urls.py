from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("accounts", views.BusinessAccountViewSet)
router.register("admins", views.BusinessAdminViewSet)
router.register("branches", views.BranchViewSet)
router.register("employee-access", views.EmployeeAccessViewSet)
router.register("guest-networks", views.GuestNetworkViewSet)
router.register("productivity-services", views.ProductivityServiceViewSet)
router.register("service-requests", views.BusinessServiceRequestViewSet)
urlpatterns = router.urls
