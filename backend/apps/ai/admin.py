from django.contrib import admin

from . import models

for m in (models.AIConversation, models.AIMessage, models.AIToolExecution, models.KnowledgeDocument, models.Forecast):
    admin.site.register(m)
