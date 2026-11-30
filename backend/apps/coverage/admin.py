from django.contrib import admin

from . import models

for m in (models.CoverageZone, models.ServiceDemandRequest, models.Lead, models.SiteSurvey, models.InfrastructureProject,
          models.InventoryItem):
    admin.site.register(m)
