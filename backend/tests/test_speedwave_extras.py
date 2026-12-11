"""Dashboard extras, company progress, staff & roles (cashier/accountant), field tickets and support tickets."""
import pytest

from apps.accounts.models import User
from apps.support.models import Ticket, WorkOrder

from .conftest import PW, login

pytestmark = pytest.mark.django_db
O = "/api/v1/ops/insights"


def test_dashboard_extras_shape(seeded):
    c = login("owner@demo.netpilot.co.ke")
    d = c.get(f"{O}/dashboard/").json()
    assert {"greeting", "tiles", "routers", "traffic", "top_today", "top_week", "recent", "checklist"} <= set(d)
    assert set(d["tiles"]) >= {"hotspot", "pppoe", "static", "total_subscribers", "total_active"}
    assert len(d["traffic"]["points"]) == 12
    assert d["checklist"]["total"] == 5 and all("done" in s for s in d["checklist"]["steps"])
    assert d["greeting"]["shift"] in ("Day shift", "Night shift")
    for r in d["routers"]:
        assert {"cpu", "memory_free", "offline_for", "hotspot_now", "pppoe_now"} <= set(r)
    a = c.get(f"{O}/analytics/").json()
    assert len(a["months"]) == 12 and len(a["week"]) == 7 and "revenue_totals" in a
    p = c.get(f"{O}/company-progress/?year=2026").json()
    assert {"voucher_stock", "best_day", "best_week", "best_month", "transactions_per_router", "by_service_type"} <= set(p)
    assert sum(x["percent"] for x in p["by_service_type"]) in (0, pytest.approx(100, abs=0.5))
    assert c.get(f"{O}/nope/").status_code == 400
    assert login("customer@demo.netpilot.co.ke").get(f"{O}/dashboard/").status_code == 403


def test_role_catalog_and_new_roles(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    cat = {r["code"]: r for r in owner.get("/api/v1/accounts/users/role-catalog/").json()}
    assert cat["isp_owner"]["protected"] and not cat["isp_owner"]["assignable"]
    assert cat["cashier"]["assignable"] and "Vouchers & hotspot" in cat["cashier"]["areas"]
    assert "Expenses" in cat["accountant"]["areas"]
    r = owner.post("/api/v1/accounts/users/", {"first_name": "Cash", "last_name": "Ier", "email": "cash@example.co.ke", "password": "Strong-Pass-2026!",
                                                "role": "cashier", "is_active": True}, format="json")
    assert r.status_code == 201, r.content
    owner.post("/api/v1/accounts/users/", {"first_name": "Acc", "email": "acc@example.co.ke", "password": "Strong-Pass-2026!", "role": "accountant",
                                            "is_active": True}, format="json")
    cash = login("cash@example.co.ke", "Strong-Pass-2026!")
    # A cashier can look things up but can't release vouchers, record payments or turn anyone's internet on.
    assert cash.get("/api/v1/hotspot/vouchers/").status_code == 200
    assert cash.get(f"{O}/dashboard/").status_code == 200
    assert cash.post("/api/v1/hotspot/vouchers/generate/", {}, format="json").status_code == 403
    assert cash.post("/api/v1/payments/expenses/", {}, format="json").status_code == 403
    assert cash.post("/api/v1/accounts/users/", {}, format="json").status_code == 403
    acc = login("acc@example.co.ke", "Strong-Pass-2026!")
    assert acc.get("/api/v1/payments/expenses/").status_code == 200
    assert acc.post("/api/v1/payments/expenses/", {"category": "power", "description": "Generator fuel", "amount": "1500", "expense_date": "2026-12-01"},
                    format="json").status_code == 201
    assert acc.post("/api/v1/payments/payments/", {}, format="json").status_code == 403
    staff = owner.get("/api/v1/accounts/users/?staff=1&page_size=200").json()["results"]
    assert all(u["role"] not in ("residential_customer", "business_customer") for u in staff)
    assert {"cashier", "accountant"} <= {u["role"] for u in staff}


def test_manager_cannot_hand_out_owner_role(seeded):
    ops = login("ops@demo.netpilot.co.ke")
    r = ops.post("/api/v1/accounts/users/", {"first_name": "X", "email": "x@example.co.ke", "password": "Strong-Pass-2026!", "role": "isp_owner"},
                 format="json")
    assert r.status_code == 403


def test_field_ticket_flow(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    tech = User.objects.get(email="tech@demo.netpilot.co.ke")
    r = owner.post("/api/v1/support/work-orders/field-ticket/", {"work_type": "fault", "priority": "medium", "contact_name": "Mama Njeri",
                                                                 "contact_phone": "0722000111", "technician": tech.pk, "area": "Kahawa West",
                                                                 "cable_meters": "40", "onu_serial": "HWTC1234", "notes": "No light on ONU"}, format="json")
    assert r.status_code == 201, r.content
    wo = WorkOrder.objects.get(number=r.json()["number"])
    assert (wo.work_type, wo.priority, wo.area, wo.cable_meters, wo.onu_serial, wo.technician_id) == ("fault", "normal", "Kahawa West", 40, "HWTC1234", tech.pk)
    s = owner.get("/api/v1/support/work-orders/field-summary/").json()
    assert s["open"] >= 1
    assert owner.post("/api/v1/support/work-orders/field-ticket/", {"work_type": "fault"}, format="json").status_code == 400
    assert owner.post("/api/v1/support/work-orders/field-ticket/", {"work_type": "hack", "contact_name": "A"}, format="json").status_code == 400
    # The technician sees only their jobs, can record cable/ONU, but can't create tickets.
    t = login("tech@demo.netpilot.co.ke")
    assert t.post("/api/v1/support/work-orders/field-ticket/", {"contact_name": "A"}, format="json").status_code == 403
    assert t.get("/api/v1/support/work-orders/field-summary/").status_code == 200
    assert t.patch(f"/api/v1/support/work-orders/{wo.pk}/", {"cable_meters": 55, "onu_serial": "HWTC9999"}, format="json").status_code == 200
    wo.refresh_from_db()
    assert (wo.cable_meters, wo.onu_serial) == (55, "HWTC9999")


def test_support_ticket_categories_and_contact_preference(seeded):
    c = login("customer@demo.netpilot.co.ke")
    r = c.post("/api/v1/support/tickets/", {"subject": "M-Pesa paid but not active", "description": "Paid 1500", "category": "payments",
                                           "contact_preference": "whatsapp"}, format="json")
    assert r.status_code == 201, r.content
    t = Ticket.objects.get(number=r.json()["number"])
    assert (t.category, t.contact_preference) == ("payments", "whatsapp")
    assert c.post("/api/v1/support/tickets/", {"subject": "x", "description": "y" * 5001}, format="json").status_code == 400
    for cat in ("general", "sms", "pppoe", "feature"):
        assert cat in dict(Ticket.CATEGORY_CHOICES)


def test_layout_settings_saved_on_account(seeded):
    c = login("owner@demo.netpilot.co.ke")
    ok = {"cards": "neon", "canvas": "midnight", "radius": "soft", "depth": "elevated", "density": "compact", "text": "large", "auto_canvas": True}
    r = c.patch("/api/v1/accounts/me/", {"ui_settings": ok}, format="json")
    assert r.status_code == 200 and r.json()["ui_settings"] == ok
    assert c.get("/api/v1/accounts/me/").json()["ui_settings"] == ok
    assert c.patch("/api/v1/accounts/me/", {"ui_settings": {"cards": "<script>"}}, format="json").status_code == 400
    assert c.patch("/api/v1/accounts/me/", {"ui_settings": {"evil": "x"}}, format="json").status_code == 400
    # A customer can style their own portal too
    assert login("customer@demo.netpilot.co.ke").patch("/api/v1/accounts/me/", {"ui_settings": {"cards": "pastel"}}, format="json").status_code == 200
