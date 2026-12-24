"""Money tools: cash-up, overdue invoice reminders, profit by area, receipt photos, M-Pesa statement check."""
import io
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.customers.models import Customer
from apps.notifications.models import NotificationDelivery
from apps.payments.models import Invoice, Payment

from .conftest import login

pytestmark = pytest.mark.django_db
T = "/api/v1/payments/tools/"


def _cash(client, c, amount, ref):
    r = client.post("/api/v1/payments/payments/record_manual/", {"customer": c.id, "amount": amount, "method": "cash", "reference": ref}, format="json")
    assert r.status_code == 201, r.content


def test_cash_up_counts_and_differences(seeded):
    from django.contrib.auth import get_user_model

    fin, owner = login("finance@demo.netpilot.co.ke"), login("owner@demo.netpilot.co.ke")
    c = Customer.objects.first()
    _cash(fin, c, 1000, "RC-1001"); _cash(fin, c, 500, "RC-1002")
    me = get_user_model().objects.get(email="finance@demo.netpilot.co.ke")
    row = next(r for r in fin.get(T + "cash-up/").json()["rows"] if r["staff_id"] == me.pk)
    assert Decimal(str(row["expected"])) == 1500 and row["cash_payments"] == 2 and row["state"] == "not_counted"
    assert fin.post(T + "cash-up/", {"staff": me.pk, "counted": "1500"}, format="json").status_code == 403  # can't count own cash
    assert owner.post(T + "cash-up/", {"staff": me.pk, "counted": "1400", "note": "100 short"}, format="json").status_code == 201
    d = owner.get(T + "cash-up/").json()
    row = next(r for r in d["rows"] if r["staff_id"] == me.pk)
    assert row["state"] == "short" and Decimal(str(row["difference"])) == -100 and Decimal(str(d["short"])) == 100
    tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
    assert owner.post(T + "cash-up/", {"staff": me.pk, "counted": "1", "day": tomorrow}, format="json").status_code == 400
    assert login("support@demo.netpilot.co.ke").get(T + "cash-up/").status_code == 403


def test_overdue_reminders_only_when_sent_and_not_twice_a_day(seeded):
    fin = login("finance@demo.netpilot.co.ke")
    c = Customer.objects.filter(user__phone__gt="").first()
    r = fin.post("/api/v1/payments/invoices/", {"customer": c.id, "issue_date": "2026-11-01", "due_date": "2026-11-15",
                                                "lines": [{"description": "Installation", "quantity": 1, "unit_price": 3000, "tax_rate": 0}]}, format="json")
    inv = r.json()
    fin.post(f"/api/v1/payments/invoices/{inv['id']}/issue/")
    before = NotificationDelivery.objects.filter(code="invoice_overdue").count()
    d = fin.get(T + "overdue/").json()
    row = next(x for x in d["rows"] if x["id"] == inv["id"])
    assert row["days_overdue"] > 0 and Decimal(str(row["balance"])) == 3000
    assert NotificationDelivery.objects.filter(code="invoice_overdue").count() == before  # listing sends nothing
    out = fin.post(T + "overdue/", {"ids": [inv["id"]], "channel": "whatsapp"}, format="json").json()
    assert out["sent"] == 1, out
    msg = NotificationDelivery.objects.filter(code="invoice_overdue").latest("id")
    assert msg.channel == "whatsapp" and inv["number"] in msg.body and c.account_number in msg.body and "3,000" in msg.body
    again = fin.post(T + "overdue/", {"ids": [inv["id"]], "channel": "whatsapp"}, format="json").json()
    assert again["sent"] == 0 and again["skipped"] == 1
    assert Invoice.objects.get(pk=inv["id"]).status == "overdue"
    assert login("ops@demo.netpilot.co.ke").post(T + "overdue/", {"ids": [inv["id"]]}, format="json").status_code == 403


def test_profit_by_area_adds_up_to_the_overview(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    from apps.network.models import DistributionNode

    node = DistributionNode.objects.first()
    if node:
        owner.post("/api/v1/payments/expenses/", {"category": "rent", "description": "Mast rent", "amount": "3000", "expense_date": timezone.localdate().isoformat(), "node": node.id}, format="json")
    owner.post("/api/v1/payments/expenses/", {"category": "software", "description": "Licence", "amount": "500", "expense_date": timezone.localdate().isoformat()}, format="json")
    d = owner.get(T + "profit-by-area/?days=30").json()
    s = owner.get("/api/v1/payments/summary/?days=30").json()
    assert Decimal(str(d["revenue"])) == Decimal(str(s["revenue"]))
    assert Decimal(str(d["costs"])) == Decimal(str(s["expenses"]))
    assert any(a["area"].startswith("Shared costs") for a in d["areas"])
    if node:
        a = next(a for a in d["areas"] if a["area_id"] == node.id)
        assert Decimal(str(a["costs"])) >= 3000


def test_expense_receipt_photo(seeded):
    fin = login("finance@demo.netpilot.co.ke")
    e = fin.post("/api/v1/payments/expenses/", {"category": "power", "description": "Fuel", "amount": "800", "expense_date": "2026-12-24"}, format="json").json()
    url = f"/api/v1/payments/expenses/{e['id']}/receipt/"
    bad = SimpleUploadedFile("x.jpg", b"<script>alert(1)</script>", content_type="image/jpeg")
    assert fin.post(url, {"file": bad}, format="multipart").status_code == 400  # not really a picture
    jpg = b"\xff\xd8\xff\xe0" + b"0" * 2000
    assert fin.post(url, {"file": SimpleUploadedFile("r.jpg", jpg, content_type="image/jpeg")}, format="multipart").status_code == 200
    got = fin.get(url)
    assert got.status_code == 200 and got["Content-Type"] == "image/jpeg" and got.content == jpg and got["X-Content-Type-Options"] == "nosniff"
    row = next(x for x in fin.get("/api/v1/payments/expenses/").json()["results"] if x["id"] == e["id"])
    assert row["has_receipt"] is True and "receipt_image" not in row
    assert login("support@demo.netpilot.co.ke").post(url, {"file": SimpleUploadedFile("r.jpg", jpg)}, format="multipart").status_code == 403


def _statement(lines, xlsx=False):
    head = [["Organization Name:", "NetPilot"], ["Statement period", "Dec 2026"], [],
            ["Receipt No.", "Completion Time", "Initiation Time", "Details", "Transaction Status", "Paid In", "Withdrawn", "Balance", "Other Party Info", "A/C No."]]
    rows = head + lines
    if xlsx:
        import openpyxl

        wb = openpyxl.Workbook()
        for r in rows:
            wb.active.append(r)
        b = io.BytesIO(); wb.save(b)
        return SimpleUploadedFile("statement.xlsx", b.getvalue())
    import csv

    s = io.StringIO(); csv.writer(s).writerows(rows)
    return SimpleUploadedFile("statement.csv", s.getvalue().encode())


@pytest.mark.parametrize("xlsx", [False, True])
def test_statement_check_both_ways_and_credit(seeded, xlsx):
    owner, fin = login("owner@demo.netpilot.co.ke"), login("finance@demo.netpilot.co.ke")
    c = Customer.objects.first()
    now = timezone.localtime()
    t = lambda m: (now - timedelta(minutes=m)).strftime("%Y-%m-%d %H:%M:%S")  # noqa: E731
    good = Payment.objects.create(customer=c, amount=500, method="mpesa_c2b", purpose="topup", status="completed", mpesa_receipt="SLA1234567",
                                  reference="NPT1", verified_at=now - timedelta(minutes=50))
    off = Payment.objects.create(customer=c, amount=300, method="mpesa_c2b", purpose="topup", status="completed", mpesa_receipt="SLB1234567",
                                 reference="NPT2", verified_at=now - timedelta(minutes=40))
    ghost = Payment.objects.create(customer=c, amount=999, method="mpesa_stk", purpose="topup", status="completed", mpesa_receipt="SLG1234567",
                                   reference="NPT3", verified_at=now - timedelta(minutes=30))
    f = _statement([["SLA1234567", t(50), t(50), "Pay Bill from 254700000001", "Completed", "500.00", "", "1", "", c.account_number],
                    ["SLB1234567", t(40), t(40), "Pay Bill", "Completed", "350.00", "", "1", "", ""],
                    ["SLC1234567", t(20), t(20), "Pay Bill Online", "Completed", "1,200.00", "", "1", "", c.account_number],
                    ["SLD1234567", t(10), t(10), "Business Payment to bank", "Completed", "", "5000", "1", "", ""],
                    ["SLA9999999", t(60), t(60), "Pay Bill", "Completed", "100.00", "", "1", "", ""]], xlsx)
    r = owner.post(T + "statement/", {"statement": f}, format="multipart")
    assert r.status_code == 201, r.content
    rows = {x["receipt"]: x for x in r.json()["statement_rows"]}
    assert rows["SLA1234567"]["state"] == "matched"
    assert rows["SLB1234567"]["state"] == "amount_mismatch"
    assert rows["SLC1234567"]["state"] == "missing" and rows["SLC1234567"]["suggested_customer_id"] == c.id
    assert "SLD1234567" not in rows  # money out is ignored
    assert rows["SLG1234567"]["state"] == "not_on_statement"  # NetPilot has it, the statement doesn't
    run = r.json()["id"]
    assert fin.post(T + "statement-credit/", {"run": run, "receipt": "SLA1234567", "customer": c.id}, format="json").status_code == 400
    cr = fin.post(T + "statement-credit/", {"run": run, "receipt": "SLC1234567", "customer": c.id}, format="json")
    assert cr.status_code == 201, cr.content
    p = Payment.objects.get(mpesa_receipt="SLC1234567")
    assert p.amount == 1200 and p.status == "completed"
    assert fin.post(T + "statement-credit/", {"run": run, "receipt": "SLC1234567", "customer": c.id}, format="json").status_code == 400  # not twice
    assert login("ops@demo.netpilot.co.ke").post(T + "statement/", {"statement": _statement([])}, format="multipart").status_code == 403


def test_statement_rejects_pdf_and_wrong_files(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    assert owner.post(T + "statement/", {"statement": SimpleUploadedFile("s.pdf", b"%PDF-1.4 xx")}, format="multipart").status_code == 400
    assert owner.post(T + "statement/", {"statement": SimpleUploadedFile("s.csv", b"a,b\n1,2\n")}, format="multipart").status_code == 400


def test_operations_can_record_expenses_with_a_photo(seeded):
    ops = login("ops@demo.netpilot.co.ke")
    e = ops.post("/api/v1/payments/expenses/", {"category": "transport", "description": "Boda to site", "amount": "300", "expense_date": "2026-12-24"}, format="json")
    assert e.status_code == 201, e.content
    jpg = b"\xff\xd8\xff\xe0" + b"1" * 500
    assert ops.post(f"/api/v1/payments/expenses/{e.json()['id']}/receipt/", {"file": SimpleUploadedFile("r.jpg", jpg)}, format="multipart").status_code == 200
