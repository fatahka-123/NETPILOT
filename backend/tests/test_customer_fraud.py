"""Customer fraud / free-internet review (Dec 2026). Each test is a trick a customer could use, now closed:

1. book a downgrade, renew at the cheap price, then cancel the booking — keep the dear plan for the cheap price;
2. the booked downgrade itself stretched the paid time (the cheap renewal was valued at the dear plan's price);
3. start an upgrade with an hour left (tiny price), renew, then pay the old upgrade by Paybill — dear plan all month;
4. switch an unpaid order (or a paid one waiting for installation) to a dearer plan before it activates;
5. take the "stay with us" free days, withdraw the request, ask to cancel again, take them again — forever;
6. use a one-time promo code on two payments started before either was paid;
7. put your home in every area / access point so every outage anywhere adds free time;
8. buy a staff-only (hidden) package as a "TV pass";
9. share one home login with neighbours on routers NetPilot set up directly (no RADIUS);
10. business customers raising their own support tier / account details;
11. tunnelling the internet through the sign-in page's shared web address before paying (router script);
12. reading someone else's payment by reusing their payment key.
"""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.catalog.models import Product, Promotion
from apps.customers.models import Customer
from apps.payments.models import Payment
from apps.subscriptions.models import CancellationRequest, ScheduledChange, Subscription

from .conftest import login

pytestmark = pytest.mark.django_db
A = "/api/v1"
JANE = "customer@demo.netpilot.co.ke"
JOHN = "john@demo.netpilot.co.ke"
OWNER = "owner@demo.netpilot.co.ke"


def _jane():
    return Customer.objects.get(user__email=JANE)


def _running(minutes_left=None):
    s = Subscription.objects.filter(customer__user__email=JANE, package__category="internet").select_related("package__internet").order_by("-expires_at").first()
    assert s, "seed customer has no internet plan"
    s.status = "active"
    s.expires_at = timezone.now() + timedelta(minutes=minutes_left if minutes_left is not None else 10 * 1440)
    s.save()
    return s


def _other(sub, cheaper):
    qs = Product.objects.filter(category="internet", is_active=True, self_purchase=True).exclude(pk=sub.package_id)
    qs = qs.filter(price__lt=sub.package.price).order_by("-price") if cheaper else qs.filter(price__gt=sub.package.price).order_by("price")
    p = next((p for p in qs if p.is_available(sub.customer.coverage_zone)), None)
    if not p:
        pytest.skip("seed has no suitable second plan")
    return p


def _paid(sub, product, purpose="renewal", amount=None, fulfil=True, **kw):
    from apps.payments.services import fulfil_payment, new_reference

    pay = Payment.objects.create(customer=sub.customer, subscription=sub, product=product, purpose=purpose,
                                 amount=amount if amount is not None else product.price, status="completed", method="mpesa_stk",
                                 reference=new_reference(), phone="254712345678", environment="live", verified_at=timezone.now(), **kw)
    if fulfil:
        fulfil_payment(pay.pk)
    return pay


# ---------------------------------------------------------------------------------------------------- 1 + 2 downgrade
def test_paid_downgrade_cant_be_cancelled(seeded):
    sub = _running()
    cheap = _other(sub, cheaper=True)
    jane = login(JANE)
    r = jane.post(f"{A}/subscriptions/subscriptions/{sub.pk}/upgrade/", {"package": cheap.pk}, format="json")
    assert r.status_code == 201 and r.json()["quote"]["kind"] == "downgrade"
    sc = ScheduledChange.objects.get(subscription=sub, status="scheduled")
    _paid(sub, cheap)  # renewal at the booked (cheaper) price
    sub.refresh_from_db()
    assert sub.package_id != cheap.pk  # keeps the current plan until the booked date (as promised)
    assert jane.delete(f"{A}/subscriptions/scheduled-changes/{sc.pk}/").status_code == 400
    # booking another downgrade mustn't silently drop the paid one either
    cheaper2 = Product.objects.filter(category="internet", is_active=True, self_purchase=True, price__lt=sub.package.price).exclude(pk__in=[cheap.pk, sub.package_id]).first()
    if cheaper2 and cheaper2.is_available(sub.customer.coverage_zone):
        assert jane.post(f"{A}/subscriptions/subscriptions/{sub.pk}/upgrade/", {"package": cheaper2.pk}, format="json").status_code == 400
    sc.refresh_from_db()
    assert sc.status == "scheduled"


def test_downgrade_at_renewal_never_stretches_paid_time(seeded):
    from apps.subscriptions.services import process_expirations

    sub = _running()
    cheap = _other(sub, cheaper=True)
    # The renewal at the cheap price has been added after the old end; the booked change is now due.
    sub.expires_at = timezone.now() + timedelta(minutes=cheap.service_minutes)
    sub.save()
    ScheduledChange.objects.create(subscription=sub, new_package=cheap, effective_at=timezone.now() - timedelta(seconds=1))
    process_expirations()
    sub.refresh_from_db()
    assert sub.package_id == cheap.pk
    assert (sub.expires_at - timezone.now()).total_seconds() <= cheap.service_minutes * 60 + 5


# ---------------------------------------------------------------------------------------------------- 3 stale upgrade
def test_old_upgrade_price_cant_buy_a_whole_new_period(seeded):
    from apps.payments.services import fulfil_payment
    from apps.subscriptions.services import activate_or_extend, quote_package_change

    sub = _running(minutes_left=60)
    dear = _other(sub, cheaper=False)
    due = Decimal(quote_package_change(sub, dear)["amount_due"])
    up = _paid(sub, dear, purpose="upgrade", amount=due, fulfil=False)  # left unpaid, paid later by Paybill
    activate_or_extend(sub, payment=_paid(sub, sub.package, fulfil=False))  # meanwhile: a normal renewal (a month)
    balance = _jane().account_balance
    fulfil_payment(up.pk)
    sub.refresh_from_db()
    assert sub.package_id != dear.pk  # the small upgrade price no longer covers the time left
    assert _jane().account_balance == balance + due  # the money isn't lost: it waits as balance


def test_fresh_upgrade_still_works(seeded):
    from apps.subscriptions.services import quote_package_change

    sub = _running(minutes_left=5 * 1440)
    dear = _other(sub, cheaper=False)
    due = Decimal(quote_package_change(sub, dear)["amount_due"])
    _paid(sub, dear, purpose="upgrade", amount=due)
    sub.refresh_from_db()
    assert sub.package_id == dear.pk


# ---------------------------------------------------------------------------------------------------- 4 switch before activation
def test_switching_an_unpaid_order_gets_the_paid_plan(seeded):
    base = _running()
    cheap = _other(base, cheaper=True)
    dear = base.package
    order = Subscription.objects.create(customer=base.customer, package=cheap, status="awaiting_payment")
    pay = _paid(order, cheap, purpose="subscription", fulfil=False)
    Subscription.objects.filter(pk=order.pk).update(package=dear)  # what "switch" did before payment confirmed
    from apps.payments.services import fulfil_payment

    fulfil_payment(pay.pk)
    order.refresh_from_db()
    assert order.package_id == cheap.pk
    assert (order.expires_at - timezone.now()).total_seconds() <= cheap.service_minutes * 60 + 5


def test_paid_order_waiting_for_installation_cant_be_switched(seeded):
    base = _running()
    cheap = _other(base, cheaper=True)
    order = Subscription.objects.create(customer=base.customer, package=cheap, status="pending_installation")
    _paid(order, cheap, purpose="subscription", fulfil=False)
    r = login(JANE).post(f"{A}/subscriptions/subscriptions/{order.pk}/upgrade/", {"package": base.package_id}, format="json")
    assert r.status_code == 400
    order.refresh_from_db()
    assert order.package_id == cheap.pk


def test_installation_starts_the_paid_plan(seeded):
    from apps.subscriptions.services import start_paid_plan

    base = _running()
    cheap = _other(base, cheaper=True)
    order = Subscription.objects.create(customer=base.customer, package=base.package, status="pending_installation")
    pay = _paid(order, cheap, purpose="subscription", fulfil=False)
    start_paid_plan(order, pay)
    order.refresh_from_db()
    assert order.package_id == cheap.pk and order.status == "active"


# ---------------------------------------------------------------------------------------------------- 5 retention loop
def test_free_days_to_stay_cant_be_taken_again_by_withdrawing(seeded):
    sub = _running()
    c = sub.customer
    Customer.objects.filter(pk=c.pk).update(created_at=timezone.now() - timedelta(days=400))
    for _ in range(2):
        _paid(sub, sub.package, fulfil=False)
    jane = login(JANE)
    r = jane.post(f"{A}/subscriptions/subscriptions/{sub.pk}/cancel/", {"reason": "price"}, format="json")
    assert r.status_code == 201 and r.json()["retention_offer"]
    req = r.json()["id"]
    assert jane.post(f"{A}/subscriptions/cancellations/{req}/accept_offer/").status_code == 200
    assert jane.post(f"{A}/subscriptions/cancellations/{req}/withdraw/").status_code == 400  # it's settled
    CancellationRequest.objects.filter(pk=req).update(status="withdrawn")  # even if it were withdrawn somehow
    r2 = jane.post(f"{A}/subscriptions/subscriptions/{sub.pk}/cancel/", {"reason": "price"}, format="json")
    assert not r2.json()["retention_offer"]


# ---------------------------------------------------------------------------------------------------- 6 promo codes
def test_one_time_promo_cant_be_used_on_two_waiting_payments(seeded):
    from apps.catalog.services import price_quote
    from apps.payments.services import fulfil_payment

    sub = _running()
    promo = Promotion.objects.create(code="ONCE50", name="Half off", discount_type="percent", value=50, per_customer_limit=1,
                                     starts_at=timezone.now() - timedelta(days=1), ends_at=timezone.now() + timedelta(days=1))
    first = _paid(sub, sub.package, amount=sub.package.price / 2, fulfil=False, promo_code="ONCE50",
                  discount_amount=sub.package.price / 2)
    Payment.objects.filter(pk=first.pk).update(status="processing")
    with pytest.raises(Exception):
        price_quote(sub.package, sub.customer, "ONCE50")  # one is already waiting with it
    # Both started before either was paid: the second to complete is held for checking, not given away.
    second = _paid(sub, sub.package, amount=sub.package.price / 2, fulfil=False, promo_code="ONCE50",
                   discount_amount=sub.package.price / 2)
    Payment.objects.filter(pk=first.pk).update(status="completed")
    fulfil_payment(first.pk)
    before = Subscription.objects.get(pk=sub.pk).expires_at
    fulfil_payment(second.pk)
    second.refresh_from_db()
    assert second.status == "review" and Subscription.objects.get(pk=sub.pk).expires_at == before
    assert promo.uses.count() == 1


# ---------------------------------------------------------------------------------------------------- 7 outage areas
def test_customer_cant_move_their_home_into_other_areas(seeded):
    from apps.coverage.models import CoverageZone
    from apps.customers.models import ServiceLocation
    from apps.network.models import AccessPoint

    zone = CoverageZone.objects.first()
    ap = AccessPoint.objects.first()
    loc = ServiceLocation.objects.filter(customer__user__email=JANE).first()
    if not (zone and loc):
        pytest.skip("seed has no zone / location")
    before = (loc.coverage_zone_id, loc.access_point_id)
    jane = login(JANE)
    r = jane.patch(f"{A}/customers/locations/{loc.pk}/", {"coverage_zone": zone.pk, "access_point": ap.pk if ap else None,
                                                          "landmark": "Blue gate"}, format="json")
    assert r.status_code == 200
    loc.refresh_from_db()
    assert (loc.coverage_zone_id, loc.access_point_id) == before and loc.landmark == "Blue gate"
    r = jane.post(f"{A}/customers/locations/", {"address_line": "Somewhere", "coverage_zone": zone.pk}, format="json")
    assert r.status_code == 201
    assert ServiceLocation.objects.get(pk=r.json()["id"]).coverage_zone_id is None


# ---------------------------------------------------------------------------------------------------- 8 TV pass
def test_tv_pass_only_sells_packages_for_sale(seeded, monkeypatch):
    from rest_framework.test import APIClient

    from apps.hotspot.models import HotspotLocation

    loc = HotspotLocation.objects.filter(packages__isnull=False).first()
    if not loc:
        pytest.skip("no hotspot location")
    loc.allow_device_pass = True
    loc.save()
    hidden = loc.packages.filter(is_active=True).first()
    hidden.self_purchase = False
    hidden.device_pass = False
    hidden.save()
    loc.packages.exclude(pk=hidden.pk).update(device_pass=False)
    monkeypatch.setattr("apps.payments.services.initiate_payment", lambda **k: (_ for _ in ()).throw(AssertionError("charged")))
    r = APIClient().post(f"{A}/hotspot/portal/device-pass/", {"location": loc.slug, "package": hidden.pk, "device_mac": "AA:BB:CC:DD:EE:01",
                                                             "phone": "0712345678", "accept_terms": True}, format="json")
    assert r.status_code == 400


# ---------------------------------------------------------------------------------------------------- 9 one login at a time
def test_router_home_logins_allow_one_connection_at_a_time():
    from apps.network.mikrotik import RouterOSClient

    added = {}

    class P:
        def add(self, **kw):
            added.update(kw)

        def update(self, **kw):
            added.update(kw)

    c = RouterOSClient.__new__(RouterOSClient)
    c._path = lambda *a: P()
    c._find = lambda *a, **k: None
    c.ensure_ppp_profile("np-10m", "10M/10M")
    assert added.get("only-one") == "yes"
    import importlib.util
    import pathlib

    spec = importlib.util.spec_from_file_location("np_edge_agent", pathlib.Path(__file__).resolve().parents[2] / "edge-agent" / "agent.py")
    src = pathlib.Path(spec.origin).read_text()
    assert '"only-one": "yes"' in src.split("def ensure_ppp_profile", 1)[1].split("def ", 1)[0]


# ---------------------------------------------------------------------------------------------------- 10 business
def test_business_customer_cant_raise_own_service_level(seeded):
    from apps.business.models import BusinessAccount

    ba = BusinessAccount.objects.select_related("customer__user").first()
    if not ba:
        pytest.skip("no business account in the seed")
    from rest_framework.test import APIClient

    c = APIClient()
    c.force_authenticate(ba.customer.user)
    r = c.patch(f"{A}/business/accounts/{ba.pk}/", {"support_tier": "premium", "sla_uptime_target": "50", "company_name": "New Name Ltd"},
                format="json")
    assert r.status_code == 200
    ba.refresh_from_db()
    assert ba.support_tier != "premium" and ba.sla_uptime_target != Decimal("50") and ba.company_name == "New Name Ltd"


# ---------------------------------------------------------------------------------------------------- 11 tunnel before paying
def test_hotspot_script_caps_data_before_paying(seeded):
    from apps.hotspot.admin_api import router_script
    from apps.hotspot.models import HotspotLocation

    loc = HotspotLocation.objects.first()
    s = router_script(loc)
    assert "np-unpaid-heavy" in s and "connection-bytes=" in s and "connection-limit=" in s


# ---------------------------------------------------------------------------------------------------- 12 payment key
def test_payment_key_is_per_customer(seeded):
    from apps.payments.services import initiate_payment

    sub = _running()
    theirs = _paid(sub, sub.package, fulfil=False)
    john = Customer.objects.get(user__email=JOHN)
    mine = initiate_payment(customer=john, purpose="topup", amount=50, phone="0712345679", idempotency_key=theirs.idempotency_key)
    assert mine.pk != theirs.pk and mine.customer_id == john.pk
