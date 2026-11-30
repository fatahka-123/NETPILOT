from django.contrib import admin

from . import models

for m in (models.FamilyMember, models.HouseholdDevice, models.ContentFilterProfile, models.InternetSchedule, models.GuestPass,
          models.WiFiSettingsRequest, models.WiFiSurvey):
    admin.site.register(m)
