"""Reward campaigns: their own rewards run only during the campaign and stop at 'Max rewards total'."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.customers.models import Customer
from apps.rewards import services
from apps.rewards.models import Campaign, PointsTransaction, RewardRule

pytestmark = pytest.mark.django_db


def _campaign(**kw):
    now = timezone.now()
    return Campaign.objects.create(name="Dec double", starts_at=now - timedelta(days=1), ends_at=now + timedelta(days=1),
                                   multiplier=Decimal(2), is_active=True, **kw)


def _rule(c):
    return RewardRule.objects.create(name="Campaign bonus", event="renewal", reward_type="points", value=50, is_active=True,
                                     campaign=c, min_amount=0)


def test_campaign_reward_stops_at_its_total_limit(seeded):
    c = _campaign(max_rewards_total=1)
    rule = _rule(c)
    a, b = Customer.objects.all()[:2]
    assert services._apply_rule(rule, a, "k1", "x") is not None
    assert services._apply_rule(rule, b, "k2", "x") is None  # limit of 1 reached
    assert PointsTransaction.objects.filter(rule=rule).count() == 1
    assert services._active_campaign_multiplier() == (Decimal(1), None)  # the double points stop too


def test_campaign_reward_does_nothing_after_the_campaign_ends(seeded):
    c = _campaign()
    c.ends_at = timezone.now() - timedelta(hours=1)
    c.save()
    rule = _rule(c)
    assert services._apply_rule(rule, Customer.objects.first(), "k3", "x") is None
