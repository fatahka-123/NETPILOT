from datetime import timedelta

from django.db.models import Avg, Count, F, Q
from django.db.models.functions import TruncWeek
from django.utils import timezone

from .models import Ticket, WorkOrder


def _avg_minutes(qs, start, end):
    vals = [(getattr(t, end) - getattr(t, start)).total_seconds() / 60 for t in qs if getattr(t, end) and getattr(t, start)]
    return round(sum(vals) / len(vals), 1) if vals else None


def support_summary(days=30):
    since = timezone.now() - timedelta(days=days)
    qs = Ticket.objects.filter(created_at__gte=since)
    resolved = qs.filter(resolved_at__isnull=False)
    return {
        "opened": qs.count(), "resolved": resolved.count(),
        "open_now": Ticket.objects.exclude(status__in=["resolved", "closed"]).count(),
        "avg_first_response_min": _avg_minutes(qs.exclude(first_response_at=None), "created_at", "first_response_at"),
        "avg_resolution_min": _avg_minutes(resolved, "created_at", "resolved_at"),
        "sla_breaches": qs.filter(Q(first_response_at__gt=F("response_due_at")) | Q(resolved_at__gt=F("resolution_due_at"))).count(),
        "csat": qs.exclude(satisfaction_rating=None).aggregate(a=Avg("satisfaction_rating"))["a"],
        "by_category": list(qs.values("category").annotate(n=Count("id")).order_by("-n")),
        "network_related": qs.filter(category__in=["no_internet", "slow", "intermittent"]).count(),
        "by_channel": list(qs.values("channel").annotate(n=Count("id")).order_by("-n")),
        "installations": {
            "completed": WorkOrder.objects.filter(work_type="installation", completed_at__gte=since).count(),
            "outstanding": WorkOrder.objects.filter(work_type="installation").exclude(status__in=["completed", "cancelled"]).count(),
        },
        "csat_trend": list(qs.exclude(satisfaction_rating=None).annotate(week=TruncWeek("created_at"))
                           .values("week").annotate(avg=Avg("satisfaction_rating")).order_by("week")),
    }


def staff_performance(user, days=30):
    since = timezone.now() - timedelta(days=days)
    tickets = Ticket.objects.filter(assigned_to=user, created_at__gte=since)
    jobs = WorkOrder.objects.filter(technician=user, created_at__gte=since)
    return {
        "tickets_assigned": tickets.count(),
        "tickets_resolved": tickets.filter(resolved_at__isnull=False).count(),
        "avg_resolution_min": _avg_minutes(tickets.filter(resolved_at__isnull=False), "created_at", "resolved_at"),
        "csat": tickets.exclude(satisfaction_rating=None).aggregate(a=Avg("satisfaction_rating"))["a"],
        "jobs_completed": jobs.filter(status="completed").count(),
        "jobs_outstanding": jobs.exclude(status__in=["completed", "cancelled"]).count(),
    }


def technician_workload():
    from apps.accounts.models import User

    out = []
    for u in User.objects.filter(role="field_technician", is_active=True):
        p = staff_performance(u)
        out.append({"technician": u.get_full_name() or u.email, "id": u.id, **p})
    return out
