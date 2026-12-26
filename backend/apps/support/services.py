import logging
from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from apps.core.audit import audit

from .models import InstallationRequest, SLAPolicy, Ticket, TicketMessage, WorkOrder

logger = logging.getLogger(__name__)

DEFAULT_SLA = {"urgent": (30, 240), "high": (60, 480), "normal": (240, 1440), "low": (480, 4320)}

CHECKLISTS = {
    "installation": ["Confirm customer identity & package", "Mount and align CPE", "Record signal readings",
                     "Configure router / Wi-Fi", "Verify PPPoE login", "Run speed test with customer",
                     "Explain portal & M-Pesa renewal", "Photograph installation", "Customer sign-off"],
    "site_survey": ["Check line of sight to AP", "Measure signal", "Identify mounting point", "Estimate cable length",
                    "Photograph site", "Record recommendation"],
    "maintenance": ["Inspect power & UPS", "Check cabling and connectors", "Check RouterOS version", "Backup config",
                    "Clean equipment", "Record readings"],
    "repair": ["Diagnose fault", "Replace/repair component", "Verify service restored", "Customer confirmation"],
}


def _seq(model, prefix):
    today = timezone.now().strftime("%y%m%d")
    n = model.objects.filter(number__startswith=f"{prefix}{today}").count() + 1
    return f"{prefix}{today}{n:04d}"


def sla_targets(priority, is_business=False):
    p = SLAPolicy.objects.filter(priority=priority).first()
    first, resolve = (p.first_response_minutes, p.resolution_minutes) if p else DEFAULT_SLA[priority]
    if is_business:
        factor = p.business_customers_factor if p else 0.5
        first, resolve = int(first * factor), int(resolve * factor)
    now = timezone.now()
    return now + timedelta(minutes=first), now + timedelta(minutes=resolve)


@transaction.atomic
def open_ticket(*, customer, subject, description, category="other", priority="normal", channel="portal", author=None,
                subscription=None, diagnostic_report=None, notify_customer=True):
    if customer and customer.customer_type == "business" and priority == "normal":
        priority = "high"
    resp_due, res_due = sla_targets(priority, bool(customer and customer.customer_type == "business"))
    # Link to an ongoing network incident in the customer's area, if any.
    incident = None
    if customer and category in ("no_internet", "slow", "intermittent"):
        from apps.network.models import NetworkIncident

        loc = customer.primary_location
        if loc and loc.coverage_zone_id:
            incident = NetworkIncident.objects.exclude(status="resolved").filter(affected_zones=loc.coverage_zone_id).first()
    t = Ticket.objects.create(number=_seq(Ticket, "TK"), customer=customer, subject=subject[:200], description=description,
                              category=category, priority=priority, channel=channel, subscription=subscription,
                              response_due_at=resp_due, resolution_due_at=res_due, network_incident=incident,
                              diagnostic_report=diagnostic_report)
    if not incident:
        try:  # also match an outage on the customer's own router, not only by area
            from .desk import ticket_outage_on_open

            incident = ticket_outage_on_open(t)
        except Exception:  # noqa: BLE001 — linking is a nicety; never block a ticket
            logger.exception("ticket outage link failed")
    auto_assign(t)
    if customer and notify_customer:
        from apps.notifications.services import notify

        notify(customer.user, "ticket_update", {"number": t.number, "status": "received",
                                                "message": f"Linked to ongoing incident {incident.reference}." if incident else ""},
               channels=["in_app", "whatsapp", "push"])
    audit("support.ticket_opened", target=t, actor=author)
    return t


def auto_assign(ticket):
    """Least-loaded on-duty support agent."""
    from apps.accounts.models import User

    agents = (User.objects.filter(is_active=True, role="support_agent")
              .annotate(load=Count("assigned_tickets", filter=~Q(assigned_tickets__status__in=["resolved", "closed"])))
              .order_by("load"))
    on_duty = agents.filter(employee__is_on_duty=True)
    agent = on_duty.first() or agents.first()
    if agent:
        ticket.assigned_to = agent
        ticket.status = "assigned"
        ticket.save(update_fields=["assigned_to", "status"])
    return agent


def add_message(ticket, author, body, internal=False, is_ai=False):
    msg = TicketMessage.objects.create(ticket=ticket, author=author, body=body, is_internal=internal, is_ai=is_ai)
    staff = author is not None and getattr(author, "is_staff_member", False)
    if staff and not internal and not ticket.first_response_at:
        ticket.first_response_at = timezone.now()
    if staff and not internal and ticket.status in ("open", "assigned"):
        ticket.status = "in_progress"
    if not staff and ticket.status == "awaiting_customer":
        ticket.status = "in_progress"
    ticket.save()
    if staff and not internal and ticket.customer:
        from apps.notifications.services import notify

        notify(ticket.customer.user, "ticket_update", {"number": ticket.number, "status": ticket.get_status_display(),
                                                       "message": body[:120]}, channels=["in_app", "whatsapp", "push"])
    return msg


def resolve_ticket(ticket, actor, summary):
    ticket.status = "resolved"
    ticket.resolved_at = timezone.now()
    ticket.resolution_summary = summary
    ticket.save()
    if ticket.customer:
        from apps.notifications.services import notify

        from .desk import rate_url

        ask = "" if ticket.satisfaction_rating else f"How did we do? Rate us 1-5 here: {rate_url(ticket)}"
        notify(ticket.customer.user, "ticket_update", {"number": ticket.number, "status": "resolved",
                                                       "message": ask}, channels=["in_app", "whatsapp", "push"])
    audit("support.ticket_resolved", target=ticket, actor=actor)


def escalate(ticket, actor, reason):
    ticket.escalation_level += 1
    ticket.status = "escalated"
    ticket.priority = {"low": "normal", "normal": "high", "high": "urgent"}.get(ticket.priority, "urgent")
    ticket.save()
    add_message(ticket, actor, f"Escalated (level {ticket.escalation_level}): {reason}", internal=True)
    from apps.notifications.services import notify_staff

    notify_staff("support.assign", "generic", {"title": f"Ticket {ticket.number} escalated", "body": reason}, channels=("in_app", "push"))
    audit("support.ticket_escalated", target=ticket, actor=actor, metadata={"reason": reason})


def create_work_order(*, work_type, title, customer=None, location=None, ticket=None, installation=None, technician=None,
                      scheduled_start=None, priority="normal", description="", **extra):
    wo = WorkOrder.objects.create(number=_seq(WorkOrder, "WO"), work_type=work_type, title=title, customer=customer,
                                  location=location, ticket=ticket, installation=installation, technician=technician,
                                  scheduled_start=scheduled_start, priority=priority, description=description,
                                  status="scheduled" if technician and scheduled_start else "open",
                                  checklist=[{"item": i, "done": False} for i in CHECKLISTS.get(work_type, CHECKLISTS["repair"])],
                                  **extra)
    if technician and customer and scheduled_start:
        from apps.notifications.services import notify

        notify(customer.user, "technician_appointment", {"technician": technician.get_full_name(), "job": title,
                                                         "when": timezone.localtime(scheduled_start).strftime("%a %d %b %H:%M")}, channels=["in_app", "whatsapp", "push"])
        notify(technician, "generic", {"title": f"New job {wo.number}", "body": title}, channels=["in_app", "whatsapp", "push"])
    return wo


def installation_closed(req, reason, by=None):
    """An installation won't happen (not feasible or cancelled): nobody is left waiting and no paid money is forgotten.

    Open jobs for it are cancelled (the technician is told), the customer is told why, and if they already paid for
    the plan the owner/finance get an alert to refund or offer another option."""
    from apps.notifications.services import notify

    for wo in req.work_orders.exclude(status__in=("completed", "cancelled")).select_related("technician"):
        wo.status = "cancelled"
        wo.save(update_fields=["status"])
        if wo.technician_id:
            notify(wo.technician, "generic", {"title": f"Job cancelled {wo.number}", "body": f"{wo.title}: {reason}"},
                   channels=["in_app", "whatsapp", "push"])
    if req.customer_id and getattr(by, "pk", None) != req.customer.user_id:
        notify(req.customer.user, "generic", {"title": f"Installation {req.number}", "body": reason}, channels=["in_app", "whatsapp", "push"])
    sub = req.subscription
    if sub is not None:
        from apps.payments.models import Payment

        paid = Payment.objects.filter(subscription=sub, status="completed").exclude(purpose="refund").order_by("-created_at").first()
        if paid is not None:
            from apps.core.operations import _alert

            _alert(f"money.install_closed_paid.{req.pk}", "critical", f"Paid customer won't be installed ({req.number})",
                   f"{req.customer} paid KES {paid.amount:,.0f} (receipt {paid.mpesa_receipt or paid.reference}) but the "
                   f"installation was closed: {reason} Refund them or offer another option in Admin → Payments.",
                   target=req.customer)


def installation_estimate(location, package=None):
    """Smart installation estimator (§23.14): preliminary, subject to technician confirmation."""
    from apps.coverage.services import check_coverage

    cov = check_coverage(location.latitude, location.longitude) if location.latitude else {"available": None}
    base_fee = 2500
    notes = []
    if cov.get("available") is False:
        return {"feasible": False, "coverage": cov, "notes": ["Location is outside current coverage — registered as demand."],
                "requires_technician_confirmation": True}
    dist = cov.get("distance_km")
    if dist and dist > 3:
        base_fee += 1500
        notes.append("Longer distance to access point may need a high-gain CPE.")
    if package is not None and getattr(package, "audience", "") == "business":
        base_fee += 2000
        notes.append("Business installations include a site survey.")
    return {"feasible": True if cov.get("available") else None, "coverage": cov, "estimated_fee": base_fee,
            "estimated_days": 2 if cov.get("available") else 5, "notes": notes,
            "requires_technician_confirmation": True,
            "disclaimer": "Preliminary estimate only. Final feasibility and pricing are confirmed by a technician."}


@transaction.atomic
def submit_installation(customer, location, package=None, preferred_date=None, notes=""):
    est = installation_estimate(location, package)
    req = InstallationRequest.objects.create(number=_seq(InstallationRequest, "IN"), customer=customer, location=location,
                                             package=package, preferred_date=preferred_date, notes=notes,
                                             coverage_result=est.get("coverage", {}), preliminary_assessment=est,
                                             installation_fee=est.get("estimated_fee", 0),
                                             status="coverage_check")
    if customer.status == "lead":
        customer.status = "pending_installation"
        customer.save(update_fields=["status"])
    from apps.notifications.services import notify, notify_staff

    notify(customer.user, "installation_update", {"number": req.number, "status": "received", "message": ""}, channels=["in_app", "whatsapp", "push"])
    notify_staff("fieldops.manage", "generic", {"title": f"New installation request {req.number}", "body": str(location)})
    return req


@transaction.atomic
def complete_work_order(wo, actor, report, signature_name=""):
    wo.status = "completed"
    wo.completed_at = timezone.now()
    wo.completion_report = report
    if signature_name:  # a typed name is a note; "confirmed" only comes from the customer's code
        wo.customer_signature_name = signature_name[:120]
    wo.save()
    if wo.installation_id:
        inst = wo.installation
        if wo.work_type == "installation":
            inst.status = "completed"
            inst.customer_signed_off_at = wo.customer_confirmed_at
            inst.save()
            c = inst.customer
            if c.status in ("lead", "pending_installation"):
                c.status = "active" if c.subscriptions.filter(status="active").exists() else "pending_installation"
                c.save(update_fields=["status"])
            # Subscriptions waiting for installation: activate if already prepaid, otherwise they become payable.
            from apps.subscriptions.services import start_paid_plan

            went_live = needs_payment = False
            for sub in c.subscriptions.filter(status="pending_installation"):
                prepaid = sub.payments.filter(status="completed", fulfilled_at__isnull=False).order_by("-verified_at").first()
                if prepaid:
                    start_paid_plan(sub, prepaid)  # the plan that was paid for, even if it was switched meanwhile
                    went_live = True
                else:
                    sub.status = "pending"
                    sub.save(update_fields=["status"])
                    needs_payment = True
            c.refresh_from_db()
            if c.status == "pending_installation" and went_live:
                c.status = "active"
                c.save(update_fields=["status"])
            from apps.notifications.services import notify

            message = ("Your connection is installed and your internet is now live — enjoy!" if went_live and not needs_payment
                       else "Your connection is installed. Pay via M-Pesa in the portal to go live.")
            notify(c.user, "installation_update", {"number": inst.number, "status": "completed", "message": message}, channels=["in_app", "whatsapp", "push"])
        elif wo.work_type == "site_survey":
            inst.status = "approved" if wo.signal_readings.get("feasible", True) else "not_feasible"
            inst.save()
    if wo.ticket_id and wo.ticket.status not in ("resolved", "closed"):
        resolve_ticket(wo.ticket, actor, f"Field visit {wo.number}: {report[:200]}")
    audit("fieldops.work_order_completed", target=wo, actor=actor)
    return wo
