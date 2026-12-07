from datetime import timedelta

from celery import shared_task
from django.utils import timezone


@shared_task
def reconcile_pending_payments():
    """Re-verify STK payments still awaiting confirmation once the prompt has had time to finish, and close the ones
    Safaricom never answered for. Uses each payment's own environment and the configured timeout."""
    from .models import Payment
    from .mpesa_config import resolve
    from .services import NO_ANSWER, verify_pending

    now = timezone.now()
    wait = timedelta(minutes=resolve("live")["timeout_minutes"])
    results = {}
    for pay in Payment.objects.filter(status="processing", checkout_request_id__isnull=False,
                                      created_at__lte=now - wait, created_at__gte=now - timedelta(days=2)):
        results[pay.reference] = verify_pending(pay)
    # Prompts we stopped waiting on: if Safaricom now says they were paid, they complete (money is never lost).
    for pay in Payment.objects.filter(status="timeout", result_code=NO_ANSWER, checkout_request_id__isnull=False,
                                      created_at__gte=now - timedelta(minutes=30)):
        results[pay.reference] = verify_pending(pay)
    # A request Safaricom never acknowledged and no confirmation matched within 30 minutes: no prompt was paid.
    Payment.objects.filter(status="processing", fulfilment_error="unconfirmed_request",
                           created_at__lt=now - timedelta(minutes=30)).update(
        status="timeout", result_description="No confirmation from M-Pesa")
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


@shared_task
def retry_payment_provisioning():
    """Activation retries for paid payments whose router step failed (growing gaps; admins alerted)."""
    from .provisioning_state import retry_due

    return retry_due()
