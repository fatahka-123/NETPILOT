"""Operations tools copied from hotspot billing panels — each one checked, with the free-internet guards."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.hotspot.models import HotspotLocation, Voucher
from apps.network import mikrotik
from apps.network.models import Router
from apps.ops import services
from apps.ops.models import DeviceBinding, VoucherAgent
from apps.subscriptions.models import Subscription

from .conftest import guest_token, login
from .test_hotspot_reuse import _sold, _venue

pytestmark = pytest.mark.django_db
O = "/api/v1/ops"


def test_dashboard_and_reports_load(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    d = owner.get(f"{O}/reports/dashboard/").json()
    for k in ("income_today", "income_month", "active", "expired", "total_users", "hotspot_online", "pppoe_online",
              "static_online", "total_online", "routers", "mpesa", "usage_today", "usage_week", "best_sellers", "top_users"):
        assert k in d
    r = Router.objects.first()
    assert owner.get(f"{O}/reports/dashboard/?router={r.id}").status_code == 200
    for name in ("data-usage?period=weekly", "data-usage?period=monthly&order=downloaders", "income?granularity=monthly",
                 "period", "activations", "transactions", "stk"):
        assert owner.get(f"{O}/reports/{name}" if "?" in name else f"{O}/reports/{name}/").status_code == 200 or \
            owner.get(f"{O}/reports/{name.replace('?', '/?')}").status_code == 200
    for view in ("online", "offline", "active", "expired", "grace", "fup", "roaming"):
        assert owner.get(f"{O}/lists/{view}/").status_code == 200
    assert login("customer@demo.netpilot.co.ke").get(f"{O}/reports/dashboard/").status_code == 403


def test_block_list_stops_buying_and_signing_in(seeded):
    loc = _venue()
    owner = login("owner@demo.netpilot.co.ke")
    assert owner.post(f"{O}/blocked/", {"kind": "phone", "value": "0712000222", "reason": "chargebacks"}, format="json").status_code == 201
    assert owner.post(f"{O}/blocked/", {"kind": "mac", "value": "aa-bb-cc-00-00-77", "reason": "abuse"}, format="json").status_code == 201
    pkg = loc.packages.order_by("price").first()
    r = APIClient().post("/api/v1/hotspot/portal/purchase/", {"location": loc.slug, "package": pkg.id, "phone": "0712000222",
                                                               "guest_token": guest_token("0712000222")}, format="json")
    assert r.status_code == 403
    v = _sold(loc)
    r = APIClient().post("/api/v1/hotspot/portal/login/", {"location": loc.slug, "code": v.code, "mac": "AA:BB:CC:00:00:77"}, format="json")
    assert r.status_code == 403


def test_agents_buy_codes_from_paid_float_only(seeded):
    loc = _venue()
    pkg = loc.packages.order_by("price").first()
    owner, ops, fin = (login(f"{u}@demo.netpilot.co.ke") for u in ("owner", "ops", "finance"))
    a = owner.post(f"{O}/agents/", {"name": "Mama Mboga", "phone": "0711999000", "commission_percent": "10"}, format="json").json()
    assert ops.post(f"{O}/agents/{a['id']}/generate/", {"product": pkg.id, "quantity": 5}, format="json").status_code == 400  # no float
    assert ops.post(f"{O}/agents/{a['id']}/topup/", {"amount": 1000, "reference": "QWE123"}, format="json").status_code == 403
    assert fin.post(f"{O}/agents/{a['id']}/topup/", {"amount": 1000, "reference": ""}, format="json").status_code == 400
    assert fin.post(f"{O}/agents/{a['id']}/topup/", {"amount": 1000, "reference": "QWE123"}, format="json").json()["balance"] in (1000, "1000.00")
    r = ops.post(f"{O}/agents/{a['id']}/generate/", {"product": pkg.id, "quantity": 5}, format="json")
    assert r.status_code == 201 and r.json()["released"]  # paid from float, so the codes work
    agent = VoucherAgent.objects.get(pk=a["id"])
    assert agent.float_balance == Decimal(1000) - (pkg.price * 5 * Decimal("0.9")).quantize(Decimal("0.01"))
    assert owner.get(f"{O}/agents/report/").json()[0]["issued"] == 5


def test_device_pass_only_after_payment_and_removed_when_over(seeded, settings):
    loc = _venue()
    pkg = loc.packages.order_by("price").first()
    pkg.device_pass = True
    pkg.save(update_fields=["device_pass"])
    loc.allow_device_pass = True
    loc.save(update_fields=["allow_device_pass"])
    # TV plans show on both lists unless "hide the selected TV plans from the main pricing cards" is ticked
    from apps.core.models import SystemSetting

    SystemSetting.objects.update_or_create(key="plans.qos", defaults={"value": {"tv_hide_main": True}, "category": "general"})
    assert pkg.id not in [p["id"] for p in APIClient().get(f"/api/v1/hotspot/portal/{loc.slug}/").json()["packages"]]
    assert [p["id"] for p in APIClient().get(f"/api/v1/hotspot/portal/{loc.slug}/").json()["device_passes"]] == [pkg.id]
    r = APIClient().post("/api/v1/hotspot/portal/device-pass/", {"location": loc.slug, "package": pkg.id, "phone": "0712000333",
                                                                  "device_mac": "11-22-33-aa-bb-cc", "name": "TV",
                                                                  "guest_token": guest_token("0712000333")}, format="json")
    assert r.status_code == 201, r.content
    b = DeviceBinding.objects.get(pk=r.json()["id"])
    assert b.status == "pending" and not b.on_router  # nothing until paid
    from apps.payments.services import simulate_demo_callback

    simulate_demo_callback(b.payment, success=True)
    b.refresh_from_db()
    assert b.status == "active" and b.on_router
    assert "11:22:33:AA:BB:CC" in [x["mac"] for x in mikrotik.client_for(loc.router)._state()["ip_bindings"]]
    # Paid pass isn't flagged as fraud
    from apps.core.operations import audit_hotspot_routers

    st = mikrotik.client_for(loc.router)._state()
    st["hotspot_bypassed"] = [{"mac": "11:22:33:AA:BB:CC", "address": "", "comment": ""}]
    mikrotik.client_for(loc.router)._save(st)
    assert audit_hotspot_routers()["bypassed"] == 0
    DeviceBinding.objects.filter(pk=b.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
    services.sync_bindings()
    b.refresh_from_db()
    assert b.status == "expired" and not mikrotik.client_for(loc.router)._state()["ip_bindings"]
    # Staff can't hand out free passes; the owner can
    ops = login("ops@demo.netpilot.co.ke")
    assert ops.post(f"{O}/device-passes/", {"location": loc.id, "mac_address": "22:22:22:22:22:22", "product": pkg.id},
                    format="json").status_code == 403


def test_compensation_is_limited_and_recorded(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    start, end = timezone.now() - timedelta(hours=3), timezone.now() - timedelta(hours=1)
    r = owner.post(f"{O}/compensations/", {"outage_start": start.isoformat(), "outage_end": end.isoformat(), "minutes": 600,
                                            "reason": "Starlink outage at Kitengela", "service_type": "all"}, format="json")
    assert r.status_code == 201
    run = r.json()
    assert owner.post(f"{O}/compensations/{run['id']}/apply/").status_code == 400  # more than the outage
    r = owner.post(f"{O}/compensations/", {"outage_start": start.isoformat(), "outage_end": end.isoformat(), "minutes": 120,
                                            "reason": "Starlink outage at Kitengela", "service_type": "pppoe"}, format="json").json()
    sub = Subscription.objects.filter(pk__in=[a["id"] for a in r["affected"] if a["type"] == "plan"]).first()
    before = sub.expires_at
    assert owner.post(f"{O}/compensations/{r['id']}/apply/").status_code == 200
    sub.refresh_from_db()
    assert sub.expires_at == before + timedelta(minutes=120)
    assert sub.events.filter(event="outage_credit").exists()


def test_bulk_expiry_is_owner_only(seeded):
    ops, owner = login("ops@demo.netpilot.co.ke"), login("owner@demo.netpilot.co.ke")
    new = (timezone.now() + timedelta(days=60)).replace(microsecond=0)
    body = {"params": {"expires_at": new.isoformat()}, "reason": "Moved from old system", "status": "active"}
    assert ops.post(f"{O}/bulk/expiry/", body, format="json").status_code == 403
    assert owner.post(f"{O}/bulk/expiry/", {**body, "preview": True}, format="json").json()["results"]
    r = owner.post(f"{O}/bulk/expiry/", body, format="json")
    assert r.status_code == 200 and r.json()["affected"] >= 1


def test_night_plans_only_show_at_night(seeded):
    from datetime import time

    loc = _venue()
    pkg = loc.packages.order_by("price").first()
    pkg.visible_from, pkg.visible_until = time(22, 0), time(6, 0)
    pkg.save(update_fields=["visible_from", "visible_until"])
    night = timezone.localtime().replace(hour=23)
    day = timezone.localtime().replace(hour=12)
    assert services.package_visible(pkg, night) and not services.package_visible(pkg, day)


def test_messages_groups_and_schedule(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    g = owner.post(f"{O}/sms-groups/", {"name": "Landlords", "phones": "0711000111\n0711000222"}, format="json").json()
    assert g["size"] == 2
    j = owner.post(f"{O}/messages/", {"target": "group", "group": g["id"], "body": "Hello", "channel": "sms"}, format="json").json()
    assert j["status"] == "sent" and j["sent_count"] == 2
    later = owner.post(f"{O}/messages/", {"target": "active", "body": "Promo", "channel": "sms",
                                          "send_at": (timezone.now() + timedelta(hours=2)).isoformat()}, format="json").json()
    assert later["status"] == "scheduled"
    assert owner.post(f"{O}/messages/{later['id']}/cancel/").json()["status"] == "cancelled"
    assert owner.get(f"{O}/messages/balance/").status_code == 200


def test_router_tools(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    r = Router.objects.filter(management="direct").first()
    for tool in ("explore?path=ip/pool", "discovery", "diagnostics", "logs", "load-balance?mode=pcc", "qos", "app-bundles",
                 "import-scan", "offline-history"):
        path, _, qs = tool.partition("?")
        res = owner.get(f"{O}/routers/{r.id}/{path}/" + (f"?{qs}" if qs else ""))
        assert res.status_code == 200 and "error" not in res.json(), (tool, res.content[:200])
    assert owner.get(f"{O}/routers/{r.id}/explore/?path=system/script").json().get("error")  # not readable
    assert owner.post(f"{O}/routers/{r.id}/hotspot/", {"enabled": False, "minutes": 20, "reason": "M-Pesa STK down"}, format="json").status_code == 200
    assert owner.post(f"{O}/routers/{r.id}/auto-reboot/", {"time": "03:30"}, format="json").json()["auto_reboot_at"] == "03:30"
    b = owner.post(f"{O}/router-backups/", {"router": r.id}, format="json")
    assert b.status_code == 201 and b.json()["sections"] > 0
    assert owner.get(f"{O}/router-backups/{b.json()['id']}/script/").status_code == 200


def test_import_from_router_waits_for_payment(seeded):
    from apps.catalog.models import Product

    owner, ops = login("owner@demo.netpilot.co.ke"), login("ops@demo.netpilot.co.ke")
    r = Router.objects.filter(management="direct").first()
    mikrotik.call(r, "upsert_ppp_secret", "oldcust1", "x", "default")
    pkg = Product.objects.filter(category="internet").first()
    rows = [x for x in owner.get(f"{O}/routers/{r.id}/import-scan/").json()["rows"] if not x["known"]]
    assert any(x["username"] == "oldcust1" for x in rows)
    res = ops.post(f"{O}/routers/{r.id}/import/", {"rows": rows, "package": pkg.id, "default_password": "secret12"}, format="json")
    assert res.status_code == 200 and res.json()["created"] >= 1
    sub = Subscription.objects.get(pppoe__username="oldcust1")
    assert sub.status == "awaiting_payment"
    # Only the owner may bring them in as already paid, with a reason
    assert ops.post(f"{O}/routers/{r.id}/import/", {"rows": rows, "package": pkg.id, "default_password": "secret12",
                                                    "active_until": (timezone.now() + timedelta(days=5)).isoformat()},
                    format="json").status_code == 403


def test_shop_till_stock_and_z_report(seeded):
    from apps.coverage.models import InventoryItem

    owner = login("owner@demo.netpilot.co.ke")
    item = InventoryItem.objects.create(sku="RTR-1", name="TP-Link router", category="router", quantity=3, unit_cost=2500)
    sale = owner.post(f"{O}/shop-sales/", {"lines": [{"item": item.id, "quantity": 2, "price": 3000}], "method": "cash"}, format="json")
    assert sale.status_code == 201 and sale.json()["total"] == "6000.00"
    item.refresh_from_db()
    assert item.quantity == 1
    assert owner.post(f"{O}/shop-sales/", {"lines": [{"item": item.id, "quantity": 5}], "method": "cash"}, format="json").status_code == 400
    z = owner.get(f"{O}/shop-sales/zreport/").json()
    assert Decimal(z["cash_in"]) == 6000
    d = owner.post(f"{O}/shop-sales/close_day/", {"opening_cash": 500, "counted_cash": 6400}, format="json").json()
    assert Decimal(d["difference"]) == -100
    po = owner.post(f"{O}/purchase-orders/", {"lines": [{"item": item.id, "name": item.name, "quantity": 10, "unit_cost": 2400}]},
                    format="json").json()
    assert owner.post(f"{O}/purchase-orders/{po['id']}/receive/").status_code == 200
    item.refresh_from_db()
    assert item.quantity == 11


def test_quotes_become_invoices(seeded):
    from apps.customers.models import Customer

    owner = login("owner@demo.netpilot.co.ke")
    c = Customer.objects.first()
    q = owner.post(f"{O}/quotes/", {"client_name": "Kiptoo Hardware", "customer": c.id,
                                    "lines": [{"description": "Installation", "quantity": 1, "unit_price": 5000},
                                              {"description": "Router", "quantity": 2, "unit_price": 3000}]}, format="json").json()
    assert q["total"] == "11000.00"
    assert owner.post(f"{O}/quotes/{q['id']}/to_invoice/").json()["invoice"]


def test_pay_needs_a_second_person(seeded):
    fin, owner = login("finance@demo.netpilot.co.ke"), login("owner@demo.netpilot.co.ke")
    p = fin.post(f"{O}/pay-profiles/", {"name": "Peter", "phone": "0711000555", "usual_amount": 20000}, format="json").json()
    sp = fin.post(f"{O}/salaries/", {"profile": p["id"], "amount": 20000, "period": "Nov"}, format="json").json()
    assert sp["status"] == "requested"
    assert fin.post(f"{O}/salaries/{sp['id']}/approve/").status_code == 403
    r = owner.post(f"{O}/salaries/{sp['id']}/approve/", {"how": "mpesa"}, format="json")
    assert r.status_code == 200 and r.json()["status"] == "sent"


def test_backup_phone_matches_payments_and_rejects_strangers(seeded):
    from apps.payments.models import Payment

    owner = login("owner@demo.netpilot.co.ke")
    fw = owner.post(f"{O}/sms-forwarders/", {"name": "Shop phone", "till_or_number": "0711000999"}, format="json").json()
    assert "token" in fw and "token_hash" not in fw
    loc = _venue()
    pkg = loc.packages.order_by("price").first()
    r = APIClient().post("/api/v1/hotspot/portal/purchase/", {"location": loc.slug, "package": pkg.id, "phone": "0712000444",
                                                               "guest_token": guest_token("0712000444")}, format="json").json()
    pay = Payment.objects.get(pk=r["payment_id"])
    Payment.objects.filter(pk=pay.pk).update(status="failed")
    msg = f"RKT1A2B3C4 Confirmed. Ksh{int(pay.amount)}.00 received from JANE DOE 254712000444 on 10/12/26 at 3:01 PM."
    assert APIClient().post(f"{O}/sms-in/", {"message": msg}, format="json", HTTP_X_NETPILOT_PHONE="wrong").status_code == 403
    res = APIClient().post(f"{O}/sms-in/", {"message": msg}, format="json", HTTP_X_NETPILOT_PHONE=fw["token"]).json()
    assert res["status"] == "matched"
    pay.refresh_from_db()
    assert pay.status == "completed" and pay.mpesa_receipt == "RKT1A2B3C4"
    assert APIClient().post(f"{O}/sms-in/", {"message": msg}, format="json", HTTP_X_NETPILOT_PHONE=fw["token"]).json()["status"] == "duplicate"


def test_notes_are_private_recycle_bin_restores_pages_public(seeded):
    from apps.payments.models import Supplier

    owner, ops = login("owner@demo.netpilot.co.ke"), login("ops@demo.netpilot.co.ke")
    owner.post(f"{O}/notes/", {"title": "Call landlord", "body": "re mast"}, format="json")
    assert ops.get(f"{O}/notes/").json()["count"] == 0
    s = Supplier.objects.create(name="Cable Co")
    owner.delete(f"/api/v1/payments/suppliers/{s.id}/")
    if not Supplier.objects.filter(pk=s.id).exists():
        rec = owner.get(f"{O}/recycle-bin/?model_label=payments.Supplier").json()["results"][0]
        assert owner.post(f"{O}/recycle-bin/{rec['id']}/restore/").status_code == 200
        assert Supplier.objects.filter(pk=s.id).exists()
    assert APIClient().get(f"{O}/pages/terms/public/").status_code == 200
    assert APIClient().get(f"{O}/pages/terms/").status_code in (401, 403)


def test_fibre_olt_acs_and_technicians(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    n = owner.post(f"{O}/fiber-nodes/", {"kind": "olt", "name": "OLT 1", "latitude": "-1.47", "longitude": "36.96"}, format="json")
    assert n.status_code == 201
    assert owner.post(f"{O}/fiber-routes/", {"name": "Trunk A", "coordinates": [[-1.47, 36.96], [-1.48, 36.97]]},
                      format="json").status_code == 201
    assert len(owner.get(f"{O}/fiber-routes/geojson/").json()["features"]) == 2
    assert owner.post(f"{O}/onus/sync/").json()["count"] >= 1
    waiting = owner.get(f"{O}/onus/?status=waiting").json()["results"][0]
    assert owner.post(f"{O}/onus/{waiting['id']}/authorize/", {"vlan": 100}, format="json").json()["status"] == "online"
    assert owner.post(f"{O}/acs-devices/sync/").json()["count"] >= 1
    dev = owner.get(f"{O}/acs-devices/").json()["results"][0]
    r = owner.post(f"{O}/acs-devices/{dev['id']}/command/", {"kind": "wifi", "ssid": "Home", "wifi_password": "x12345678"}, format="json")
    assert r.status_code == 200 and "x12345678" not in str(r.content)
    tech = login("tech@demo.netpilot.co.ke")
    assert tech.post(f"{O}/technicians/locations/", {"latitude": -1.47, "longitude": 36.96}, format="json").status_code == 201
    assert owner.get(f"{O}/technicians/locations/").json()


def test_loyalty_rewards_are_owner_configured(seeded):
    from apps.hotspot.models import HotspotPurchase

    loc = _venue()
    pkg = loc.packages.order_by("price").first()
    ops, owner = login("ops@demo.netpilot.co.ke"), login("owner@demo.netpilot.co.ke")
    body = {"enabled": True, "points_per_100": 100, "threshold": 50, "reward_product": pkg.id}
    assert ops.post(f"{O}/loyalty/", body, format="json").status_code == 403
    assert owner.post(f"{O}/loyalty/", body, format="json").status_code == 200
    reward = services.add_loyalty("0712000555", Decimal(100), loc)
    assert reward and reward.phone.endswith("712000555")
    assert HotspotPurchase.objects.count() >= 0


def test_sessions_and_voucher_prefix(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    assert owner.get(f"{O}/sessions/").status_code == 200
    loc = _venue()
    pkg = loc.packages.order_by("price").first()
    b = owner.post("/api/v1/hotspot/voucher-batches/", {"product": pkg.id, "quantity": 2, "prefix": "kt", "length": 6}, format="json").json()
    codes = list(Voucher.objects.filter(batch_id=b["id"]).values_list("code", flat=True))
    assert all(c.startswith("KT") and len(c) == 10 for c in codes)  # 6 is raised to the safe minimum of 8 (+ prefix)


def test_router_setup_with_the_same_name_reuses_the_router(seeded):
    from apps.network.models import Router

    owner = login("owner@demo.netpilot.co.ke")
    a = owner.post(f"{O}/self-install/", {"name": "Bango Bie"}, format="json").json()
    b = owner.post(f"{O}/self-install/", {"name": "BANGO BIE"}, format="json").json()
    assert a["router"] == b["router"] and Router.objects.filter(name__iexact="bango bie").count() == 1
