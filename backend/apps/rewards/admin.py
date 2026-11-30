from django.contrib import admin

from . import models

for m in (models.ReferralCode, models.Referral, models.Campaign, models.RewardRule, models.PointsTransaction, models.RewardItem,
          models.Redemption):
    admin.site.register(m)
