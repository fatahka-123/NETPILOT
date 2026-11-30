from django.contrib import admin

from . import models

for m in (models.SeekerProfile, models.Employer, models.JobListing, models.JobApplication, models.SavedJob, models.JobAlert,
          models.FreelanceService, models.ClientInquiry, models.JobReport):
    admin.site.register(m)
