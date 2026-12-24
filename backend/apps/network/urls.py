from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("nodes", views.DistributionNodeViewSet)
router.register("starlink", views.StarlinkTerminalViewSet)
router.register("routers", views.RouterViewSet)
router.register("access-points", views.AccessPointViewSet)
router.register("ap-controllers", views.APControllerViewSet)
router.register("interfaces", views.NetworkInterfaceViewSet)
router.register("vlans", views.VLANViewSet)
router.register("subnets", views.SubnetViewSet)
router.register("pppoe", views.PPPoEAccountViewSet)
router.register("radius", views.RadiusAccountViewSet)
router.register("usage", views.UsageRecordViewSet)
router.register("connection-events", views.ConnectionEventViewSet)
router.register("alert-rules", views.AlertRuleViewSet)
router.register("alerts", views.NetworkAlertViewSet)
router.register("incidents", views.NetworkIncidentViewSet)
router.register("config-changes", views.ConfigChangeViewSet)
router.register("provisioning-jobs", views.ProvisioningJobViewSet)
router.register("agent-tokens", views.AgentTokenViewSet)
router.register("customer-routers", views.CustomerRouterViewSet, basename="customer-router")
router.register("config-templates", views.ConfigTemplateViewSet)
router.register("snmp-devices", views.SnmpDeviceViewSet)
router.register("site-jobs", views.SiteCommandViewSet)

urlpatterns = [
    path("overview/", views.OverviewView.as_view()),
    path("topology/", views.TopologyView.as_view()),
    path("reports/", views.NetworkReportView.as_view()),
    path("ingest/", views.AgentIngestView.as_view()),
    path("health-board/", views.HealthBoardView.as_view()),
    path("customer-routers/install/", views.TechRouterInstallView.as_view()),
    path("cpe/setup/", views.CPESetupView.as_view()),
    path("cpe/checkin/", views.CPECheckinView.as_view()),
    path("self-heal/", views.SelfHealView.as_view()),
    path("care/<slug:tool>/", views.NetworkCareView.as_view()),
    path("router-choices/", views.RouterChoicesView.as_view()),
    path("routers/<int:pk>/load-balance/", views.LoadBalanceView.as_view()),
    path("routers/<int:pk>/load-balance/<str:action>/", views.LoadBalanceView.as_view()),
    path("speed-check/", views.CustomerSpeedCheckView.as_view()),
    path("radius-server/", views.RadiusServerView.as_view()),
    path("radius-server/manage/<str:action>/", views.RadiusServerView.as_view()),
    path("radius-server/install.sh", views.RadiusServerPublicView.as_view(), {"action": "install.sh"}),
    path("radius-server/watchdog.sh", views.RadiusServerPublicView.as_view(), {"action": "watchdog.sh"}),
    path("radius-server/<str:action>/", views.RadiusServerPublicView.as_view()),
] + router.urls
