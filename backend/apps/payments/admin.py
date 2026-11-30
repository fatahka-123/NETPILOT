from django.contrib import admin

from . import models


@admin.register(models.Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("reference", "customer", "amount", "method", "status", "mpesa_receipt", "is_demo", "created_at")
    list_filter = ("status", "method", "purpose", "is_demo")
    search_fields = ("reference", "mpesa_receipt", "phone")
    readonly_fields = [f.name for f in models.Payment._meta.fields]


for m in (models.PaymentCallback, models.Invoice, models.Receipt, models.Refund, models.WalletTransaction,
          models.Supplier, models.Expense, models.ReconciliationRun):
    admin.site.register(m)
