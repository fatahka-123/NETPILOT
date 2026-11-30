from django.contrib import admin

from . import models


@admin.register(models.User)
class UserAdmin(admin.ModelAdmin):
    list_display = ("email", "first_name", "last_name", "role", "is_active", "date_joined")
    list_filter = ("role", "is_active")
    search_fields = ("email", "first_name", "last_name", "phone")
    exclude = ("password", "mfa_secret")


for m in (models.Role, models.EmployeeProfile, models.Department, models.Shift, models.LoginEvent, models.UserSession):
    admin.site.register(m)
