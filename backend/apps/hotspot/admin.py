from django.contrib import admin

from . import models

for m in (models.HotspotLocation, models.VoucherBatch, models.Voucher, models.HotspotPurchase, models.HotspotSession,
          models.HotspotGuest):
    admin.site.register(m)
