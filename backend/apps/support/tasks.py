from datetime import timedelta

from celery import shared_task
from django.utils import timezone


@shared_task
def generate_maintenance_work_orders():
    from .models import MaintenanceSchedule
    from .services import create_work_order

    today = timezone.localdate()
    n = 0
    for s in MaintenanceSchedule.objects.filter(is_active=True, next_due__lte=today):
        wo = create_work_order(work_type=s.work_type, title=f"{s.name} (scheduled)", technician=s.default_technician,
                               router=s.router, node=s.node,
                               scheduled_start=timezone.now() + timedelta(days=1) if s.default_technician else None)
        if s.checklist_template:
            wo.checklist = [{"item": i, "done": False} for i in s.checklist_template]
            wo.save(update_fields=["checklist"])
        s.next_due = today + timedelta(days=s.interval_days)
        s.save(update_fields=["next_due"])
        n += 1
    return n


@shared_task
def escalate_sla_breaches():
    from .models import Ticket
    from .services import escalate

    now = timezone.now()
    n = 0
    for t in Ticket.objects.filter(first_response_at__isnull=True, response_due_at__lt=now, escalation_level=0) \
            .exclude(status__in=["resolved", "closed"]):
        escalate(t, None, "First-response SLA breached")
        n += 1
    try:  # resolution deadlines: escalate 30 minutes before, tell the owner's phone once a ticket is overdue
        from .desk import sla_watch

        n += sum(sla_watch(now).values())
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("sla watch failed")
    return n
