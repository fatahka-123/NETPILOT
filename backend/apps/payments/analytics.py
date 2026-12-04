"""Financial analytics for NetPilot Pay and the executive dashboard."""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate, TruncMonth
from django.utils import timezone

from .models import Expense, Payment, Refund


def financial_summary(days=30):
    now = timezone.now()
    since = now - timedelta(days=days)
    # "Today" is the business day in Nairobi, the same as every other dashboard (not midnight UTC = 3 a.m. here).
    today = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    done = Payment.objects.filter(status__in=["completed", "partially_refunded"])
    period = done.filter(verified_at__gte=since)
    attempts = Payment.objects.filter(created_at__gte=since, method="mpesa_stk")
    total_attempts = attempts.count()
    success = attempts.filter(status="completed").count()
    expenses = Expense.objects.filter(expense_date__gte=since.date()).aggregate(s=Sum("amount"))["s"] or Decimal(0)
    revenue = period.aggregate(s=Sum("amount"))["s"] or Decimal(0)
    refunds = Refund.objects.filter(status="completed", processed_at__gte=since).aggregate(s=Sum("amount"))["s"] or Decimal(0)
    from apps.subscriptions.models import Subscription

    mrr = Decimal(0)
    for s in Subscription.objects.filter(status__in=["active", "grace"]).select_related("package"):
        p = s.package
        factor = {"day": 30, "week": Decimal("4.345"), "month": 1, "quarter": Decimal(1) / 3, "year": Decimal(1) / 12,
                  "hour": 0, "once": 0}.get(p.billing_period, 1)
        mrr += Decimal(p.price) * Decimal(factor)
    from apps.payments.models import Invoice

    return {
        "period_days": days,
        "revenue": revenue,
        "daily_collections": done.filter(verified_at__gte=today).aggregate(s=Sum("amount"))["s"] or Decimal(0),
        "weekly_revenue": done.filter(verified_at__gte=now - timedelta(days=7)).aggregate(s=Sum("amount"))["s"] or Decimal(0),
        "monthly_recurring_revenue": mrr.quantize(Decimal("0.01")),
        "payment_success_rate": round(100 * success / total_attempts, 1) if total_attempts else None,
        "failed_payment_rate": round(100 * attempts.filter(status__in=["failed", "timeout", "cancelled"]).count() / total_attempts, 1) if total_attempts else None,
        "outstanding_invoices": Invoice.objects.filter(status__in=["issued", "partially_paid", "overdue"]).aggregate(
            s=Sum("total") - Sum("amount_paid"))["s"] or Decimal(0),
        "refunds": refunds,
        "refund_count": Refund.objects.filter(processed_at__gte=since).count(),
        "expenses": expenses,
        "net_operating_income": revenue - refunds - expenses,
        "by_method": list(period.values("method").annotate(total=Sum("amount"), count=Count("id")).order_by("-total")),
        "by_purpose": list(period.values("purpose").annotate(total=Sum("amount"), count=Count("id")).order_by("-total")),
        "by_package": list(period.exclude(product=None).values("product__name").annotate(total=Sum("amount"), count=Count("id")).order_by("-total")[:15]),
        "by_segment": list(period.exclude(customer=None).values("customer__customer_type").annotate(total=Sum("amount")).order_by("-total")),
        "by_location": list(period.exclude(customer__coverage_zone=None).values("customer__coverage_zone__name").annotate(total=Sum("amount")).order_by("-total")[:15]),
        "daily": [{"date": r["d"], "total": r["total"]} for r in
                  period.annotate(d=TruncDate("verified_at")).values("d").annotate(total=Sum("amount")).order_by("d")],
        "expenses_by_category": list(Expense.objects.filter(expense_date__gte=since.date()).values("category").annotate(total=Sum("amount")).order_by("-total")),
        "has_demo_data": Payment.objects.filter(is_demo=True).exists(),
    }


def cash_flow(months=12):
    since = timezone.now() - timedelta(days=31 * months)
    inflow = {r["m"].strftime("%Y-%m"): r["s"] for r in Payment.objects.filter(status="completed", verified_at__gte=since)
              .annotate(m=TruncMonth("verified_at")).values("m").annotate(s=Sum("amount"))}
    outflow = {r["m"].strftime("%Y-%m"): r["s"] for r in Expense.objects.filter(expense_date__gte=since.date())
               .annotate(m=TruncMonth("expense_date")).values("m").annotate(s=Sum("amount"))}
    months_list = sorted(set(inflow) | set(outflow))
    return [{"month": m, "inflow": inflow.get(m, 0), "outflow": outflow.get(m, 0),
             "net": (inflow.get(m) or 0) - (outflow.get(m) or 0)} for m in months_list]
