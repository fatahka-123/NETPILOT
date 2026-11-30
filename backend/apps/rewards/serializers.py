from apps.core.api import model_serializer

from .models import Campaign, PointsTransaction, Redemption, Referral, ReferralCode, RewardItem, RewardRule

ReferralCodeSerializer = model_serializer(ReferralCode)
ReferralSerializer = model_serializer(Referral)
CampaignSerializer = model_serializer(Campaign)
RewardRuleSerializer = model_serializer(RewardRule)
PointsTransactionSerializer = model_serializer(PointsTransaction, exclude=["idempotency_key"])
RewardItemSerializer = model_serializer(RewardItem)
RedemptionSerializer = model_serializer(Redemption)
