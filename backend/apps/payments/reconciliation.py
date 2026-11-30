"""Payment reconciliation: re-verify pending STK payments and match an optional M-Pesa statement CSV."""
import csv
import io
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.utils import timezone

from .models import Payment, ReconciliationRun
from .services import verify_pending


def run_reconciliation(user, statement_file=None, days=2):
    now = timezone.now()
    run = ReconciliationRun.objects.create(started_by=user, period_start=now - timedelta(days=days), period_end=now)
    discrepancies = []
    pending = Payment.objects.filter(status="processing", created_at__gte=run.period_start)
    for p in pending:
        run.checked += 1
        if verify_pending(p) == "completed":
            run.resolved += 1
    stuck = Payment.objects.filter(status="completed", fulfilled_at__isnull=True, verified_at__gte=run.period_start)
    for p in stuck:
        discrepancies.append({"type": "unfulfilled", "reference": p.reference, "error": p.fulfilment_error})
    if statement_file:
        # Expected columns from M-Pesa org portal export: Receipt No., Completion Time, Paid In, ...
        reader = csv.DictReader(io.StringIO(statement_file.read().decode("utf-8-sig")))
        for row in reader:
            receipt = (row.get("Receipt No.") or row.get("Receipt No") or row.get("TransID") or "").strip()
            if not receipt:
                continue
            run.checked += 1
            try:
                amt = Decimal(str(row.get("Paid In") or row.get("Amount") or "0").replace(",", ""))
            except InvalidOperation:
                amt = Decimal(0)
            pay = Payment.objects.filter(mpesa_receipt=receipt).first()
            if pay and pay.amount == amt:
                run.matched += 1
            elif pay:
                discrepancies.append({"type": "amount_mismatch", "receipt": receipt, "statement": str(amt), "system": str(pay.amount)})
            elif amt > 0:
                run.unmatched += 1
                discrepancies.append({"type": "missing_in_system", "receipt": receipt, "amount": str(amt)})
    run.unmatched += Payment.objects.filter(status="unmatched", created_at__gte=run.period_start).count()
    run.discrepancies = discrepancies
    run.save()
    return run
