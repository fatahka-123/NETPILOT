from django.contrib import admin

from . import models

for m in (models.Tenant, models.CompanyProfile, models.SystemSetting, models.Announcement,
          models.DataRetentionPolicy, models.PrivacyRequest, models.Attachment):
    admin.site.register(m)


@admin.register(models.IntegrationConfig)
class IntegrationAdmin(admin.ModelAdmin):
    list_display = ("kind", "name", "mode", "status", "last_success_at")
    exclude = ("_secrets",)


@admin.register(models.AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "actor_label", "category", "action", "target_repr")
    list_filter = ("category",)
    search_fields = ("action", "actor_label", "target_repr")

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
