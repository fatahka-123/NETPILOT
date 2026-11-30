from django.contrib import admin

from . import models

for m in (models.NotificationTemplate, models.NotificationPreference, models.Notification, models.NotificationDelivery,
          models.Broadcast, models.PushSubscription):
    admin.site.register(m)
