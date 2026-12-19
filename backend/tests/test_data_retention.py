"""Data retention policies are applied daily; legally kept records are never removed."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.ai.models import AIConversation
from apps.core.models import DataRetentionPolicy
from apps.core.retention import enforce_retention
from apps.payments.models import Payment

pytestmark = pytest.mark.django_db


def test_old_ai_chats_go_and_payments_stay(seeded):
    from apps.accounts.models import User

    DataRetentionPolicy.objects.update_or_create(data_type="ai_conversations", defaults={"retention_days": 60})
    DataRetentionPolicy.objects.update_or_create(data_type="payment_records", defaults={"retention_days": 1})
    u = User.objects.get(email="customer@demo.netpilot.co.ke")
    old = AIConversation.objects.create(user=u, title="old")
    new = AIConversation.objects.create(user=u, title="new")
    AIConversation.objects.filter(pk=old.pk).update(updated_at=timezone.now() - timedelta(days=90))
    payments = Payment.objects.count()
    Payment.objects.update(created_at=timezone.now() - timedelta(days=400))
    report = enforce_retention()
    assert not AIConversation.objects.filter(pk=old.pk).exists() and AIConversation.objects.filter(pk=new.pk).exists()
    assert Payment.objects.count() == payments and "payment_records" not in report


def test_a_tiny_number_of_days_never_wipes_recent_data(seeded):
    from apps.accounts.models import User

    DataRetentionPolicy.objects.update_or_create(data_type="ai_conversations", defaults={"retention_days": 1})
    u = User.objects.get(email="customer@demo.netpilot.co.ke")
    c = AIConversation.objects.create(user=u, title="last week")
    AIConversation.objects.filter(pk=c.pk).update(updated_at=timezone.now() - timedelta(days=7))
    enforce_retention()
    assert AIConversation.objects.filter(pk=c.pk).exists()  # minimum 30 days
