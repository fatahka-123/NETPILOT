from django.contrib import admin

from . import models

for m in (models.LocalBusiness, models.Post, models.CommunityListing, models.Event, models.EventRegistration, models.Poll,
          models.Comment, models.BusinessReview, models.CommunityFeedback, models.ContentFlag):
    admin.site.register(m)
