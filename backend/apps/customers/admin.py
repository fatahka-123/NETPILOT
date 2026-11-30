from django.contrib import admin

from . import models


@admin.register(models.Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ("account_number", "display_name", "customer_type", "status", "account_balance")
    list_filter = ("status", "customer_type")
    search_fields = ("account_number", "user__email", "user__phone", "business_name")


for m in (models.ServiceLocation, models.IdentityDocument, models.CustomerEquipment, models.CustomerNote):
    admin.site.register(m)
