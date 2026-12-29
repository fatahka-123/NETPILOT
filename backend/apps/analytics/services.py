"""Executive dashboard and business intelligence (Admin Command Centre §01.A and §23.8)."""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone


def executive_dashboard(show_money=True):
    """Business overview. Sample data is left out once only real money counts; ``show_money=False`` leaves income out."""
    from apps.customers.models import Customer
    from apps.network.monitoring import network_overview
    from apps.payments.analytics import financial_summary
    from apps.payments.income import show_samples
    from apps.subscriptions.models import Subscription
    from apps.support.models import InstallationRequest, Ticket

    now = timezone.now()
    month = now - timedelta(days=30)
    fin = financial_summary(30)
    keep = show_samples()
    subs = Subscription.objects.all() if keep else Subscription.objects.filter(customer__is_demo=False)
    customers = Customer.objects.all() if keep else Customer.objects.filter(is_demo=False)
    growth = list(customers.filter(created_at__gte=now - timedelta(days=365)).annotate(m=TruncMonth("created_at"))
                  .values("m").annotate(n=Count("id")).order_by("m"))
    renewals = list(subs.filter(events__event__in=["extended", "auto_renewed_from_credit"], events__created_at__gte=now - timedelta(days=365))
                    .annotate(m=TruncMonth("events__created_at")).values("m").annotate(n=Count("id")).order_by("m"))
    active_start = subs.filter(starts_at__lte=month).filter(Q(expires_at__gte=month)).count()
    churned = subs.filter(status__in=["expired", "cancelled"], expires_at__gte=month, expires_at__lte=now).count()
    return {
        "customers": {"total": customers.count(), "new_30d": customers.filter(created_at__gte=month).count(),
                      "suspended": customers.filter(status="suspended").count()},
        "subscriptions": {"active": subs.filter(status="active").count(), "grace": subs.filter(status="grace").count(),
                          "suspended": subs.filter(status="suspended").count(), "expired": subs.filter(status="expired").count()},
        "money_visible": show_money,
        "revenue": None if not show_money else {"daily": fin["daily_collections"], "weekly": fin["weekly_revenue"], "monthly": fin["revenue"],
                    "mrr": fin["monthly_recurring_revenue"], "outstanding": fin["outstanding_invoices"], "expenses": fin["expenses"],
                    "net_operating_income": fin["net_operating_income"], "by_package": fin["by_package"],
                    "by_location": fin["by_location"], "by_method": fin["by_method"], "daily_series": fin["daily"]},
        "churn": {"churned_30d": churned, "rate_percent": round(100 * churned / active_start, 1) if active_start else None},
        "growth": [{"month": g["m"].strftime("%Y-%m"), "new_customers": g["n"]} for g in growth],
        "renewal_trend": [{"month": r["m"].strftime("%Y-%m"), "renewals": r["n"]} for r in renewals],
        "network": network_overview(hide_samples=not keep),
        "support": {"pending_tickets": Ticket.objects.exclude(status__in=["resolved", "closed"]).count(),
                    "pending_installations": InstallationRequest.objects.exclude(status__in=["completed", "cancelled", "not_feasible"]).count()},
        "has_demo_data": keep and (fin["has_demo_data"] or Customer.objects.filter(is_demo=True).exists()),
        "generated_at": now,
    }


def business_intelligence(days=90):
    from apps.customers.models import Customer
    from apps.payments.models import Expense, Payment
    from apps.subscriptions.models import Subscription
    from apps.support.analytics import support_summary

    now = timezone.now()
    since = now - timedelta(days=days)
    new_customers = Customer.objects.filter(created_at__gte=since).count()
    marketing = Expense.objects.filter(category="marketing", expense_date__gte=since.date()).aggregate(s=Sum("amount"))["s"] or Decimal(0)
    paying = Payment.objects.filter(status="completed", verified_at__gte=since).exclude(customer=None)
    revenue = paying.aggregate(s=Sum("amount"))["s"] or Decimal(0)
    payers = paying.values("customer").distinct().count()
    months = Decimal(days) / Decimal(30)
    arpu = (revenue / payers / months).quantize(Decimal("0.01")) if payers else None
    active_start = Subscription.objects.filter(starts_at__lte=since, expires_at__gte=since).values("customer").distinct().count()
    churned = Customer.objects.filter(status__in=["expired", "closed"], subscriptions__expires_at__gte=since).distinct().count()
    monthly_churn = (Decimal(churned) / Decimal(active_start) / months) if active_start else None
    lifetime_months = (1 / monthly_churn) if monthly_churn else None
    profit = {}
    for row in paying.exclude(product=None).values("product__category").annotate(rev=Sum("amount")):
        profit[row["product__category"]] = {"revenue": row["rev"]}
    upstream = Expense.objects.filter(category="upstream", expense_date__gte=since.date()).aggregate(s=Sum("amount"))["s"] or Decimal(0)
    if "internet" in profit:
        profit["internet"]["direct_costs"] = upstream
        profit["internet"]["gross_margin"] = profit["internet"]["revenue"] - upstream
    from apps.catalog.models import PromotionRedemption
    from apps.notifications.models import Broadcast

    campaigns = [{"campaign": b.title, "recipients": b.recipients, "sent_at": b.sent_at,
                  "payments_within_7d": Payment.objects.filter(status="completed", verified_at__gte=b.sent_at,
                                                               verified_at__lte=b.sent_at + timedelta(days=7),
                                                               customer__user__notifications__code="new_offer").distinct().count()}
                 for b in Broadcast.objects.filter(status="sent", is_marketing=True, sent_at__gte=since)]
    return {
        "period_days": days,
        "customer_acquisition_cost": (marketing / new_customers).quantize(Decimal("0.01")) if new_customers else None,
        "new_customers": new_customers, "marketing_spend": marketing,
        "revenue_per_subscriber_monthly": arpu,
        "monthly_churn_rate_percent": round(float(monthly_churn) * 100, 2) if monthly_churn is not None else None,
        "customer_lifetime_value_estimate": (arpu * lifetime_months).quantize(Decimal("0.01")) if arpu and lifetime_months else None,
        "ltv_method": "ARPU × expected lifetime (1 / monthly churn). Estimate — improves with more history.",
        "service_profitability": profit,
        "promotions": list(PromotionRedemption.objects.filter(created_at__gte=since).values("promotion__code")
                           .annotate(uses=Count("id"), discount=Sum("discount_amount"))),
        "marketing_campaigns": campaigns,
        "support": support_summary(min(days, 90)),
    }
