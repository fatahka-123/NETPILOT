"""Money: each flow and that the totals on other pages move with it."""
from decimal import Decimal

import pytest

from apps.customers.models import Customer
from apps.payments.models import Expense, Payment

from .conftest import login

pytestmark = pytest.mark.django_db
S = "/api/v1/payments/summary/"


def _rev(c):
    d = c.get(S).json()
    return Decimal(str(d["revenue"])), Decimal(str(d["expenses"])), Decimal(str(d["refunds"])), Decimal(str(d["net_operating_income"]))


def test_cash_payment_counts_everywhere_once(seeded):
    fin, owner = login("finance@demo.netpilot.co.ke"), login("owner@demo.netpilot.co.ke")
    c = Customer.objects.first()
    rev0, *_ = _rev(owner)
    r = fin.post("/api/v1/payments/payments/record_manual/", {"customer": c.id, "amount": 1500, "method": "cash", "reference": "RCPT-0001"}, format="json")
    assert r.status_code == 201, r.content
    assert fin.post("/api/v1/payments/payments/record_manual/", {"customer": c.id, "amount": 1500, "method": "cash", "reference": "rcpt-0001"}, format="json").status_code == 400
    assert login("support@demo.netpilot.co.ke").post("/api/v1/payments/payments/record_manual/", {"customer": c.id, "amount": 1, "method": "cash", "reference": "X-123"}, format="json").status_code == 403
    rev1, *_ = _rev(owner)
    assert rev1 - rev0 == 1500
    inc = owner.get("/api/v1/ops/reports/income/?granularity=daily").json()
    assert Decimal(str(sum(Decimal(str(x["income"])) for x in inc["results"]))) == rev1  # reports agree with the overview


def test_invoice_with_items_tax_and_void(seeded):
    fin = login("finance@demo.netpilot.co.ke")
    c = Customer.objects.first()
    r = fin.post("/api/v1/payments/invoices/", {"customer": c.id, "issue_date": "2026-12-24", "due_date": "2027-01-07",
                                                "lines": [{"description": "Installation", "quantity": 1, "unit_price": 5000, "tax_rate": 16},
                                                          {"description": "Router", "quantity": 2, "unit_price": 2500, "tax_rate": 0}]}, format="json")
    assert r.status_code == 201, r.content
    inv = r.json()
    assert Decimal(str(inv["total"])) == Decimal("10800")  # 5000 + 16% + 5000
    assert fin.post(f"/api/v1/payments/invoices/{inv['id']}/issue/").status_code == 200
    assert fin.get(f"/api/v1/payments/invoices/{inv['id']}/pdf/").status_code == 200
    assert login("ops@demo.netpilot.co.ke").post(f"/api/v1/payments/invoices/{inv['id']}/issue/").status_code == 403


def test_refund_needs_a_second_person_and_lowers_net_income(seeded):
    fin, owner = login("finance@demo.netpilot.co.ke"), login("owner@demo.netpilot.co.ke")
    pay = Payment.objects.filter(status="completed", customer__isnull=False).order_by("-amount").first()
    found = fin.get("/api/v1/payments/payments/", {"status": "completed", "search": pay.reference}).json()
    assert any(p["id"] == pay.id for p in found.get("results", found))  # the refund form's payment search
    _, _, ref0, net0 = _rev(owner)
    r = fin.post("/api/v1/payments/refunds/", {"payment": pay.id, "amount": "100", "method": "wallet_credit", "reason": "Outage"}, format="json")
    assert r.status_code == 201, r.content
    assert fin.post(f"/api/v1/payments/refunds/{r.json()['id']}/approve/").status_code == 400  # not the requester
    assert owner.post(f"/api/v1/payments/refunds/{r.json()['id']}/approve/").status_code == 200
    _, _, ref1, net1 = _rev(owner)
    assert ref1 - ref0 == 100 and net0 - net1 == 100


def test_expense_and_paid_salary_lower_net_income(seeded):
    fin, owner = login("finance@demo.netpilot.co.ke"), login("owner@demo.netpilot.co.ke")
    _, exp0, _, net0 = _rev(owner)
    assert fin.post("/api/v1/payments/expenses/", {"category": "power", "description": "Fuel", "amount": "2000", "expense_date": "2026-12-24"}, format="json").status_code == 201
    prof = owner.post("/api/v1/ops/pay-profiles/", {"name": "Brian Otieno", "phone": "0712345678", "role_title": "Technician", "monthly_pay": "15000"}, format="json")
    assert prof.status_code == 201, prof.content
    sp = fin.post("/api/v1/ops/salaries/", {"profile": prof.json()["id"], "amount": "15000", "period": "December 2026"}, format="json").json()
    assert owner.post(f"/api/v1/ops/salaries/{sp['id']}/approve/", {"how": "manual", "reference": "CHQ-0091"}, format="json").status_code == 200
    assert Expense.objects.filter(category="salaries", amount=15000, description__contains="Brian Otieno").exists()
    _, exp1, _, net1 = _rev(owner)
    assert exp1 - exp0 == 17000 and net0 - net1 == 17000


def test_quote_items_become_an_invoice(seeded):
    fin = login("finance@demo.netpilot.co.ke")
    c = Customer.objects.first()
    q = fin.post("/api/v1/ops/quotes/", {"client_name": "Busia Hotel", "customer": c.id, "status": "sent",
                                          "lines": [{"description": "Installation", "quantity": 1, "unit_price": 8000}, {"description": "Cable", "quantity": 30, "unit_price": 100}]}, format="json")
    assert q.status_code == 201, q.content
    assert Decimal(str(q.json()["total"])) == Decimal("11000")
    inv = fin.post(f"/api/v1/ops/quotes/{q.json()['id']}/to_invoice/").json()
    assert inv.get("invoice")
    from apps.payments.models import Invoice
    assert Invoice.objects.get(pk=inv["id"]).total == Decimal("11000")  # billed exactly what was quoted
    assert fin.post(f"/api/v1/ops/quotes/{q.json()['id']}/to_invoice/").status_code == 400  # not twice
    assert login("ops@demo.netpilot.co.ke").post("/api/v1/ops/quotes/", {"client_name": "X"}, format="json").status_code == 403


def test_cash_can_renew_a_chosen_plan(seeded):
    from apps.subscriptions.models import Subscription

    fin = login("finance@demo.netpilot.co.ke")
    sub = Subscription.objects.filter(status__in=["active", "expired", "suspended"], package__price__gt=0).first()
    before = sub.expires_at
    r = fin.post("/api/v1/payments/payments/record_manual/", {"customer": sub.customer_id, "amount": str(sub.package.price), "method": "cash",
                                                             "reference": "RCPT-7781", "subscription": sub.id}, format="json")
    assert r.status_code == 201, r.content
    assert r.json()["purpose"] == "renewal"
    sub.refresh_from_db()
    assert sub.expires_at and (before is None or sub.expires_at > before)
