from django.contrib import admin

from . import models


@admin.register(models.Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ("customer", "package", "status", "expires_at")
    list_filter = ("status",)


for m in (models.SubscriptionEvent, models.ScheduledChange, models.CancellationRequest):
    admin.site.register(m)
