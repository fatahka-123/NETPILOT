"""Second security review (December 2026): each test pins one fix."""
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.hotspot.models import HotspotLocation, HotspotPurchase

from .conftest import guest_token, login

pytestmark = pytest.mark.django_db
P = "/api/v1/hotspot/portal/purchase/"


def _buy(c, phone="0711555001", **extra):
    loc = HotspotLocation.objects.get(slug="kitengela-mall")
    return c.post(P, {"location": loc.slug, "package": loc.packages.first().id, "phone": phone, **extra}, format="json")


# ---------------------------------------------------------------- public Wi-Fi purchases
def test_wifi_purchase_needs_no_sms_code_but_terms_and_a_real_number(seeded):
    """No SMS code: the M-Pesa prompt can only be completed with the phone owner's PIN."""
    c = APIClient()
    assert _buy(c, "0711555001", accept_terms=False).status_code == 400          # terms not accepted
    assert _buy(c, "12345", accept_terms=True).status_code == 400                # not a phone number
    assert _buy(c, "0711555001", accept_terms=True).status_code == 201


def test_paying_gives_the_device_a_sign_in_for_reconnect(seeded):
    me = APIClient()
    r = _buy(me, "0711555002", accept_terms=True).json()
    pid = r["purchase_id"]
    st = me.get(f"{P}{pid}/?token={r['token']}").json()
    assert "guest_token" not in st                                             # not paid yet: nothing
    me.post(f"{P}{pid}/simulate/", {"success": True, "token": r["token"]}, format="json")
    st = me.get(f"{P}{pid}/?token={r['token']}").json()
    plans = me.post("/api/v1/hotspot/portal/me/", {"location": "kitengela-mall", "guest_token": st["guest_token"]}, format="json")
    assert plans.status_code == 200 and plans.json()["phone"] == "254711555002" and plans.json()["plans"]


def test_reconnect_on_a_new_device_with_the_mpesa_code(seeded):
    from apps.payments.models import Payment

    me = APIClient()
    r = _buy(me, "0711555006", accept_terms=True).json()
    me.post(f"{P}{r['purchase_id']}/simulate/", {"success": True, "token": r["token"]}, format="json")
    receipt = Payment.objects.filter(hotspot_purchase_id=r["purchase_id"]).first().mpesa_receipt
    v = "/api/v1/hotspot/portal/verify/"
    assert APIClient().post(v, {"phone": "0711555006", "receipt": "WRONG12345"}, format="json").status_code == 400
    assert APIClient().post(v, {"phone": "0711555999", "receipt": receipt}, format="json").status_code == 400  # other number
    ok = APIClient().post(v, {"phone": "0711555006", "receipt": receipt.lower()}, format="json")
    assert ok.status_code == 200 and ok.json()["guest_token"]


def test_someone_on_the_same_wifi_cannot_read_or_fake_my_code(seeded):
    me, stranger = APIClient(), APIClient()  # same venue = same internet address
    r = _buy(me, "0711555003", guest_token=guest_token("0711555003")).json()
    pid = r["purchase_id"]
    assert stranger.get(f"{P}{pid}/").status_code == 403
    assert stranger.get(f"{P}{pid}/?token=wrong").status_code == 403
    assert stranger.post(f"{P}{pid}/simulate/", {"success": True}, format="json").status_code == 403
    assert me.post(f"{P}{pid}/simulate/", {"success": True, "token": r["token"]}, format="json").status_code == 200
    st = me.get(f"{P}{pid}/?token={r['token']}").json()
    assert st["status"] == "paid" and st["voucher"]["code"]


def test_payment_prompts_to_one_number_are_limited(seeded):
    c = APIClient()
    codes = [_buy(c, "0711555004", accept_terms=True).status_code for _ in range(4)]
    assert codes[:2] == [201, 201] and 400 in codes[2:]
    assert HotspotPurchase.objects.filter(phone="254711555004").count() == 2


# ---------------------------------------------------------------- SMS codes
def test_sms_codes_are_limited_per_number(seeded):
    from rest_framework.exceptions import Throttled

    from apps.accounts.services import issue_otp

    for _ in range(3):
        issue_otp("254711555005", "hotspot_login")
    with pytest.raises(Throttled):
        issue_otp("254711555005", "hotspot_login")
    issue_otp("254711555006", "hotspot_login")  # other numbers unaffected


# ---------------------------------------------------------------- hotspot admin input
def test_hotspot_admin_rejects_junk_numbers_without_crashing(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    H = "/api/v1/hotspot/admin"
    assert owner.get(f"{H}/payments/?limit=abc").status_code == 400
    assert owner.get(f"{H}/payments/?days=-5").status_code == 400
    assert owner.get(f"{H}/payments/?limit=999999").status_code == 200   # clamped, not refused
    bad = [{"name": "X", "price": "abc", "minutes": 60}, {"name": "X", "price": 20, "minutes": 60, "data_cap_mb": -1},
           {"name": "X", "price": 20, "minutes": 60, "devices": 0}, {"name": "X", "price": "NaN", "minutes": 60}]
    for body in bad:
        assert owner.post(f"{H}/packages/", body, format="json").status_code == 400, body
    pkg = owner.post(f"{H}/packages/", {"name": "Test hour", "price": 20, "minutes": 60}, format="json").json()
    r = owner.patch(f"{H}/packages/{pkg['id']}/", {"is_active": "false"}, format="json")
    assert r.status_code == 200 and r.json()["is_active"] is False


def test_router_files_cannot_be_hijacked_through_names(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    H = "/api/v1/hotspot/admin"
    r = owner.post(f"{H}/locations/setup/", {"name": "Cafe\n/system reset-configuration", "address": "Main St",
                                             "portal_title": "<script>alert(1)</script>$(username)"}, format="json")
    assert r.status_code == 201, r.content
    lid = r.json()["id"]
    text = owner.get(f"{H}/locations/{lid}/router-script/").content.decode()
    assert "\n/system reset-configuration" not in text
    page = owner.get(f"{H}/locations/{lid}/router-script/?file=login&download=1").content.decode()
    assert "<script>alert(1)</script>" not in page and "$(username)" not in page


@pytest.mark.parametrize("host", ["127.0.0.1", "169.254.169.254", "localhost", "0.0.0.0", "bad host;rm"])
def test_router_cannot_point_at_the_server_itself(seeded, host):
    owner = login("owner@demo.netpilot.co.ke")
    r = owner.post("/api/v1/hotspot/admin/locations/setup/", {"name": "Cafe", "address": "Main St",
                                                               "new_router": {"name": "R1", "host": host}}, format="json")
    assert r.status_code == 400
    r = owner.post("/api/v1/network/routers/", {"name": "R2", "host": host, "role": "core"}, format="json")
    assert r.status_code == 400


def test_private_router_addresses_still_work(seeded):
    from apps.network.validators import validate_router_host

    for h in ("10.8.0.2", "192.168.88.1", "router1.example.co.ke", "41.90.1.2"):
        assert validate_router_host(h) == h


# ---------------------------------------------------------------- security alerts
def test_nobody_clears_an_alarm_about_themselves(seeded):
    from apps.accounts.models import User
    from apps.core.models import SecurityAlert

    noc = User.objects.get(email="noc@demo.netpilot.co.ke")
    a = SecurityAlert.objects.create(severity="warning", kind="access", code="x", title="t", detail="d", actor=noc)
    c = login("noc@demo.netpilot.co.ke")
    if c.get("/api/v1/core/security-alerts/").status_code == 200:  # only if this role can see alerts at all
        assert c.post(f"/api/v1/core/security-alerts/{a.id}/acknowledge/", {}, format="json").status_code == 403
    owner = login("owner@demo.netpilot.co.ke")
    assert owner.post(f"/api/v1/core/security-alerts/{a.id}/acknowledge/", {}, format="json").status_code == 200


def test_only_the_owner_bulk_clears_alerts(seeded):
    from apps.accounts.models import User

    u = User.objects.get(email="noc@demo.netpilot.co.ke")
    u.extra_permissions = list(set((u.extra_permissions or []) + ["audit.view"]))
    u.save()
    assert login("noc@demo.netpilot.co.ke").post("/api/v1/core/security-alerts/acknowledge_all/", {}, format="json").status_code == 403
    assert login("owner@demo.netpilot.co.ke").post("/api/v1/core/security-alerts/acknowledge_all/", {}, format="json").status_code == 200


# ---------------------------------------------------------------- WhatsApp, agents, misc
def test_whatsapp_link_code_guessing_is_paused(seeded):
    from apps.customers.models import Customer
    from apps.notifications import whatsapp_bot as bot
    from apps.notifications.models import WhatsAppConversation

    conv = WhatsAppConversation.objects.create(phone="254799000111")
    for _ in range(5):
        bot._try_link_code(conv, "LINK 000000")
    lc = bot.new_link_code(Customer.objects.first())
    bot._try_link_code(conv, f"LINK {lc.code}")
    conv.refresh_from_db()
    assert conv.customer_id is None  # even the right code is refused during the pause


def test_agent_cannot_report_usage_for_another_site(seeded):
    import hashlib

    from apps.network.models import AgentToken, DistributionNode
    from apps.subscriptions.models import Subscription

    sub = Subscription.objects.filter(pppoe__isnull=False).select_related("pppoe__router").first()
    if not sub:
        pytest.skip("no PPPoE subscriber in demo data")
    other = DistributionNode.objects.exclude(pk=getattr(sub.pppoe.router, "node_id", None)).first()
    if not other:
        pytest.skip("only one site in demo data")
    AgentToken.objects.create(name="t", node=other, token_hash=hashlib.sha256(b"secret-agent").hexdigest(), is_active=True)
    before = sub.usage.count()
    r = APIClient().post("/api/v1/network/ingest/", {"usage": [{"username": sub.pppoe.username, "bytes_in": 10**12,
                         "bytes_out": 1, "period_start": "2026-12-01T00:00:00Z", "period_end": "2026-12-01T01:00:00Z"}]},
                         format="json", HTTP_AUTHORIZATION="Agent secret-agent")
    assert r.status_code in (200, 201) and r.json().get("accepted", 0) == 0
    if before is not None:
        assert sub.usage.count() == before


def test_raw_database_admin_and_api_map_are_closed(client):
    assert client.get("/django-admin/").status_code == 404
    assert client.get("/api/schema/").status_code in (401, 403)


def test_buying_wifi_sends_no_sms_by_default(seeded, monkeypatch):
    import apps.notifications.providers as prov

    sent = []
    monkeypatch.setattr(prov, "send_sms", lambda to, text, *a, **k: sent.append(to))
    me = APIClient()
    r = _buy(me, "0711555007", accept_terms=True).json()
    me.post(f"{P}{r['purchase_id']}/simulate/", {"success": True, "token": r["token"]}, format="json")
    assert HotspotPurchase.objects.get(pk=r["purchase_id"]).status == "paid" and not sent
