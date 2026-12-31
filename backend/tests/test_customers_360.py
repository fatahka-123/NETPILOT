"""Customers section: add new user, customer page (profile, orders, activations, messages, usage, FUP, health),
recharge, edit, sync, send message, static IPs, M-Pesa code matching, installation day — and no free internet."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.catalog.models import Product
from apps.customers.models import Customer
from apps.network.models import PPPoEAccount, Router, UsageRecord
from apps.payments.models import Payment
from apps.payments.services import simulate_demo_callback
from apps.subscriptions.services import check_fair_usage, home_subscription

from .conftest import login
from .test_paybill_upgrade import TOKEN, mpesa, paybill  # noqa: F401

pytestmark = pytest.mark.django_db
O = "/api/v1/ops/customers"


def _plan(st="pppoe"):
    return Product.objects.filter(is_active=True, category="internet", internet__service_type=st).order_by("price").first()


def _router():
    return Router.objects.filter(is_managed=True).first()


def _add(client, **kw):
    body = {"full_name": "Grace Wanjiku", "phone": "0711222333", "service_type": "pppoe", "router": _router().id, "plan": _plan().id}
    body.update(kw)
    return client.post(f"{O}/add/", body, format="json")


def test_add_user_waits_for_payment_and_blocks_duplicates(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    r = _add(owner, attributes={"ID number": "12345678", "ONU serial": "ZTEG1234"}, address="Kitengela", coordinates="-1.47, 36.96")
    assert r.status_code == 201, r.content
    d = r.json()
    assert len(d["password"]) == 6 and d["username"] == "254711222333"
    c = Customer.objects.get(pk=d["id"])
    sub = home_subscription(c)
    assert sub.status == "pending" and not sub.pppoe.is_enabled  # no internet until paid
    assert c.attributes["ONU serial"] == "ZTEG1234" and c.locations.first().latitude
    dup = _add(owner)
    assert dup.status_code == 400 and "duplicate" in dup.json()
    assert owner.get(f"{O}/duplicates/?phone=0711222333").json()["results"]


def test_activate_by_mpesa_prompt_starts_only_when_paid(seeded):
    support = login("support@demo.netpilot.co.ke")  # can register customers and send prompts
    d = _add(support, activate="mpesa").json()
    assert d["activation"]["method"] == "mpesa"
    sub = home_subscription(Customer.objects.get(pk=d["id"]))
    assert sub.status == "pending"
    simulate_demo_callback(Payment.objects.get(pk=d["activation"]["payment"]))
    sub.refresh_from_db()
    assert sub.status == "active"


def test_cash_and_installation_day_need_the_right_roles(seeded):
    support = login("support@demo.netpilot.co.ke")
    assert _add(support, activate="cash", reference="RCPT-001").status_code == 403
    assert _add(support, phone="0711000444", activate="install_day").status_code == 403
    owner = login("owner@demo.netpilot.co.ke")
    r = _add(owner, phone="0711000555", activate="cash", reference="RCPT-002")
    assert r.status_code == 201, r.content
    assert home_subscription(Customer.objects.get(pk=r.json()["id"])).status == "active"
    # the same receipt can't pay twice
    assert _add(owner, phone="0711000556", activate="cash", reference="RCPT-002").status_code == 400

    ops = login("ops@demo.netpilot.co.ke")
    r = _add(ops, phone="0711000666", activate="install_day")
    assert r.status_code == 201, r.content
    c = Customer.objects.get(pk=r.json()["id"])
    sub = home_subscription(c)
    assert sub.status == "active" and timezone.localtime(sub.expires_at).hour == 0 and sub.expires_at - timezone.now() <= timedelta(days=1)
    again = ops.post(f"{O}/{c.id}/recharge/", {"plan": sub.package_id, "method": "install_day"}, format="json")
    assert again.status_code == 400  # once per customer


def test_mpesa_code_matches_an_unmatched_payment_once(seeded, mpesa):  # noqa: F811
    owner = login("owner@demo.netpilot.co.ke")
    c = Customer.objects.get(pk=_add(owner).json()["id"])
    price = _plan().price
    paybill("WRONGACC", Decimal(price) - 1, "QAB1234567")
    paybill("WRONGACC2", price, "QAB7654321")
    low = owner.post(f"{O}/{c.id}/recharge/", {"plan": _plan().id, "method": "mpesa_code", "mpesa_code": "QAB1234567"}, format="json")
    assert low.status_code == 400 and "costs" in str(low.json())
    ok = owner.post(f"{O}/{c.id}/recharge/", {"plan": _plan().id, "method": "mpesa_code", "mpesa_code": "qab7654321"}, format="json")
    assert ok.status_code == 200, ok.content
    assert home_subscription(c).status == "active"
    other = Customer.objects.get(pk=_add(owner, phone="0711000777").json()["id"])
    twice = owner.post(f"{O}/{other.id}/recharge/", {"plan": _plan().id, "method": "mpesa_code", "mpesa_code": "QAB7654321"}, format="json")
    assert twice.status_code == 400 and "already used" in str(twice.json())
    nope = owner.post(f"{O}/{other.id}/recharge/", {"plan": _plan().id, "method": "mpesa_code", "mpesa_code": "ZZZ9999999"}, format="json")
    assert nope.status_code == 400


def test_static_ip_required_unique_and_suggested(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    plan = _plan("static")
    if plan is None:
        from apps.catalog.models import InternetPackage

        plan = Product.objects.create(code="static-10", name="Static 10 Mbps", category="internet", price=3000, billing_period="month")
        InternetPackage.objects.create(product=plan, service_type="static", download_mbps=10, upload_mbps=10)
    assert _add(owner, service_type="static", plan=plan.id).status_code == 400
    assert _add(owner, service_type="static", plan=plan.id, ip_address="10.50.0.20").status_code == 201
    assert _add(owner, phone="0711000888", service_type="static", plan=plan.id, ip_address="10.50.0.20").status_code == 400
    r = _router()
    r.subnets.create(cidr="10.50.0.0/29", gateway="10.50.0.1")
    free = owner.get(f"/api/v1/ops/router-free-ips/{r.id}/").json()["results"]
    assert "10.50.0.20" not in free and "10.50.0.1" not in free and free


def test_wrong_plan_type_rejected(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    hs = Product.objects.filter(category="hotspot", is_active=True).first()
    assert _add(owner, plan=hs.id).status_code == 400


def test_profile_tabs_passwords_edit_message_sync(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    d = _add(owner, activate="cash", reference="RCPT-777", pppoe_password="secret99").json()
    cid = d["id"]
    p = owner.get(f"{O}/{cid}/profile/").json()
    for k in ("orders", "activations", "messages", "usage", "fup", "health", "timeline", "plan"):
        assert k in p
    assert p["orders"][0]["status"] == "completed" and p["activations"][0]["plan"] == _plan().name
    assert p["health"]["score"] >= 0 and p["usage"]["today"]["total"] >= 0
    assert "secret99" not in str(p)  # passwords are never in the page data
    assert login("support@demo.netpilot.co.ke").post(f"{O}/{cid}/passwords/").status_code == 403
    assert owner.post(f"{O}/{cid}/passwords/").json()["pppoe_password"] == "secret99"

    g = owner.post("/api/v1/ops/sms-groups/", {"name": "Kitengela"}, format="json").json()
    e = owner.post(f"{O}/{cid}/edit/", {"full_name": "Grace W. Kamau", "username": "grace.kamau", "pppoe_password": "newpass1",
                                        "sms_groups": [g["id"]], "attributes": {"Contract": "C-9"}, "coordinates": "-1.2, 36.8"}, format="json")
    assert e.status_code == 200, e.content
    c = Customer.objects.get(pk=cid)
    acct = home_subscription(c).pppoe
    assert acct.username == "grace.kamau" and acct.password == "newpass1" and c.attributes == {"Contract": "C-9"}
    assert owner.get(f"{O}/{cid}/profile/").json()["sms_groups"] == [g["id"]]

    m = owner.post(f"{O}/{cid}/message/", {"channel": "sms", "text": "Hello {name}, your account {account}"}, format="json")
    assert m.status_code == 200 and m.json()["results"][0]["channel"] == "sms"
    msgs = owner.get(f"{O}/{cid}/profile/").json()["messages"]
    assert any("Hello Grace" in x["message"] and c.account_number in x["message"] for x in msgs)

    s = owner.post(f"{O}/{cid}/sync/")
    assert s.status_code == 200 and "sent to the router" in s.json()["message"]
    t = owner.get(f"{O}/{cid}/traffic/").json()
    assert "online" in t


def test_sync_switches_unpaid_off_never_on(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    cid = _add(owner).json()["id"]
    r = owner.post(f"{O}/{cid}/sync/")
    assert r.status_code == 200 and "switched off" in r.json()["message"]
    assert not home_subscription(Customer.objects.get(pk=cid)).pppoe.is_enabled


def test_recharge_balance_and_running_plan_rules(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    cid = _add(owner).json()["id"]
    c = Customer.objects.get(pk=cid)
    assert owner.post(f"{O}/{cid}/recharge/", {"plan": _plan().id, "method": "balance"}, format="json").status_code == 400
    c.account_balance = _plan().price
    c.save()
    assert owner.post(f"{O}/{cid}/recharge/", {"plan": _plan().id, "method": "balance"}, format="json").status_code == 200
    assert home_subscription(c).status == "active"
    other = Product.objects.filter(category="internet", internet__service_type="pppoe", is_active=True).exclude(pk=_plan().id).first()
    if other:
        r = owner.post(f"{O}/{cid}/recharge/", {"plan": other.id, "method": "mpesa"}, format="json")
        assert r.status_code == 400 and "still running" in str(r.json())


def test_custom_fup_slows_to_switch_plan_and_lifts_next_day(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    cid = _add(owner, activate="cash", reference="RCPT-FUP1").json()["id"]
    c = Customer.objects.get(pk=cid)
    sub = home_subscription(c)
    slow = Product.objects.filter(category="internet", is_active=True).exclude(pk=sub.package_id).order_by("internet__download_mbps").first()
    r = owner.post(f"{O}/{cid}/fup/", {"mode": "custom", "limit_value": 1, "unit": "MB", "period": "day", "switch_plan": slow.id}, format="json")
    assert r.status_code == 200, r.content
    now = timezone.now()
    # "now", not a few minutes ago: the daily limit counts from midnight, so a record from 23:58 wouldn't count at 00:01
    rec = UsageRecord.objects.create(subscription=sub, period_start=now, period_end=now, bytes_in=5_000_000, bytes_out=1)
    assert check_fair_usage(sub)
    sub.refresh_from_db()
    acct = PPPoEAccount.objects.get(subscription=sub)
    assert sub.fup_applied and acct.applied_rate == slow.internet.rate_limit()
    st = owner.get(f"{O}/{cid}/profile/").json()["fup"]["status"]
    assert st["slowed"] and st["source"] == "Custom limit for this customer"
    # a new day: yesterday's use doesn't count any more -> full speed again
    UsageRecord.objects.filter(pk=rec.pk).update(period_start=now - timedelta(days=2), period_end=now - timedelta(days=2))
    assert check_fair_usage(sub)
    sub.refresh_from_db()
    acct.refresh_from_db()
    assert not sub.fup_applied and acct.applied_rate == sub.package.internet.rate_limit()
    assert owner.post(f"{O}/{cid}/fup/", {"mode": "custom", "limit_value": 1}, format="json").status_code == 400  # needs a slower plan
    prof = owner.post("/api/v1/ops/fup-profiles/", {"name": "Daily 500MB", "limit_value": 500, "unit": "MB", "period": "day",
                                                    "switch_plan": slow.id}, format="json")
    assert prof.status_code == 201, prof.content
    assert owner.post(f"{O}/{cid}/fup/", {"mode": "profile", "profile": prof.json()["id"]}, format="json").status_code == 200


def test_delete_rules_and_lead_added_by(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    paid = _add(owner, activate="cash", reference="RCPT-DEL1").json()["id"]
    assert owner.post(f"{O}/{paid}/delete/").status_code == 400  # running plan / payment history kept
    fresh = _add(owner, phone="0711999000").json()["id"]
    assert login("ops@demo.netpilot.co.ke").post(f"{O}/{fresh}/delete/").status_code == 403
    assert owner.post(f"{O}/{fresh}/delete/").status_code == 200
    assert not Customer.objects.filter(pk=fresh).exists()
    lead = owner.post("/api/v1/coverage/leads/", {"name": "Ann", "phone": "0711000999"}, format="json").json()
    assert lead["created_by_name"]


def test_form_options(seeded):
    d = login("support@demo.netpilot.co.ke").get(f"{O}/form-options/").json()
    assert d["routers"] and d["plans"] and not d["can"]["finance"] and len(d["suggested_password"]) == 6
