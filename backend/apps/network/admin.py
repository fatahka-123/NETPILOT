from django.contrib import admin

from . import models


@admin.register(models.Router)
class RouterAdmin(admin.ModelAdmin):
    list_display = ("name", "role", "host", "status", "last_seen_at")
    exclude = ("_api_password",)


@admin.register(models.PPPoEAccount)
class PPPoEAdmin(admin.ModelAdmin):
    list_display = ("username", "profile", "is_enabled", "sync_status")
    exclude = ("_password",)


for m in (models.DistributionNode, models.StarlinkTerminal, models.AccessPoint, models.VLAN, models.Subnet,
          models.NetworkAlert, models.NetworkIncident, models.ConfigChange, models.ProvisioningJob, models.AlertRule):
    admin.site.register(m)
