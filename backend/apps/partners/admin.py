from django.contrib import admin

from . import models

for m in (models.Partner, models.ResellerTier, models.Commission, models.Settlement, models.TrainingMaterial):
    admin.site.register(m)
