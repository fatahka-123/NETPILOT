from datetime import timedelta

from celery import shared_task
from django.utils import timezone


@shared_task
def reconcile_pending_payments():
    """Re-verify STK payments stuck in 'processing' and time out stale ones."""
    from .models import Payment
    from .services import verify_pending

    now = timezone.now()
    results = {}
    for pay in Payment.objects.filter(status="processing", created_at__lte=now - timedelta(minutes=2),
                                      created_at__gte=now - timedelta(days=2)):
        results[pay.reference] = verify_pending(pay)
    Payment.objects.filter(status__in=["processing", "pending"], created_at__lt=now - timedelta(days=2)).update(status="timeout")
    return results


@shared_task
def expire_wallet_credits():
    from .wallet import expire_credits

    return expire_credits()


@shared_task
def issue_recurring_invoices():
    """Clone recurring business invoices whose next_issue_date has arrived."""
    from datetime import date, timedelta as td

    from .models import Invoice, InvoiceLine
    from .services import next_invoice_number, recalc_invoice

    created = 0
    step = {"month": 30, "quarter": 91, "year": 365}
    for inv in Invoice.objects.filter(is_recurring=True, next_issue_date__lte=date.today()).exclude(status="void"):
        new = Invoice.objects.create(number=next_invoice_number(), customer=inv.customer, business_account=inv.business_account,
                                     status="issued", issue_date=date.today(),
                                     due_date=date.today() + (inv.due_date - inv.issue_date), currency=inv.currency,
                                     notes=inv.notes)
        for line in inv.lines.all():
            InvoiceLine.objects.create(invoice=new, description=line.description, product=line.product,
                                       quantity=line.quantity, unit_price=line.unit_price, tax_rate=line.tax_rate)
        recalc_invoice(new)
        inv.next_issue_date = inv.next_issue_date + td(days=step.get(inv.recurrence, 30))
        inv.save(update_fields=["next_issue_date"])
        created += 1
    return created
