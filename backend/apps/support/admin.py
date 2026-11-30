from django.contrib import admin

from . import models

for m in (models.Ticket, models.TicketMessage, models.SLAPolicy, models.ChatSession, models.InstallationRequest,
          models.WorkOrder, models.WorkOrderPhoto, models.MaintenanceSchedule):
    admin.site.register(m)
