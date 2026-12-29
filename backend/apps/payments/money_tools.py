"""Money tools: daily cash-up, overdue invoice reminders, profit by area, and the M-Pesa statement check.

Nothing here moves money by itself or messages anyone by itself: reminders go only when a finance person picks the
invoices and presses send, and a statement line is credited only when someone chooses the customer and confirms.
"""
import csv
import io
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.audit import audit

from .models import CashCount, Expense, Invoice, Payment, ReconciliationRun

DONE = ("completed", "partially_refunded")


def _need(user, code):
    if not user.has_code(code):
        raise PermissionDenied("You don't have access to this.")


def _money(v):
    try:
        return Decimal(str(v).replace(",", "").replace("KES", "").replace("Ksh", "").strip() or "0")
    except InvalidOperation:
        return Decimal(0)


def _name(u):
    return (u.get_full_name() or u.email) if u else "—"


# ------------------------------------------------------------------------------------------------ cash-up
def _expected_cash(day):
    """Cash each staff member took on `day`: cash payments they recorded plus the cash part of their shop sales."""
    out = defaultdict(lambda: {"payments": 0, "payments_total": Decimal(0), "shop_total": Decimal(0), "bank_total": Decimal(0)})
    for p in (Payment.objects.filter(verification_method="staff_recorded", status__in=DONE, verified_at__date=day,
                                     initiated_by__isnull=False).values("initiated_by", "method").annotate(n=Count("id"), s=Sum("amount"))):
        r = out[p["initiated_by"]]
        if p["method"] == "cash":
            r["payments"] += p["n"]
            r["payments_total"] += p["s"] or 0
        else:
            r["bank_total"] += p["s"] or 0
    try:
        from apps.ops.models import ShopSale

        for s in (ShopSale.objects.filter(created_at__date=day, cashier__isnull=False).exclude(status="void")
                  .values("cashier").annotate(s=Sum("cash_amount"))):
            out[s["cashier"]]["shop_total"] += s["s"] or 0
    except ImportError:  # pragma: no cover
        pass
    return out


def cash_up(day):
    from django.contrib.auth import get_user_model

    exp = _expected_cash(day)
    counts = {c.staff_id: c for c in CashCount.objects.filter(day=day).select_related("counted_by")}
    users = {u.pk: u for u in get_user_model().objects.filter(pk__in=set(exp) | set(counts))}
    rows = []
    for uid in sorted(set(exp) | set(counts), key=lambda i: _name(users.get(i)).lower()):
        e = exp.get(uid) or {"payments": 0, "payments_total": Decimal(0), "shop_total": Decimal(0), "bank_total": Decimal(0)}
        expected = e["payments_total"] + e["shop_total"]
        c = counts.get(uid)
        diff = (c.counted - expected) if c else None
        rows.append({"staff_id": uid, "staff": _name(users.get(uid)), "cash_payments": e["payments"],
                     "cash_from_payments": e["payments_total"], "cash_from_shop": e["shop_total"], "bank": e["bank_total"],
                     "expected": expected, "counted": c.counted if c else None, "difference": diff,
                     "state": "not_counted" if c is None else "balanced" if diff == 0 else "short" if diff < 0 else "over",
                     "note": c.note if c else "", "counted_by": _name(c.counted_by) if c else ""})
    tot = lambda k: sum((r[k] or 0 for r in rows), Decimal(0))  # noqa: E731
    return {"day": day, "rows": rows, "expected": tot("expected"), "counted": tot("counted"),
            "short": sum((-r["difference"] for r in rows if r["difference"] is not None and r["difference"] < 0), Decimal(0)),
            "not_counted": sum(1 for r in rows if r["state"] == "not_counted")}


def save_cash_count(day, staff_id, counted, note, by):
    """Record what a staff member handed in. Someone else counts it (the owner may count their own)."""
    from django.contrib.auth import get_user_model

    from apps.ops.services import is_owner

    _need(by, "finance.manage")
    if day > timezone.localdate():
        raise ValidationError({"day": "You can't cash up a day that hasn't happened yet."})
    staff = get_user_model().objects.filter(pk=staff_id).first() if str(staff_id).isdigit() else None
    if staff is None:
        raise ValidationError({"staff": "Choose the staff member."})
    if staff.pk == by.pk and not is_owner(by):
        raise PermissionDenied("Someone else must count the cash you collected.")
    counted = _money(counted)
    if counted < 0:
        raise ValidationError({"counted": "Enter the cash handed in."})
    e = _expected_cash(day).get(staff.pk) or {}
    expected = (e.get("payments_total") or Decimal(0)) + (e.get("shop_total") or Decimal(0))
    c, created = CashCount.objects.update_or_create(day=day, staff=staff, defaults={
        "counted": counted, "expected": expected, "note": str(note or "")[:255], "counted_by": by})
    audit("finance.cash_counted", category="payment", target=c, actor=by,
          metadata={"day": str(day), "staff": _name(staff), "expected": str(expected), "counted": str(counted),
                    "difference": str(counted - expected), "changed": not created})
    return c


# ------------------------------------------------------------------------------------------------ overdue invoices
REMIND_CHANNELS = ("whatsapp", "sms", "telegram")
REMIND_TEXT = ("Hi {name}, invoice {number} has KES {balance} unpaid (due {due}). Please pay by M-Pesa Paybill "
               "{paybill}, account {account}. Thank you — NetPilot")
REMIND_GAP = timedelta(hours=20)


def overdue_invoices():
    today = timezone.localdate()
    qs = (Invoice.objects.filter(status__in=("issued", "partially_paid", "overdue"), due_date__lt=today)
          .select_related("customer__user").order_by("due_date"))
    rows = []
    for i in qs[:1000]:
        bal = i.total - i.amount_paid
        if bal <= 0:
            continue
        c = i.customer
        rows.append({"id": i.pk, "number": i.number, "customer_id": c.pk, "customer": c.display_name, "account": c.account_number,
                     "phone": c.user.phone, "total": i.total, "balance": bal, "due_date": i.due_date,
                     "days_overdue": (today - i.due_date).days, "last_reminded_at": i.last_reminded_at})
    return {"rows": rows, "count": len(rows), "owed": sum((r["balance"] for r in rows), Decimal(0)), "text": REMIND_TEXT}


def remind_invoices(ids, channel, text, by):
    from apps.notifications.models import NotificationDelivery
    from apps.notifications.services import deliver
    from apps.notifications.telegram import chat_id_for

    from .mpesa_config import business_number

    _need(by, "finance.manage")
    channel = channel or "whatsapp"
    if channel not in REMIND_CHANNELS:
        raise ValidationError({"channel": "Choose WhatsApp, SMS or Telegram."})
    ids = [int(i) for i in (ids or []) if str(i).isdigit()][:500]
    if not ids:
        raise ValidationError("Tick at least one invoice.")
    text = (text or "").strip() or REMIND_TEXT
    paybill = business_number() or "—"
    now = timezone.now()
    out = {"sent": 0, "failed": 0, "skipped": 0, "problems": []}
    for i in Invoice.objects.filter(pk__in=ids).select_related("customer__user"):
        c, bal = i.customer, i.total - i.amount_paid
        if i.status in ("draft", "paid", "void") or bal <= 0:
            out["skipped"] += 1
            out["problems"].append(f"{i.number}: nothing owed")
            continue
        if i.last_reminded_at and now - i.last_reminded_at < REMIND_GAP:
            out["skipped"] += 1
            out["problems"].append(f"{i.number}: already reminded today")
            continue
        dest = chat_id_for(c.user) if channel == "telegram" else c.user.phone
        if not dest:
            out["skipped"] += 1
            out["problems"].append(f"{i.number}: {'not on Telegram' if channel == 'telegram' else 'no phone number'}")
            continue
        body = (text.replace("{name}", c.user.first_name or c.display_name).replace("{number}", i.number)
                .replace("{balance}", f"{bal:,.0f}").replace("{total}", f"{i.total:,.0f}")
                .replace("{due}", i.due_date.strftime("%d %b %Y")).replace("{paybill}", str(paybill))
                .replace("{account}", c.account_number))[:1000]
        d = deliver(NotificationDelivery.objects.create(user=c.user, channel=channel, code="invoice_overdue", destination=dest,
                                                       subject=f"Invoice {i.number}", body=body, status="queued"))
        if d.status in ("sent", "simulated", "delivered"):
            out["sent"] += 1
            Invoice.objects.filter(pk=i.pk).update(last_reminded_at=now, status="overdue" if i.status == "issued" else i.status)
        else:
            out["failed"] += 1
            out["problems"].append(f"{i.number}: {d.error or d.status}"[:160])
    audit("finance.invoice_reminders", category="payment", actor=by, metadata={"channel": channel, **{k: out[k] for k in ("sent", "failed", "skipped")}})
    out["problems"] = out["problems"][:20]
    return out


# ------------------------------------------------------------------------------------------------ profit by area
def profit_by_area(days=30):
    days = max(1, min(int(days or 30), 366))
    since = timezone.now() - timedelta(days=days)
    from apps.network.models import Router

    routers = {r.pk: r for r in Router.objects.select_related("node")}
    by_router = defaultdict(Decimal)
    from .income import money_in, show_samples

    keep = show_samples()
    for p in (money_in(keep).filter(got_at__gte=since)  # less refunds: money given back isn't profit
              .values("subscription__router", "hotspot_purchase__location__router").annotate(s=Sum("net"))):
        by_router[p["subscription__router"] or p["hotspot_purchase__location__router"]] += p["s"] or 0
    costs = {e["node"]: e["s"] or Decimal(0) for e in
             Expense.objects.filter(expense_date__gte=since.date(), **({} if keep else {"is_demo": False})).values("node").annotate(s=Sum("amount"))}
    areas = {}

    def area(key, name):
        return areas.setdefault(key, {"area_id": key, "area": name, "routers": [], "revenue": Decimal(0), "costs": Decimal(0)})

    router_rows = []
    for rid, rev in by_router.items():
        r = routers.get(rid)
        a = area(r.node_id, r.node.name) if r and r.node_id else area(None, "Not linked to an area")
        a["revenue"] += rev
        name = r.name if r else "No router (invoices, shop, other)"
        a["routers"].append(name)
        router_rows.append({"router_id": rid, "router": name, "area": a["area"], "revenue": rev})
    from apps.network.models import DistributionNode

    names = dict(DistributionNode.objects.values_list("pk", "name"))
    for node, amt in costs.items():
        a = area(node, names.get(node, "Area")) if node else area("shared", "Shared costs (no area)")
        a["costs"] += amt
    rows = []
    for a in areas.values():
        a["profit"] = a["revenue"] - a["costs"]
        a["margin"] = round(float(a["profit"] / a["revenue"] * 100), 1) if a["revenue"] else None
        a["routers"] = sorted(set(a["routers"]))
        rows.append(a)
    rows.sort(key=lambda a: (a["area_id"] in (None, "shared"), -a["profit"]))
    router_rows.sort(key=lambda r: -r["revenue"])
    rev, cost = sum((a["revenue"] for a in rows), Decimal(0)), sum((a["costs"] for a in rows), Decimal(0))
    return {"days": days, "areas": rows, "routers": router_rows, "revenue": rev, "costs": cost, "profit": rev - cost}


# ------------------------------------------------------------------------------------------------ M-Pesa statement
HEAD = {"receipt": ("receipt no.", "receipt no", "receipt", "transid", "transaction id"),
        "time": ("completion time", "initiation time", "transaction date", "date", "time"),
        "paid_in": ("paid in", "credit", "amount"),
        "withdrawn": ("withdrawn", "debit", "paid out"),
        "details": ("details", "description"),
        "other": ("other party info", "other party", "opposite party"),
        "account": ("a/c no.", "a/c no", "account no.", "account", "bill ref number", "billrefnumber")}


def _table(upload):
    """Rows of the statement as lists of strings, from an M-Pesa CSV or Excel export."""
    name = (getattr(upload, "name", "") or "").lower()
    raw = upload.read()
    if len(raw) > 5 * 1024 * 1024:
        raise ValidationError({"statement": "That file is over 5 MB. Export a shorter period."})
    if name.endswith((".xlsx", ".xlsm")) or raw[:2] == b"PK":
        try:
            import openpyxl

            ws = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True).active
            return [["" if v is None else (v.strftime("%Y-%m-%d %H:%M:%S") if isinstance(v, datetime) else str(v)) for v in row]
                    for row in ws.iter_rows(values_only=True)]
        except Exception as e:  # noqa: BLE001
            raise ValidationError({"statement": f"Couldn't read that Excel file ({e.__class__.__name__})."})
    if raw[:4] == b"%PDF":
        raise ValidationError({"statement": "That's a PDF. On the M-Pesa business portal export the statement as Excel or CSV."})
    for enc in ("utf-8-sig", "cp1252"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    return list(csv.reader(io.StringIO(text)))


def parse_statement(upload):
    table = _table(upload)
    head_i, cols = None, {}
    for i, row in enumerate(table[:40]):
        low = [str(c).strip().lower() for c in row]
        found = {}
        for key, names in HEAD.items():
            for n in names:
                if n in low and low.index(n) not in found.values():
                    found[key] = low.index(n)
                    break
        if "receipt" in found and "paid_in" in found:
            head_i, cols = i, found
            break
    if head_i is None:
        raise ValidationError({"statement": "Couldn't find the 'Receipt No.' and 'Paid In' columns. Export the statement "
                                            "from the M-Pesa business portal as Excel or CSV and upload it unchanged."})
    out, seen = [], set()
    for row in table[head_i + 1:]:
        g = lambda k: str(row[cols[k]]).strip() if k in cols and cols[k] < len(row) else ""  # noqa: E731
        receipt, paid = g("receipt").upper(), _money(g("paid_in"))
        if not receipt or paid <= 0 or receipt in seen or _money(g("withdrawn")) > 0:
            continue
        seen.add(receipt)
        when = None
        for fmt in ("%Y-%m-%d %H:%M:%S", "%d-%m-%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%Y-%m-%d %H:%M", "%d-%m-%Y %H:%M"):
            try:
                when = timezone.make_aware(datetime.strptime(g("time"), fmt))
                break
            except ValueError:
                continue
        out.append({"receipt": receipt, "time": when.isoformat() if when else g("time"), "amount": str(paid),
                    "details": (g("details") + " " + g("other")).strip()[:160], "account": g("account")[:40]})
    if not out:
        raise ValidationError({"statement": "No money-in lines found in that statement."})
    return out


def _guess_customer(line):
    from apps.customers.models import Customer

    acc = (line.get("account") or "").strip().upper()
    if acc:
        c = Customer.objects.filter(account_number__iexact=acc).first()
        if c:
            return c
    import re

    m = re.search(r"(?:254|0)(7\d{8}|1\d{8})", (line.get("details") or "").replace(" ", ""))
    if m:
        tail = m.group(1)
        return Customer.objects.filter(Q(user__phone__endswith=tail)).first()
    return None


def check_statement(upload, by):
    """Compare every money-in line on the M-Pesa statement with NetPilot, both ways."""
    _need(by, "payments.manage")
    lines = parse_statement(upload)
    receipts = {ln["receipt"] for ln in lines}
    pays = {p.mpesa_receipt.upper(): p for p in Payment.objects.filter(mpesa_receipt__in=receipts).select_related("customer")}
    rows, disc = [], []
    for ln in lines:
        p = pays.get(ln["receipt"])
        if p and p.amount == Decimal(ln["amount"]):
            rows.append({**ln, "state": "matched", "payment_id": p.pk, "customer": p.customer.account_number if p.customer else ""})
        elif p:
            rows.append({**ln, "state": "amount_mismatch", "payment_id": p.pk, "system_amount": str(p.amount),
                         "customer": p.customer.account_number if p.customer else ""})
            disc.append({"type": "amount_mismatch", "receipt": ln["receipt"], "statement": ln["amount"], "system": str(p.amount)})
        else:
            c = _guess_customer(ln)
            rows.append({**ln, "state": "missing", "suggested_customer_id": c.pk if c else None,
                         "suggested_customer": f"{c.account_number} · {c.display_name}" if c else ""})
            disc.append({"type": "missing_in_system", "receipt": ln["receipt"], "amount": ln["amount"]})
    times = [datetime.fromisoformat(r["time"]) for r in lines if "T" in str(r["time"])]
    start, end = (min(times), max(times)) if times else (timezone.now() - timedelta(days=1), timezone.now())
    # NetPilot says M-Pesa paid, but the statement doesn't show it: worth a look (wrong till, reversed, or fake).
    for p in (Payment.objects.filter(method__in=("mpesa_stk", "mpesa_c2b"), status__in=DONE, is_demo=False,
                                     verified_at__gte=start, verified_at__lte=end + timedelta(minutes=5))
              .exclude(mpesa_receipt="").exclude(mpesa_receipt__in=receipts).select_related("customer")[:500]):
        rows.append({"receipt": p.mpesa_receipt, "time": p.verified_at.isoformat(), "amount": str(p.amount), "details": p.phone,
                     "account": p.customer.account_number if p.customer else "", "state": "not_on_statement", "payment_id": p.pk})
        disc.append({"type": "not_on_statement", "receipt": p.mpesa_receipt, "amount": str(p.amount)})
    count = lambda s: sum(1 for r in rows if r["state"] == s)  # noqa: E731
    run = ReconciliationRun.objects.create(started_by=by, period_start=start, period_end=end, checked=len(lines),
                                           matched=count("matched"), unmatched=count("missing"), discrepancies=disc,
                                           statement_rows=rows[:3000])
    audit("finance.statement_checked", category="payment", target=run, actor=by,
          metadata={"lines": len(lines), "matched": run.matched, "missing": count("missing"),
                    "mismatch": count("amount_mismatch"), "not_on_statement": count("not_on_statement")})
    return run


@transaction.atomic
def credit_statement_line(run, receipt, customer_id, subscription_id, by):
    """A payment that reached the Paybill but never reached NetPilot: credit it to the customer someone chose."""
    from apps.customers.models import Customer
    from apps.subscriptions.models import Subscription

    from .services import fulfil_payment, new_reference

    _need(by, "finance.manage")
    run = ReconciliationRun.objects.select_for_update().get(pk=run.pk)
    receipt = str(receipt or "").strip().upper()
    line = next((r for r in run.statement_rows if r.get("receipt") == receipt and r.get("state") == "missing"), None)
    if line is None:
        raise ValidationError("That receipt isn't a missing line in this statement check.")
    if Payment.objects.filter(mpesa_receipt__iexact=receipt).exists():
        raise ValidationError("NetPilot already has this M-Pesa receipt.")
    customer = Customer.objects.filter(pk=customer_id).first()
    if customer is None:
        raise ValidationError({"customer": "Choose the customer who paid."})
    sub = Subscription.objects.filter(pk=subscription_id, customer=customer).first() if subscription_id else None
    pay = Payment.objects.create(customer=customer, amount=Decimal(line["amount"]), method="mpesa_c2b",
                                 purpose="renewal" if sub else "topup", subscription=sub, product=sub.package if sub else None,
                                 status="completed", reference=new_reference("ST"), mpesa_receipt=receipt,
                                 result_description=f"From M-Pesa statement: {line.get('details', '')}"[:255],
                                 verified_at=timezone.now(), verification_method="statement", initiated_by=by)
    line.update(state="credited", payment_id=pay.pk, customer=customer.account_number)
    run.matched += 1
    run.unmatched = max(0, run.unmatched - 1)
    run.save(update_fields=["statement_rows", "matched", "unmatched", "updated_at"])
    audit("payment.statement_credited", category="payment", target=pay, actor=by,
          metadata={"receipt": receipt, "amount": line["amount"], "customer": customer.account_number})
    transaction.on_commit(lambda: fulfil_payment(pay.pk))
    return pay
