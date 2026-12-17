from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("company", views.CompanyProfileViewSet)
router.register("settings", views.SystemSettingViewSet)
router.register("integrations", views.IntegrationConfigViewSet)
router.register("integration-logs", views.IntegrationLogViewSet)
router.register("audit-logs", views.AuditLogViewSet)
router.register("security-alerts", views.SecurityAlertViewSet, basename="security-alert")
router.register("firewall", views.FirewallBanViewSet, basename="firewall")
router.register("announcements", views.AnnouncementViewSet)
router.register("retention-policies", views.DataRetentionPolicyViewSet)
router.register("privacy-requests", views.PrivacyRequestViewSet)
router.register("attachments", views.AttachmentViewSet)
router.register("testimonials", views.TestimonialViewSet)
router.register("search", views.SearchViewSet, basename="search")
from django.urls import path

urlpatterns = router.urls + [path("go-live/", views.GoLiveView.as_view()), path("inbox/", views.InboxView.as_view())]
