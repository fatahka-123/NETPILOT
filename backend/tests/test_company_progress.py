"""Company progress: only real money counts, amounts only for finance staff, and figures that add up."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.models import User
from apps.customers.models import Customer
from apps.network.models import PPPoEAccount, Router, UsageRecord
from apps.ops import insights
from apps.payments.models import Payment, Refund

from .conftest import login

pytestmark = pytest.mark.django_db
URL = "/api/v1/ops/insights/company-progress/"
MONEY_KEYS = ("earnings", "revenue", "amount", "price", "today", "yesterday", "revenue_totals")


def pay(amount, n, **kw):
    kw = {"status": "completed", "method": "mpesa_stk", "environment": "live", "verified_at": timezone.now(), **kw}
    return Payment.objects.create(amount=Decimal(amount), reference=f"CP-{n}", **kw)


def month_total(d):
    return sum(Decimal(str(m["earnings"])) for m in d["months"])


def keys(o):
    if isinstance(o, dict):
        return set(o) | set().union(*(keys(v) for v in o.values()), set())
    return set().union(*(keys(v) for v in o), set()) if isinstance(o, list) else set()


def test_test_money_is_not_income(seeded):
    pay(500, 1)
    pay(900, 2, environment="sandbox")
    pay(700, 3, environment="demo", is_demo=True)
    d = insights.company_progress(samples="hide")
    assert month_total(d) == 500 and d["revenue_totals"]["year"] == 500
    assert sum(m["customers"] for m in d["months"]) == Customer.objects.filter(is_demo=False).count()
    assert d["samples"]["shown"] is False and d["samples"]["payments"] >= 2
    assert month_total(insights.company_progress(samples="show")) > 500


def test_samples_hidden_by_default_once_only_real_money_counts(seeded, monkeypatch):
    monkeypatch.setattr("apps.core.live.real_money_required", lambda: True)
    assert insights.company_progress()["samples"]["shown"] is False
    monkeypatch.setattr("apps.core.live.real_money_required", lambda: False)
    assert insights.company_progress()["samples"]["shown"] is True


def test_refunds_and_credit(seeded):
    """A part refund only takes off what went back; a refund as credit counts as a refund, like on the Money page; paying with credit isn't new money."""
    a = pay(1000, 1, status="partially_refunded", refunded_amount=300)
    Refund.objects.create(payment=a, amount=300, reason="x", method="manual", status="completed")
    b = pay(400, 2, status="refunded", refunded_amount=400)
    Refund.objects.create(payment=b, amount=400, reason="x", method="wallet_credit", status="completed")
    c = pay(250, 3, status="refunded", refunded_amount=250)
    Refund.objects.create(payment=c, amount=250, reason="x", method="mpesa_reversal", status="completed")
    pay(400, 4, method="wallet", environment="")
    pay(99, 5, status="failed")
    d = insights.company_progress(samples="hide")
    assert month_total(d) == 700 and d["revenue_totals"]["today"] == 700


def test_two_routers_with_the_same_name_do_not_double_the_revenue(seeded):
    acc = PPPoEAccount.objects.exclude(router=None).first()
    Router.objects.filter(pk=acc.router_id).update(is_demo=False)
    twin = Router.objects.create(name=acc.router.name, is_managed=True)
    pay(800, 1, subscription=acc.subscription)
    d = insights.company_progress(samples="hide")
    rows = {r["router_id"]: r["year"] for r in d["routers"]}
    assert rows[acc.router_id] == 800 and rows[twin.pk] == 0
    assert d["revenue_totals"]["year"] == month_total(d) == 800


def test_money_from_a_router_no_longer_listed_still_counts(seeded):
    acc = PPPoEAccount.objects.exclude(router=None).first()
    Router.objects.filter(pk=acc.router_id).update(is_managed=False)
    pay(800, 1, subscription=acc.subscription)
    d = insights.company_progress(samples="hide")
    assert d["revenue_totals"]["year"] == month_total(d) == 800
    assert [r["year"] for r in d["routers"] if r["router"] == insights.UNLINKED] == [800]


def test_past_year(seeded):
    last = timezone.localtime().year - 1
    p = pay(600, 1)
    old = timezone.localtime().replace(year=last, month=3, day=5)
    Payment.objects.filter(pk=p.pk).update(created_at=old, verified_at=old)
    pay(50, 2)
    d = insights.company_progress(year=str(last), samples="hide")
    assert d["year"] == last and not d["is_this_year"] and month_total(d) == 600 and d["revenue_totals"]["year"] == 600
    assert d["revenue_totals"]["today"] == 50  # today is today, whichever year is chosen
    assert last in d["years"] and not any(m["future"] for m in d["months"])


@pytest.mark.parametrize("year", ["abc", "0", "-5", "99999", "", "2999"])
def test_odd_years_fall_back_to_this_year(seeded, year):
    r = login("owner@demo.netpilot.co.ke").get(URL, {"year": year})
    assert r.status_code == 200 and r.json()["year"] == timezone.localtime().year


def test_averages_only_cover_days_with_data(seeded):
    UsageRecord.objects.all().delete()
    acc = PPPoEAccount.objects.exclude(router=None).first()
    now = timezone.now()
    for i in range(10):
        UsageRecord.objects.create(subscription=acc.subscription, period_start=now - timedelta(days=i), period_end=now, bytes_in=600, bytes_out=400)
    row = next(r for r in insights.analytics()["routers"] if r["router_id"] == acc.router_id)
    assert row["daily_avg"] == 1000 and row["weekly_avg"] == 7000 and row["monthly_avg"] >= row["weekly_avg"]


def test_amounts_only_for_finance_staff(seeded):
    pay(500, 1)
    for who in ("owner", "admin", "ops", "finance"):
        assert login(f"{who}@demo.netpilot.co.ke").get(URL).json()["money_visible"], who
    noc = login("noc@demo.netpilot.co.ke")
    for url in (URL, "/api/v1/ops/insights/analytics/"):
        d = noc.get(url).json()
        assert d["money_visible"] is False and d["revenue_totals"] is None
        d.pop("revenue_totals")
        assert not keys(d) & set(MONEY_KEYS), url
    for who in ("support", "tech", "sales", "customer", "partner"):
        assert login(f"{who}@demo.netpilot.co.ke").get(URL).status_code == 403, who
    assert User.objects.get(email="noc@demo.netpilot.co.ke").has_code("reports.view")


def test_query_count_does_not_grow_with_routers(seeded, django_assert_max_num_queries):
    for i in range(30):
        Router.objects.create(name=f"R{i}", is_managed=True)
    with django_assert_max_num_queries(50):
        insights.company_progress()
