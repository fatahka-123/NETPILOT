"""Business branch router changes become NOC tickets; home content filters reach the managed router."""
import pytest

from apps.support.models import Ticket

from .conftest import login

pytestmark = pytest.mark.django_db


def test_business_guest_wifi_and_employee_rules_open_router_tickets(seeded):
    from apps.business.models import Branch, BusinessAccount

    biz = BusinessAccount.objects.select_related("customer__user").first()
    if not biz:
        pytest.skip("no business account in demo data")
    branch = Branch.objects.filter(business=biz).first() or Branch.objects.create(business=biz, name="HQ")
    c = login(biz.customer.user.email)
    before = Ticket.objects.count()
    r = c.post("/api/v1/business/guest-networks/", {"branch": branch.id, "ssid": "Cafe-Guest", "bandwidth_limit_mbps": 5,
                                                    "client_isolation": True, "is_enabled": True}, format="json")
    assert r.status_code == 201, r.content
    r = c.post("/api/v1/business/employee-access/", {"branch": branch.id, "employee_name": "Amina", "mac_address": "AA:BB:CC:DD:EE:01",
                                                     "policy": "work_hours", "is_active": True, "synced_to_router": True}, format="json")
    assert r.status_code == 201, r.json()
    assert r.json()["synced_to_router"] is False  # only staff can mark it applied
    new = Ticket.objects.order_by("-id")[: Ticket.objects.count() - before]
    subjects = " | ".join(t.subject for t in new)
    assert "Guest Wi-Fi added" in subjects and "Employee device rule added" in subjects
    assert all(t.category == "router" for t in new)


def test_family_filter_sends_dns_rules_to_the_managed_router(seeded, monkeypatch):
    from apps.customers.models import Customer
    from apps.home import services
    from apps.home.models import ContentFilterProfile, FamilyMember, HouseholdDevice
    from apps.network import mikrotik
    from apps.network.models import Router

    c = Customer.objects.first()
    prof = ContentFilterProfile.objects.create(customer=c, name="Kids", dns_provider="cleanbrowsing_family")
    kid = FamilyMember.objects.create(customer=c, name="Kid", filter_profile=prof)
    HouseholdDevice.objects.create(customer=c, mac_address="AA:00:00:00:10:01", member=kid)
    calls = {}
    monkeypatch.setattr(services, "managed_cpe", lambda customer: Router.objects.first())
    monkeypatch.setattr(mikrotik, "call", lambda router, m, *a: calls.setdefault(m, a) and {"rules": 0} or {"rules": 0})
    services.apply_policies(c)
    tag, rules = calls["replace_dns_rules"]
    assert tag.startswith("np-dns-") and rules == [{"mac": "AA:00:00:00:10:01", "dns": "185.228.168.168", "comment": rules[0]["comment"]}]


def test_staff_can_update_request_statuses_and_customers_cannot(seeded):
    from apps.business.models import BusinessAccount, BusinessServiceRequest
    from apps.coverage.models import ServiceDemandRequest

    owner = login("owner@demo.netpilot.co.ke")
    d = ServiceDemandRequest.objects.create(name="Village", phone="0712000123", latitude=-1.3, longitude=36.8, households_represented=10)
    r = owner.patch(f"/api/v1/coverage/demand/{d.pk}/", {"status": "planned"}, format="json")
    assert r.status_code == 200, r.content
    d.refresh_from_db()
    assert d.status == "planned"
    biz = BusinessAccount.objects.select_related("customer__user").first()
    if biz:
        req = BusinessServiceRequest.objects.create(business=biz, request_type="email", details="x")
        assert owner.patch(f"/api/v1/business/service-requests/{req.pk}/", {"status": "completed"}, format="json").status_code == 200
        req.refresh_from_db()
        assert req.status == "completed"
        c = login(biz.customer.user.email)
        assert c.patch(f"/api/v1/business/service-requests/{req.pk}/", {"status": "declined"}, format="json").status_code in (403, 405)


def test_receipt_tax_includes_excise_when_set(seeded):
    from decimal import Decimal

    from apps.core.models import CompanyProfile
    from apps.payments.models import Payment
    from apps.payments.services import issue_receipt

    co = CompanyProfile.objects.first()
    co.vat_rate, co.excise_duty_rate, co.prices_include_vat = Decimal(16), Decimal(15), True
    co.save()
    pay = Payment.objects.create(amount=Decimal("1334"), purpose="hotspot", phone="254712000000", status="completed")
    rec = issue_receipt(pay)
    assert rec.tax_amount == Decimal("334.00")  # 1334 = 1000 + 15% excise (150) + 16% VAT on 1150 (184)
