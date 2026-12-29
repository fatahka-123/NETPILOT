"""What counts as income — one rule for the Dashboard, Money, Sales reports and Company progress, so they always agree.

- Only money that really came in: every paid payment, dated the day it was confirmed, less completed refunds.
- Paying with NetPilot credit isn't new money.
- Once only real money counts (core.live.real_money_required) the sample customers and the demo or sandbox payments
  that came with setup are left out.
- Amounts are only for staff who may see financial reports (finance.view)."""
from decimal import Decimal

from django.db.models import Count, DecimalField, F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce

from .models import Payment, Refund

PAID = ("completed", "partially_refunded", "refunded")
TEST_MONEY = Q(is_demo=True) | Q(environment__in=("demo", "sandbox"))
TEST_REFUND = Q(payment__is_demo=True) | Q(payment__environment__in=("demo", "sandbox"))


def can_see(user):
    return bool(user and user.has_code("finance.view"))


def show_samples():
    """True while the system is still a demonstration; False as soon as only real money counts."""
    from apps.core.live import real_money_required

    return not real_money_required()


def money_in(samples=None):
    """Paid payments with ``got_at`` (when the money was confirmed) and ``net`` (amount less refunds)."""
    back = (Refund.objects.filter(payment=OuterRef("pk"), status="completed").order_by().values("payment")
            .annotate(s=Sum("amount")).values("s"))
    qs = Payment.objects.filter(status__in=PAID).exclude(method="wallet")
    if not (show_samples() if samples is None else samples):
        qs = qs.exclude(TEST_MONEY)
    return qs.order_by().annotate(
        got_at=Coalesce("verified_at", "created_at"),
        net=F("amount") - Coalesce(Subquery(back), Value(Decimal(0)), output_field=DecimalField(max_digits=12, decimal_places=2)))


def sample_note(shown, money=True):
    """How much sample data there is, for the note that says whether it's counted."""
    from apps.customers.models import Customer

    t = Payment.objects.filter(status__in=PAID).filter(TEST_MONEY).exclude(method="wallet").aggregate(n=Count("id"), s=Sum("amount"))
    return {"shown": shown, "customers": Customer.objects.filter(is_demo=True).count(), "payments": t["n"],
            **({"amount": t["s"] or Decimal(0)} if money else {})}
