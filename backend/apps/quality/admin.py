from django.contrib import admin

from . import models

for m in (models.TestServer, models.SpeedTest, models.DiagnosticReport, models.HealthScoreSnapshot):
    admin.site.register(m)
