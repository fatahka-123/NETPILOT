from django.contrib import admin

from . import models

for m in (models.StoragePlan, models.StorageAccount, models.Folder, models.StoredFile, models.Share, models.TeamMember,
          models.BackupJob):
    admin.site.register(m)
