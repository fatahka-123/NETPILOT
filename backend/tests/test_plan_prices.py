"""Plan sales ranking, happy hour, price history + undo, bulk price change, capacity warning.
The rule under test: nothing changes a customer's plan or a price by itself."""
from datetime import time, timedelta
from decimal import Decimal
from unittest import mock

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.catalog.models import PriceChange, Product
from apps.hotspot.models import HotspotLocation, HotspotPurchase
from apps.subscriptions.models import Subscription

from .conftest import login

pytestmark = pytest.mark.django_db
P = "/api/v1/catalog/plans"


def _wifi():
    loc = HotspotLocation.objects.get(slug="kitengela-mall")
    return loc, loc.packages.filter(is_active=True).order_by("price").last()


def _at(hour):
    return timezone.localtime().replace(hour=hour, minute=30, second=0, microsecond=0)


def test_happy_hour_price_inside_the_window_only(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    loc, p = _wifi()
    normal = p.price
    r = owner.patch(f"{P}/{p.id}/", {"happy_price": str(normal - 5), "happy_from": "14:00", "happy_until": "17:00"}, format="json")
    assert r.status_code == 200, r.content
    with mock.patch("django.utils.timezone.now", return_value=_at(15)):
        page = APIClient().get(f"/api/v1/hotspot/portal/{loc.slug}/").json()
        card = next(x for x in page["packages"] if x["id"] == p.id)
        assert Decimal(card["price"]) == normal - 5 and Decimal(card["was_price"]) == normal
        buy = APIClient().post("/api/v1/hotspot/portal/purchase/", {"location": loc.slug, "package": p.id, "phone": "0799500111",
                                                                     "accept_terms": True}, format="json").json()
        pur = HotspotPurchase.objects.get(pk=buy["purchase_id"])
        assert pur.amount == normal - 5 and pur.payments.first().amount == normal - 5  # M-Pesa asks what the page showed
    with mock.patch("django.utils.timezone.now", return_value=_at(9)):
        card = next(x for x in APIClient().get(f"/api/v1/hotspot/portal/{loc.slug}/").json()["packages"] if x["id"] == p.id)
        assert Decimal(card["price"]) == normal and card["was_price"] is None
    assert Product.objects.get(pk=p.pk).price == normal  # the plan's own price never changes


def test_happy_hour_rules(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    _, p = _wifi()
    assert owner.patch(f"{P}/{p.id}/", {"happy_price": str(p.price + 1), "happy_from": "14:00", "happy_until": "17:00"}, format="json").status_code == 400
    assert owner.patch(f"{P}/{p.id}/", {"happy_price": "5", "happy_from": "", "happy_until": ""}, format="json").status_code == 400
    home = Product.objects.filter(category="internet", internet__isnull=False).first()
    assert owner.patch(f"{P}/{home.id}/", {"happy_price": "5", "happy_from": "14:00", "happy_until": "17:00"}, format="json").status_code == 400


def test_price_changes_are_recorded_and_undone_only_on_command(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    _, p = _wifi()
    old = p.price
    owner.patch(f"{P}/{p.id}/", {"price": str(old + 10)}, format="json")
    h = owner.get(f"{P}/price-history/?product={p.id}").json()["results"]
    assert h[0]["old"] == str(old) and h[0]["new"] == str(old + 10) and h[0]["by"]
    assert login("support@demo.netpilot.co.ke").post(f"{P}/price-history/{h[0]['id']}/undo/").status_code == 403
    assert owner.post(f"{P}/price-history/{h[0]['id']}/undo/").status_code == 200
    assert Product.objects.get(pk=p.pk).price == old
    assert owner.post(f"{P}/price-history/{h[0]['id']}/undo/").status_code == 400  # once


def test_bulk_price_change_previews_first_and_never_touches_running_plans(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    before = {p.id: p.price for p in Product.objects.filter(category="internet", internet__service_type="pppoe", is_active=True)}
    subs = {s.id: (s.expires_at, s.package_id, s.status) for s in Subscription.objects.all()}
    prev = owner.post(f"{P}/bulk-price/", {"kind": "pppoe", "mode": "percent", "value": 10, "round_to": 10}, format="json").json()
    assert prev["preview"] and len(prev["results"]) == len(before)
    assert {p.id: p.price for p in Product.objects.filter(pk__in=before)} == before  # preview changed nothing
    done = owner.post(f"{P}/bulk-price/", {"kind": "pppoe", "mode": "percent", "value": 10, "round_to": 10, "confirm": True}, format="json").json()
    assert not done["preview"]
    for r in done["results"]:
        assert Decimal(r["new"]) % 10 == 0 and Product.objects.get(pk=r["id"]).price == Decimal(r["new"])
    assert PriceChange.objects.filter(reason__startswith="Bulk change").count() == sum(1 for r in done["results"] if r["changes"])
    assert {s.id: (s.expires_at, s.package_id, s.status) for s in Subscription.objects.all()} == subs  # customers untouched
    assert login("support@demo.netpilot.co.ke").post(f"{P}/bulk-price/", {"kind": "pppoe", "mode": "amount", "value": 5}, format="json").status_code == 403
    assert owner.post(f"{P}/bulk-price/", {"kind": "pppoe", "mode": "percent", "value": 500}, format="json").status_code == 400


def test_sales_ranking(seeded):
    from apps.payments.models import Payment

    owner = login("owner@demo.netpilot.co.ke")
    _, p = _wifi()
    Payment.objects.create(purpose="hotspot", amount=p.price, product=p, phone="254799500222", status="completed")
    d = owner.get(f"{P}/sales/?days=7").json()
    row = next(x for x in d["results"] if x["id"] == p.id)
    assert row["sold"] >= 1 and Decimal(row["money"]) >= p.price and Decimal(d["total"]) >= p.price
    assert login("tech@demo.netpilot.co.ke").get(f"{P}/sales/").status_code == 403


def test_capacity_warning_never_changes_anything(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    r = owner.post(f"{P}/capacity/", {"capacity_mbps": 50, "contention": 2}, format="json").json()
    assert r["capacity_mbps"] == 50 and r["state"] in ("busy", "oversold", "ok")
    w = owner.get(f"{P}/capacity/?speed=80").json()["warning"]
    assert "more than your whole internet" in w
    assert login("support@demo.netpilot.co.ke").post(f"{P}/capacity/", {"capacity_mbps": 1}, format="json").status_code == 403
