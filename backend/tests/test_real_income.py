"""One rule for income: Dashboard, Money, Sales reports and Company progress agree, sample money never counts once the
system is real, and only finance staff see company income. Plus targets, comparisons, profit and the countdown."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.customers.models import Customer
from apps.ops import insights
from apps.payments.models import Expense, Payment, Refund

from .conftest import login
from .test_company_progress import keys, month_total, pay

pytestmark = pytest.mark.django_db
V = "/api/v1"
GOALS = f"{V}/ops/insights/company-goals/"
CP = f"{V}/ops/insights/company-progress/"
INCOME = ("income_today", "income_month", "revenue", "collected", "average_payment", "refunds_total", "earnings", "amount", "profit", "sales_total")


@pytest.fixture
def real(monkeypatch):
    monkeypatch.setattr("apps.core.live.real_money_required", lambda: True)


def D(x):
    return Decimal(str(x))


def test_every_page_shows_the_same_real_income(seeded, real):
    a = pay(1000, 1)
    pay(500, 2)
    pay(9999, 3, environment="sandbox")
    pay(8888, 4, environment="demo", is_demo=True)
    Refund.objects.create(payment=a, amount=300, reason="x", method="manual", status="completed", processed_at=timezone.now())
    Payment.objects.filter(pk=a.pk).update(status="partially_refunded", refunded_amount=300)
    c = login("owner@demo.netpilot.co.ke")
    dash = c.get(f"{V}/ops/reports/dashboard/").json()
    assert D(dash["income_today"]) == D(dash["income_month"]) == 1200
    s = c.get(f"{V}/payments/summary/").json()
    assert D(s["revenue"]) == 1500 and D(s["refunds"]) == 300 and s["has_demo_data"] is False
    assert D(s["net_operating_income"]) + D(s["expenses"]) == 1200
    assert D(c.get(f"{V}/analytics/executive/").json()["revenue"]["monthly"]) == 1500
    assert D(c.get(f"{V}/ops/reports/transactions/").json()["today"]) == 1200
    assert sum(D(r["income"]) for r in c.get(f"{V}/ops/reports/income/").json()["results"]) == 1200
    assert D(c.get(f"{V}/ops/reports/period/").json()["total"]) == 1200
    assert D(c.get(f"{V}/payments/tools/profit-by-area/").json()["revenue"]) == 1200
    assert sum(D(r["inflow"]) for r in c.get(f"{V}/payments/cash-flow/").json()) == 1200
    assert D(c.get(f"{V}/payments/mpesa-overview/").json()["collected"]["today"]) == 1500
    assert D(c.get(f"{V}/payments/mpesa-overview/?environment=sandbox").json()["collected"]["today"]) == 9999
    assert month_total(c.get(CP).json()) == 1200


def test_full_refund_comes_off_once(seeded, real):
    a = pay(1000, 1, status="refunded", refunded_amount=1000)
    Refund.objects.create(payment=a, amount=1000, reason="x", method="manual", status="completed", processed_at=timezone.now())
    s = login("owner@demo.netpilot.co.ke").get(f"{V}/payments/summary/").json()
    assert D(s["net_operating_income"]) == -D(s["expenses"])  # was a further -1000


def test_sample_customers_and_routers_leave_the_dashboard(seeded, real):
    c = login("owner@demo.netpilot.co.ke")
    d = c.get(f"{V}/ops/reports/dashboard/").json()
    assert d["routers"] == [] and d["active"] == d["total_users"] == d["total_online"] == d["usage_month_total"]["total"] == 0
    assert d["samples"]["customers"] > 0 and d["samples"]["shown"] is False
    n = Customer.objects.filter(is_demo=False).count()
    e = c.get(f"{V}/analytics/executive/").json()
    assert e["customers"]["total"] == n and D(e["revenue"]["mrr"]) == 0
    x = c.get(f"{V}/ops/insights/dashboard/").json()
    assert x["tiles"]["total_subscribers"] == n and x["routers"] == x["recent"] == x["top_week"] == []


def test_demonstration_systems_keep_their_sample_figures(seeded):
    d = login("owner@demo.netpilot.co.ke").get(f"{V}/ops/reports/dashboard/").json()
    assert d["routers"] and D(d["income_month"]) > 0 and d["samples"]["shown"]


def test_company_income_is_for_finance_staff_only(seeded):
    pay(500, 1)
    owner = login("owner@demo.netpilot.co.ke")
    assert owner.post(f"{V}/accounts/users/", {"first_name": "C", "email": "cash@example.co.ke", "password": "Strong-Pass-2026!", "role": "cashier", "is_active": True},
                      format="json").status_code == 201
    noc, cash, sup = login("noc@demo.netpilot.co.ke"), login("cash@example.co.ke", "Strong-Pass-2026!"), login("support@demo.netpilot.co.ke")
    for who in (noc, cash):
        d = who.get(f"{V}/ops/reports/dashboard/")
        assert d.status_code == 200 and not d.json()["money_visible"]
        body = d.json()
        assert not keys(body) & {*INCOME, "price"}
        e = who.get(f"{V}/analytics/executive/").json()
        assert e["revenue"] is None and e["customers"]["total"] > 0
        cp = who.get(CP).json()
        assert "profit" not in cp and "sales" not in cp["targets"] and "sales" not in cp["compare"]["year"]
    assert noc.get(f"{V}/ops/insights/dashboard/").json()["recent"] == []
    assert "price" not in keys(noc.get(f"{V}/ops/reports/activations/").json()) and "price" in keys(owner.get(f"{V}/ops/reports/activations/").json())
    for who in (noc, cash, sup):
        for url in ("payments/summary/", "payments/cash-flow/", "payments/statement/?export=1", "ops/reports/income/", "ops/reports/period/", "ops/reports/transactions/"):
            assert who.get(f"{V}/{url}").status_code == 403, url
    for who in (cash, sup):  # they still handle single payments, without the company totals
        m = who.get(f"{V}/payments/mpesa-overview/").json()
        assert not {"collected", "average_payment", "refunds_total"} & set(m) and "counts" in m
        assert who.get(f"{V}/payments/payments/").status_code == 200
    for w in ("owner", "ops", "finance"):
        c = login(f"{w}@demo.netpilot.co.ke")
        assert c.get(f"{V}/payments/summary/").status_code == 200 and "income_today" in c.get(f"{V}/ops/reports/dashboard/").json()


HOTSPOT_MONEY = ("revenue", "revenue_today", "money_in", "mpesa_in", "agent_float_in", "value_used", "value", "float_paid_in", "issued_value",
                 "sold_value", "unsold_value", "float_spent", "commission", "money", "total", "share", "text")


def _hotspot_sale(amount, n, phone="254711000222", **kw):
    from apps.catalog.models import Product
    from apps.hotspot.models import HotspotLocation, HotspotPurchase

    b = HotspotPurchase.objects.create(product=Product.objects.filter(category="hotspot").first(), location=HotspotLocation.objects.first(),
                                       phone=phone, amount=amount, status="paid")
    pay(amount, n, purpose="hotspot", hotspot_purchase=b, product=b.product, **kw)
    return b


def test_hotspot_income_is_for_finance_staff_only(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    assert owner.post(f"{V}/accounts/users/", {"first_name": "C", "email": "cash@example.co.ke", "password": "Strong-Pass-2026!", "role": "cashier", "is_active": True},
                      format="json").status_code == 201
    buy = _hotspot_sale(50, 1)
    today = timezone.localdate().isoformat()
    pages = ["hotspot/admin/overview/", f"hotspot/voucher-report/?date={today}", "ops/agent-sales/", "catalog/plans/sales/?days=7", f"hotspot/locations/{buy.location_id}/stats/"]
    noc, cash, sup = login("noc@demo.netpilot.co.ke"), login("cash@example.co.ke", "Strong-Pass-2026!"), login("support@demo.netpilot.co.ke")
    for who in (noc, cash, sup):
        assert who.get(f"{V}/hotspot/admin/revenue/").status_code == 403
        assert who.post(f"{V}/hotspot/voucher-report/", {}, format="json").status_code == 403  # it messages the day's income
        for p in pages:
            r = who.get(f"{V}/{p}")
            assert r.status_code == 200, p
            assert not keys(r.json()) & set(HOTSPOT_MONEY), p
    for url in ("hotspot/admin/payments/", "hotspot/admin/subscribers/", f"hotspot/admin/subscribers/{buy.phone}/"):
        assert not keys(noc.get(f"{V}/{url}").json()) & {"amount", "spent"}, url
        for who in (cash, sup):  # they look up single customers' payments
            assert keys(who.get(f"{V}/{url}").json()) & {"amount", "spent"}, url
    for p in ["hotspot/admin/revenue/", *pages]:
        assert keys(owner.get(f"{V}/{p}").json()) & set(HOTSPOT_MONEY), p
    fin = login("finance@demo.netpilot.co.ke")
    assert fin.get(f"{V}/hotspot/admin/revenue/").status_code == 200 and "money_in" in fin.get(f"{V}/hotspot/voucher-report/").json()


def test_venue_partner_still_sees_their_own_income(seeded):
    from apps.hotspot.models import HotspotLocation

    loc = HotspotLocation.objects.exclude(partner=None).filter(partner__user__email="partner@demo.netpilot.co.ke").first()
    assert loc
    partner = login("partner@demo.netpilot.co.ke")
    assert "revenue" in partner.get(f"{V}/hotspot/locations/{loc.pk}/stats/").json()


def test_hotspot_pages_only_count_real_sales(seeded, real):
    _hotspot_sale(50, 1)
    _hotspot_sale(70, 2, environment="sandbox")
    c = login("owner@demo.netpilot.co.ke")
    assert D(c.get(f"{V}/hotspot/admin/overview/").json()["revenue_today"]) == 50
    assert D(c.get(f"{V}/hotspot/admin/revenue/").json()["windows"]["today"]) == 50
    assert D(c.get(f"{V}/catalog/plans/sales/?days=7").json()["total"]) == 50
    assert D(c.get(f"{V}/hotspot/voucher-report/?date={timezone.localdate().isoformat()}").json()["mpesa_in"]) == 50


def test_daily_report_leaves_out_sample_data(seeded, real):
    from apps.core import operations
    from apps.network.models import Router

    yesterday = timezone.now() - timedelta(days=1)
    pay(400, 1, purpose="renewal", verified_at=yesterday)
    pay(900, 2, purpose="renewal", verified_at=yesterday, environment="sandbox")
    a = pay(100, 3, purpose="hotspot", verified_at=yesterday, status="refunded")
    Refund.objects.create(payment=a, amount=100, reason="x", method="manual", status="completed", processed_at=yesterday)
    Router.objects.create(name="Real one", is_managed=True, status="offline")
    text = "\n".join(operations.daily_report(force=True))
    assert "Money in: KES 500 from 2 payments (home 1, Wi-Fi 1)." in text and "Refunds: KES 100." in text
    assert "Running home plans: 0." in text and "Routers offline now: 1 of 1." in text


def test_only_the_owner_sets_targets(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    d = owner.get(CP).json()
    assert d["targets"]["customers"]["target"] is None and [r["target"] for r in d["milestones"]["rows"]] == [500, 1000]
    r = owner.post(GOALS, {"customers": "20", "sales": "50,000", "milestones": "1000, 100, 100"}, format="json")
    assert r.status_code == 200, r.content
    d = owner.get(CP).json()
    assert d["targets"]["customers"]["target"] == 20 and d["targets"]["sales"]["target"] == 50000 and d["can_set_goals"]
    assert [x["target"] for x in d["milestones"]["rows"]] == [100, 1000]
    for bad in ({"customers": "abc"}, {"customers": "0"}, {"sales": "-5"}, {"milestones": "10,x"}):
        assert owner.post(GOALS, bad, format="json").status_code == 400, bad
    assert owner.get(CP).json()["targets"]["customers"]["target"] == 20
    for w in ("ops", "finance", "noc", "support", "customer"):
        assert login(f"{w}@demo.netpilot.co.ke").post(GOALS, {"customers": 1}, format="json").status_code == 403, w
    assert owner.post(GOALS, {"customers": "", "sales": "", "milestones": ""}, format="json").json() == {"customers": None, "sales": None, "milestones": [500, 1000]}


def _customers(ages):
    Customer.objects.all().update(is_demo=True)
    pool = list(Customer.objects.all()[:len(ages)])
    assert len(pool) == len(ages)
    for c, days in zip(pool, ages):
        Customer.objects.filter(pk=c.pk).update(is_demo=False, created_at=timezone.now() - timedelta(days=days))


def test_milestone_date_needs_enough_history(seeded):
    _customers([1, 2, 3, 4, 5])
    m = insights.company_progress(samples="hide")["milestones"]
    assert m["total"] == 5 and m["per_month"] is None and all(r["date"] is None and not r["far"] for r in m["rows"])
    _customers([1, 2, 3, 4, 50])
    m = insights.company_progress(samples="hide")["milestones"]
    assert m["per_month"] == 3.0  # 5 customers in 50 days
    assert m["rows"][0]["left"] == 495 and m["rows"][0]["far"]  # 495 at 0.1 a day is over 10 years
    insights.save_goals({"milestones": [3, 15]}, None)
    a, b = insights.company_progress(samples="hide")["milestones"]["rows"]
    assert a["reached"] and a["date"] is None
    assert b["left"] == 10 and abs((b["date"] - timezone.localdate()).days - 100) <= 1


def test_comparison_uses_the_same_days(seeded, monkeypatch):
    now = timezone.localtime().replace(year=2026, month=3, day=31, hour=12)
    monkeypatch.setattr("apps.ops.insights.timezone.now", lambda: now)
    feb, jan = now.replace(month=2, day=28), now.replace(month=1, day=10)
    for n, (amount, at) in enumerate([(300, now.replace(day=5)), (200, feb), (1000, jan), (50, now.replace(year=2025, month=2, day=1)), (70, now.replace(year=2025, month=6, day=1))]):
        pay(amount, n, verified_at=at)
    d = insights.company_progress(samples="hide")["compare"]
    assert (d["month"]["sales"]["now"], d["month"]["sales"]["before"], d["month"]["sales"]["percent"]) == (300, 200, 50.0)  # all of February, nothing from March
    assert (d["year"]["sales"]["now"], d["year"]["sales"]["before"]) == (1500, 50)  # June 2025 is after "the same days"
    past = insights.company_progress(year=2025, samples="hide")["compare"]
    assert "month" not in past and past["year"]["sales"] == {"now": 120, "before": 0, "percent": None}


def test_leap_day(seeded, monkeypatch):
    now = timezone.localtime().replace(year=2028, month=2, day=29, hour=12)
    monkeypatch.setattr("apps.ops.insights.timezone.now", lambda: now)
    assert insights.company_progress(samples="hide")["compare"]["year"]["customers"]["before"] >= 0


def test_profit_by_month(seeded):
    pay(1000, 1)
    today = timezone.localdate()
    Expense.objects.create(category="power", description="Fuel", amount=1400, expense_date=today)
    Expense.objects.create(category="power", description="Sample", amount=9999, expense_date=today, is_demo=True)
    p = insights.company_progress(samples="hide")["profit"]
    row = p["months"][today.month - 1]
    assert (row["sales"], row["expenses"], row["profit"]) == (1000, 1400, -400) and p["totals"]["profit"] == -400
