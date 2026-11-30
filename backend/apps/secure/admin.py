from django.contrib import admin

from . import models


@admin.register(models.Camera)
class CameraAdmin(admin.ModelAdmin):
    exclude = ("_stream_url",)


for m in (models.SecuritySite, models.SecurityDevice, models.SecurityEvent, models.CameraAccessGrant, models.CameraAccessLog,
          models.Recording, models.SecurityCheck, models.SecurityIncidentReport):
    admin.site.register(m)
