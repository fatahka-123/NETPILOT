from django.contrib import admin

from . import models

for m in (models.ContentPartner, models.ContentCategory, models.CatalogItem, models.WatchlistEntry, models.PartnerAccountLink,
          models.PromotionalPackage):
    admin.site.register(m)
