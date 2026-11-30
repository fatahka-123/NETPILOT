from datetime import timedelta

from django.db.models import Count, Sum
from django.utils import timezone


def business_for_user(user):
    from .models import BusinessAccount

    acct = BusinessAccount.objects.filter(customer__user=user).first()
    if acct:
        return acct, "owner", None
    role = user.business_roles.select_related("business").first() if hasattr(user, "business_roles") else None
    if role:
        return role.business, role.role, list(role.branches.values_list("id", flat=True)) or None
    return None, None, None


def sla_report(business, days=30):
    from apps.network.models import NetworkIncident

    since = timezone.now() - timedelta(days=days)
    branches = business.branches.select_related("location")
    zones = [b.location.coverage_zone_id for b in branches if b.location and b.location.coverage_zone_id]
    incidents = NetworkIncident.objects.filter(started_at__gte=since, affected_zones__in=zones, is_planned=False).distinct()
    downtime_min = sum(((i.resolved_at or timezone.now()) - i.started_at).total_seconds() / 60 for i in incidents)
    period_min = days * 1440
    uptime = round(100 * (1 - downtime_min / period_min), 3) if period_min else None
    from apps.support.models import Ticket

    tickets = Ticket.objects.filter(customer=business.customer, created_at__gte=since)
    return {"period_days": days, "uptime_percent": uptime, "target": float(business.sla_uptime_target),
            "met": uptime is not None and uptime >= float(business.sla_uptime_target), "incidents": incidents.count(),
            "downtime_minutes": round(downtime_min), "tickets": tickets.count(),
            "method": "Uptime estimated from network incidents affecting the business's coverage zones."}


def business_dashboard(business, branch_ids=None):
    from apps.payments.models import Invoice

    branches = business.branches.all()
    if branch_ids:
        branches = branches.filter(id__in=branch_ids)
    out = []
    for b in branches.select_related("subscription__package"):
        sub = b.subscription
        out.append({"id": b.id, "name": b.name, "status": sub.status if sub else "no_service",
                    "package": sub.package.name if sub else None, "expires_at": sub.expires_at if sub else None,
                    "employees": b.employee_access.filter(is_active=True).count()})
    c = business.customer
    from apps.network.services import customer_usage_summary

    return {"company": business.company_name, "support_tier": business.support_tier, "branches": out,
            "usage": customer_usage_summary(c),
            "billing": {"outstanding": sum(i.balance for i in Invoice.objects.filter(customer=c, status__in=["issued", "partially_paid", "overdue"])),
                        "recent_payments": list(c.payments.filter(status="completed").values("amount", "verified_at", "mpesa_receipt")[:5])},
            "open_tickets": c.tickets.exclude(status__in=["resolved", "closed"]).count(),
            "equipment": list(c.equipment.values("equipment_type", "make", "model", "serial_number")),
            "sla": sla_report(business)}
