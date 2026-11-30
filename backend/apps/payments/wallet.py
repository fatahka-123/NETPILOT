"""Promotional-credit wallet (FIFO spending, expiry). Not a stored-value e-money product."""
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.audit import audit

from .models import WalletTransaction


def wallet_balance(customer):
    now = timezone.now()
    return WalletTransaction.objects.filter(customer=customer, amount__gt=0, remaining__gt=0).filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=now)).aggregate(s=Sum("remaining"))["s"] or Decimal(0)


@transaction.atomic
def add_credit(customer, amount, source, description, *, reference="", expires_at=None, created_by=None, idempotency_key=None):
    amount = Decimal(amount)
    if amount <= 0:
        raise ValidationError("Credit must be positive.")
    if idempotency_key and WalletTransaction.objects.filter(idempotency_key=idempotency_key).exists():
        return WalletTransaction.objects.get(idempotency_key=idempotency_key)
    tx = WalletTransaction.objects.create(customer=customer, source=source, amount=amount, remaining=amount,
                                          description=description[:255], reference=reference, expires_at=expires_at,
                                          created_by=created_by, idempotency_key=idempotency_key)
    audit("wallet.credit", category="payment", target=customer, actor=created_by,
          metadata={"amount": str(amount), "source": source, "tx": tx.pk})
    return tx


@transaction.atomic
def spend_credit(customer, amount, description, *, reference=""):
    amount = Decimal(amount)
    now = timezone.now()
    credits = WalletTransaction.objects.select_for_update().filter(customer=customer, amount__gt=0, remaining__gt=0).filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=now)).order_by("expires_at", "created_at")
    if sum(c.remaining for c in credits) < amount:
        raise ValidationError("Insufficient credit balance.")
    left = amount
    for c in credits:
        take = min(c.remaining, left)
        c.remaining -= take
        c.save(update_fields=["remaining"])
        left -= take
        if left <= 0:
            break
    return WalletTransaction.objects.create(customer=customer, source="spend", amount=-amount, description=description[:255],
                                            reference=reference)


def expire_credits():
    now = timezone.now()
    n = 0
    for c in WalletTransaction.objects.filter(amount__gt=0, remaining__gt=0, expires_at__lte=now):
        WalletTransaction.objects.create(customer=c.customer, source="expiry", amount=-c.remaining,
                                         description=f"Expired: {c.description}"[:255], reference=f"exp-{c.pk}")
        c.remaining = 0
        c.save(update_fields=["remaining"])
        n += 1
    return n
