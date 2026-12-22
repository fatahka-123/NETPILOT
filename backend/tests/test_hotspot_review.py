"""Hotspot panel review: blank text boxes save, phone search the way staff type numbers, finance sees hotspot money
(not customers' codes), support doesn't get buttons it can't use."""
import pytest

from apps.accounts.validators import phone_search_part
from apps.hotspot.models import HotspotLocation

from .conftest import login

pytestmark = pytest.mark.django_db


def test_emptied_text_boxes_save_as_empty(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    loc = HotspotLocation.objects.first()
    r = owner.patch(f"/api/v1/hotspot/locations/{loc.pk}/", {"terms_url": None, "help_note": None, "portal_welcome": None}, format="json")
    assert r.status_code == 200, r.content
    loc.refresh_from_db()
    assert loc.terms_url == ""
    assert owner.patch(f"/api/v1/hotspot/locations/{loc.pk}/", {"terms_url": "not a link"}, format="json").status_code == 400


@pytest.mark.parametrize("typed,part", [("0712", "712"), ("0712 345 678", "712345678"), ("+254712345678", "712345678"),
                                        ("254712345678", "712345678"), ("Jane", ""), ("NP26000002", "")])
def test_phone_search_part(typed, part):
    assert phone_search_part(typed) == part


def test_search_finds_numbers_typed_with_0_or_plus254(seeded):
    from apps.customers.models import Customer

    owner = login("owner@demo.netpilot.co.ke")
    c = Customer.objects.select_related("user").filter(user__phone__startswith="2547").first()
    local = "0" + c.user.phone[3:]
    for term in (local, f"{local[:4]} {local[4:7]} {local[7:]}", "+" + c.user.phone):
        ids = [x["id"] for x in owner.get("/api/v1/customers/customers/", {"search": term}).json()["results"]]
        assert c.pk in ids, term
    assert owner.get("/api/v1/ops/users-directory/", {"q": local}).json()["count"] >= 1


def test_finance_sees_hotspot_money_but_not_working_codes(seeded):
    fin = login("finance@demo.netpilot.co.ke")
    assert fin.get("/api/v1/hotspot/admin/revenue/").status_code == 200
    pays = fin.get("/api/v1/hotspot/admin/payments/?days=365")
    assert pays.status_code == 200
    assert all(r["voucher"] in ("", "issued") for r in pays.json()["results"])
    assert fin.get("/api/v1/hotspot/locations/?page_size=200").status_code == 200  # for the location filter
    assert fin.patch(f"/api/v1/hotspot/locations/{HotspotLocation.objects.first().pk}/", {"name": "x"}, format="json").status_code == 403
    assert fin.get("/api/v1/hotspot/admin/sessions/").status_code == 403  # still not the rest of the hotspot
    assert fin.get("/api/v1/hotspot/admin/overview/").status_code == 403
