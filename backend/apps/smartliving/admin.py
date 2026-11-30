from django.contrib import admin

from . import models


@admin.register(models.Property)
class PropertyAdmin(admin.ModelAdmin):
    exclude = ("_hub_token",)


for m in (models.PropertyMember, models.Room, models.SmartDevice, models.DeviceGroup, models.Automation, models.DeviceEvent):
    admin.site.register(m)
