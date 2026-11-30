from django.contrib import admin

from . import models

for m in (models.Product, models.InternetPackage, models.Bundle, models.Promotion, models.PromotionRedemption):
    admin.site.register(m)
