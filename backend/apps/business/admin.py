from django.contrib import admin

from . import models

for m in (models.BusinessAccount, models.BusinessAdmin, models.Branch, models.EmployeeAccess, models.GuestNetwork,
          models.ProductivityService, models.BusinessServiceRequest):
    admin.site.register(m)
