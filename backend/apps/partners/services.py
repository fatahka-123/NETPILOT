from datetime import date
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Sum

from apps.core.audit import audit

from .models import Commission, Settlement


def record_commission(payment):
    c = payment.customer
    partner = c.partner if c else None
    if not partner or partner.status != "active" or payment.purpose not in ("subscription", "renewal"):
        return None
    months_since = (payment.created_at.date() - c.created_at.date()).days // 30
    if months_since > partner.recurring_commission_months:
        return None
    pct = partner.tier.commission_percent if partner.tier else partner.commission_percent
    try:
        with transaction.atomic():
            return Commission.objects.create(partner=partner, payment=payment, source="subscription", base_amount=payment.amount,
                                             percent=pct, amount=(payment.amount * pct / 100).quantize(Decimal("0.01")))
    except IntegrityError:
        return None


def record_hotspot_commission(purchase, payment):
    partner = purchase.location.partner
    if not partner or partner.status != "active":
        return None
    pct = purchase.location.commission_percent
    try:
        with transaction.atomic():
            return Commission.objects.create(partner=partner, payment=payment, source="hotspot", base_amount=payment.amount,
                                             percent=pct, amount=(payment.amount * pct / 100).quantize(Decimal("0.01")))
    except IntegrityError:
        return None


@transaction.atomic
def build_settlement(partner, period_start: date, period_end: date, actor):
    comms = Commission.objects.select_for_update().filter(partner=partner, status__in=["pending", "approved"], settlement=None,
                                                          created_at__date__gte=period_start, created_at__date__lte=period_end)
    total = comms.aggregate(s=Sum("amount"))["s"] or Decimal(0)
    s = Settlement.objects.create(partner=partner, period_start=period_start, period_end=period_end, total=total)
    comms.update(settlement=s, status="approved")
    audit("partners.settlement_built", category="payment", target=s, actor=actor, metadata={"total": str(total)})
    return s
