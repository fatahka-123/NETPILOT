from django.contrib import admin

from . import models

for m in (models.Vendor, models.MarketCategory, models.Listing, models.Favorite, models.QuoteRequest, models.Inquiry, models.Order,
          models.Review, models.Dispute, models.VendorPayout, models.Advertisement):
    admin.site.register(m)
