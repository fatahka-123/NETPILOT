"""Smoke + behaviour tests for every ecosystem module."""
import pytest
from rest_framework.test import APIClient
from .conftest import guest_token

LIST_ENDPOINTS = {
    "owner": ["/api/v1/core/company/", "/api/v1/core/integrations/", "/api/v1/core/audit-logs/", "/api/v1/accounts/roles/matrix/",
              "/api/v1/accounts/employees/", "/api/v1/customers/customers/", "/api/v1/catalog/products/", "/api/v1/subscriptions/subscriptions/",
              "/api/v1/network/overview/", "/api/v1/network/routers/", "/api/v1/network/incidents/", "/api/v1/payments/summary/",
              "/api/v1/payments/cash-flow/", "/api/v1/notifications/templates/", "/api/v1/support/analytics/", "/api/v1/ai/predictive/bandwidth/",
              "/api/v1/ai/predictive/churn/", "/api/v1/ai/predictive/anomalies/", "/api/v1/coverage/expansion/", "/api/v1/coverage/map/",
              "/api/v1/hotspot/locations/", "/api/v1/rewards/report/", "/api/v1/partners/partners/", "/api/v1/analytics/executive/",
              "/api/v1/analytics/bi/", "/api/v1/market/stats/", "/api/v1/academy/admin-report/", "/api/v1/entertainment/analytics/",
              "/api/v1/core/search/?q=NP26"],
    "customer": ["/api/v1/customers/customers/me/", "/api/v1/quality/health-score/", "/api/v1/quality/history/", "/api/v1/rewards/dashboard/",
                 "/api/v1/payments/wallet/balance/", "/api/v1/home/devices/", "/api/v1/cloud/account/", "/api/v1/smartliving/properties/",
                 "/api/v1/notifications/inbox/", "/api/v1/notifications/preferences/", "/api/v1/hotspot/me/", "/api/v1/academy/courses/my_learning/",
                 "/api/v1/careers/jobs/recommended/", "/api/v1/entertainment/items/recommended/", "/api/v1/accounts/sessions/"],
    "business": ["/api/v1/business/accounts/dashboard/", "/api/v1/business/branches/"],
    "vendor": ["/api/v1/market/vendors/dashboard/"],
    "partner": ["/api/v1/partners/partners/dashboard/"],
}

PUBLIC = ["/api/v1/catalog/products/", "/api/v1/catalog/bundles/", "/api/v1/coverage/zones/", "/api/v1/network/incidents/status_page/",
          "/api/v1/ai/knowledge/", "/api/v1/hotspot/portal/kitengela-mall/", "/api/v1/hotspot/locations/nearby/?lat=-1.47&lng=36.95",
          "/api/v1/academy/courses/", "/api/v1/market/listings/", "/api/v1/community/posts/", "/api/v1/careers/jobs/",
          "/api/v1/entertainment/items/", "/api/v1/cloud/plans/", "/api/v1/core/announcements/", "/health/"]


@pytest.mark.django_db
@pytest.mark.parametrize("role", list(LIST_ENDPOINTS))
def test_role_dashboards(seeded, as_user, role):
    c = as_user(role)
    for url in LIST_ENDPOINTS[role]:
        r = c.get(url)
        assert r.status_code == 200, f"{role} {url} -> {r.status_code} {r.content[:300]}"


@pytest.mark.django_db
def test_public_endpoints(seeded):
    c = APIClient()
    for url in PUBLIC:
        assert c.get(url).status_code == 200, url


@pytest.mark.django_db
def test_package_recommendation_explains(seeded):
    r = APIClient().post("/api/v1/catalog/products/recommend/", {"household_members": 4, "devices": 8, "streaming": "hd",
                                                                 "remote_work": True}, format="json").json()
    assert r["recommendations"] and r["explanation"] and float(r["estimated_need_mbps"]) > 10


@pytest.mark.django_db
def test_hotspot_purchase_to_voucher_login(seeded, settings):
    settings.MPESA = {**settings.MPESA, "CALLBACK_TOKEN": "t"}
    from apps.hotspot.models import HotspotLocation
    from apps.payments.models import Payment
    from apps.payments.services import simulate_demo_callback

    c = APIClient()
    loc = HotspotLocation.objects.get(slug="kitengela-mall")
    pkg = loc.packages.first()
    r = c.post("/api/v1/hotspot/portal/purchase/", {"location": loc.slug, "package": pkg.id, "phone": "0711222333",
                                                    "mac": "AA:BB:CC:DD:EE:FF", "guest_token": guest_token("0711222333")},
               format="json")
    assert r.status_code == 201, r.content
    simulate_demo_callback(Payment.objects.get(pk=r.json()["payment_id"]))
    st = c.get(f"/api/v1/hotspot/portal/purchase/{r.json()['purchase_id']}/?token={r.json()['token']}").json()
    assert st["status"] == "paid" and st["voucher"]
    login = c.post("/api/v1/hotspot/portal/login/", {"location": loc.slug, "code": st["voucher"]["code"], "mac": "AA:BB:CC:DD:EE:FF"},
                   format="json").json()
    assert login["remaining_seconds"] > 0 and login["login_url"]


@pytest.mark.django_db
def test_referral_reward_and_fraud_check(seeded):
    from apps.customers.models import Customer
    from apps.payments.wallet import wallet_balance

    jane = Customer.objects.get(user__email="customer@demo.netpilot.co.ke")
    code = jane.referral_code.code
    c = APIClient()
    r = c.post("/api/v1/accounts/register/", {"email": "friend@example.com", "phone": "0700111222", "first_name": "Friend",
                                              "last_name": "One", "password": "Str0ng!Passw0rd", "accept_privacy": True,
                                              "referral_code": code}, format="json")
    assert r.status_code == 201
    friend = Customer.objects.get(user__email="friend@example.com")
    from apps.catalog.models import Product
    from apps.payments.services import initiate_payment, simulate_demo_callback
    from apps.subscriptions.models import Subscription

    p = Product.objects.get(code="home-basic-10")
    sub = Subscription.objects.create(customer=friend, package=p)
    pay = initiate_payment(customer=friend, purpose="subscription", subscription=sub, product=p, phone="0700111222")
    simulate_demo_callback(pay)
    assert jane.referrals_made.get(referred=friend).status == "rewarded"
    assert wallet_balance(jane) >= 300


@pytest.mark.django_db
def test_academy_enroll_complete_certificate(seeded, as_user):
    c = as_user("customer")
    assert c.post("/api/v1/academy/courses/networking-fundamentals/enroll/", {}, format="json").status_code == 201
    lessons = c.get("/api/v1/academy/lessons/?course=" + str(__import__("apps.academy.models", fromlist=["Course"]).Course.objects.get(slug="networking-fundamentals").id)).json()["results"]
    for l in lessons:
        assert c.post(f"/api/v1/academy/lessons/{l['id']}/complete/").status_code == 200
    from apps.academy.models import Quiz

    q = Quiz.objects.get(course__slug="networking-fundamentals")
    qd = c.get(f"/api/v1/academy/quizzes/{q.id}/").json()
    assert "correct_index" not in qd["questions"][0]
    answers = {str(x.id): x.correct_index for x in q.questions.all()}
    assert c.post(f"/api/v1/academy/quizzes/{q.id}/attempt/", {"answers": answers}, format="json").json()["attempt"]["passed"]
    mine = c.get("/api/v1/academy/courses/my_learning/").json()
    done = [e for e in (mine if isinstance(mine, list) else mine) if e["course_title"] == "Networking Fundamentals"][0]
    assert done["status"] == "completed" and done["certificate"]
    code = done["certificate"]["verification_code"]
    assert APIClient().get(f"/api/v1/academy/verify/{code}/").json()["valid"] is True


@pytest.mark.django_db
def test_market_order_flow(seeded, as_user):
    from apps.market.models import Listing
    from apps.payments.models import Payment
    from apps.payments.services import simulate_demo_callback

    c = as_user("customer")
    l = Listing.objects.filter(stock__isnull=False).first()
    r = c.post("/api/v1/market/orders/", {"items": [{"listing": l.id, "quantity": 1}]}, format="json")
    assert r.status_code == 201, r.content
    oid = r.json()["id"]
    pay = c.post(f"/api/v1/market/orders/{oid}/pay/", {"phone": "0722000001"}, format="json").json()
    simulate_demo_callback(Payment.objects.get(pk=pay["id"]))
    v = as_user("vendor")
    assert v.post(f"/api/v1/market/orders/{oid}/dispatch/", {"tracking_reference": "G4S-1"}, format="json").json()["status"] == "shipped"
    assert c.post(f"/api/v1/market/orders/{oid}/confirm_delivery/").json()["status"] == "delivered"


@pytest.mark.django_db
def test_cloud_upload_download_share(seeded, as_user):
    import io

    c = as_user("customer")
    f = io.BytesIO(b"hello netpilot")
    f.name = "notes.txt"
    r = c.post("/api/v1/cloud/files/", {"file": f}, format="multipart")
    assert r.status_code == 201, r.content
    fid = r.json()["id"]
    assert c.get(f"/api/v1/cloud/files/{fid}/download/").content == b"hello netpilot"
    from apps.cloud.models import FileVersion

    assert b"hello netpilot" not in FileVersion.objects.get(file_id=fid).blob.read()  # encrypted at rest
    s = c.post("/api/v1/cloud/shares/", {"file": fid, "password": "pw123"}, format="json").json()
    anon = APIClient()
    assert anon.post(f"/api/v1/cloud/s/{s['token']}/", {"password": "bad"}, format="json").status_code == 401
    assert anon.post(f"/api/v1/cloud/s/{s['token']}/", {"password": "pw123"}, format="json").content == b"hello netpilot"


@pytest.mark.django_db
def test_smart_home_command_and_automation(seeded, as_user):
    c = as_user("customer")
    prop = c.get("/api/v1/smartliving/properties/").json()["results"][0]
    dash = c.get(f"/api/v1/smartliving/properties/{prop['id']}/dashboard/").json()
    light = [d for r in dash["rooms"] for d in r["devices"] if d["device_type"] == "light"][0]
    r = c.post(f"/api/v1/smartliving/devices/{light['id']}/command/", {"command": "turn_on", "params": {"brightness": 70}}, format="json")
    assert r.json()["state"]["on"] is True and r.json()["simulated"] is True
    a = c.post("/api/v1/smartliving/automations/", {"property": prop["id"], "name": "Lights off", "trigger_type": "manual",
                                                    "actions": [{"device": light["id"], "command": "turn_off"}]}, format="json").json()
    c.post(f"/api/v1/smartliving/automations/{a['id']}/run/")
    from apps.smartliving.models import SmartDevice

    assert SmartDevice.objects.get(pk=light["id"]).state["on"] is False


@pytest.mark.django_db
def test_careers_fraud_detection(seeded, as_user):
    b = as_user("business")
    r = b.post("/api/v1/careers/jobs/", {"title": "Data entry", "description": "Pay a registration fee of KES 1000 to be shortlisted. "
                                                                               "Contact on WhatsApp only.", "job_type": "part_time"},
               format="json").json()
    assert r["status"] == "flagged" and r["fraud_signals"]


@pytest.mark.django_db
def test_community_scam_blocked_and_privacy(seeded, as_user):
    c = as_user("customer")
    assert c.post("/api/v1/community/listings/", {"kind": "sell", "title": "Loan", "description": "Send money first to get a loan"},
                  format="json").status_code == 400
    posts = APIClient().get("/api/v1/community/posts/").json()["results"]
    assert all("@" not in p["author_display"] for p in posts)


@pytest.mark.django_db
def test_outage_credit_policy(seeded):
    from datetime import timedelta

    from django.utils import timezone

    from apps.network.models import NetworkIncident, Router
    from apps.subscriptions.models import Subscription
    from apps.subscriptions.services import apply_outage_credits

    r = Router.objects.get(name="KTG-CORE-CCR2004")
    sub = Subscription.objects.filter(status="active", pppoe__router=r).first() or Subscription.objects.filter(status="active").first()
    before = sub.expires_at
    inc = NetworkIncident.objects.create(reference="INCTEST", title="t", started_at=timezone.now() - timedelta(hours=6),
                                         resolved_at=timezone.now(), status="resolved")
    inc.affected_zones.add(sub.customer.coverage_zone)
    assert apply_outage_credits(inc) >= 1
    sub.refresh_from_db()
    assert sub.expires_at > before


@pytest.mark.django_db
def test_reports_pdf_and_csv(seeded, as_user):
    o = as_user("owner")
    r = o.get("/api/v1/analytics/reports/financial/?format_type=pdf")
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
    r = o.get("/api/v1/customers/customers/export/")
    assert r.status_code == 200 and b"Account" in r.content


def test_portal_demo_simulate_issues_voucher(seeded):
    from apps.hotspot.models import HotspotLocation

    c = APIClient()
    loc = HotspotLocation.objects.get(slug="kitengela-mall")
    r = c.post("/api/v1/hotspot/portal/purchase/", {"location": loc.slug, "package": loc.packages.first().id, "phone": "0711222334",
                                                    "guest_token": guest_token("0711222334")}, format="json").json()
    assert r["demo"] is True
    assert c.post(f"/api/v1/hotspot/portal/purchase/{r['purchase_id']}/simulate/", {"success": True, "token": r["token"]},
                  format="json").status_code == 200
    st = c.get(f"/api/v1/hotspot/portal/purchase/{r['purchase_id']}/?token={r['token']}").json()
    assert st["status"] == "paid" and st["voucher"]["code"]


def test_partner_refer_creates_attributed_lead(seeded, as_user):
    from apps.coverage.models import Lead
    from apps.partners.models import Partner

    Partner.objects.filter(user__email="partner@demo.netpilot.co.ke").update(status="active")
    c = as_user("partner")
    r = c.post("/api/v1/partners/partners/refer/", {"name": "Grace W", "phone": "0722111000", "interest": "business"}, format="json")
    assert r.status_code == 201, r.content
    lead = Lead.objects.get(pk=r.json()["id"])
    assert lead.source == "partner" and lead.partner.user.email == "partner@demo.netpilot.co.ke"
    assert c.get("/api/v1/partners/partners/my_leads/").json()[0]["name"] == "Grace W"
    # customers can't refer as partners
    assert as_user("customer").post("/api/v1/partners/partners/refer/", {"name": "x", "phone": "0722111001"}, format="json").status_code in (403, 404)


def test_vendor_sees_own_draft_listings_only_with_mine(seeded, as_user):
    v = as_user("vendor")
    mine = v.get("/api/v1/market/listings/?mine=1").json()["results"]
    public = APIClient().get("/api/v1/market/listings/").json()["results"]
    assert len(mine) >= 1 and all(l["status"] == "approved" for l in public)


def test_portal_otp_shows_code_only_in_demo_mode(seeded, settings):
    from apps.accounts.services import verify_otp

    c = APIClient()
    r = c.post("/api/v1/hotspot/portal/otp/", {"phone": "0711000999", "accept_terms": True}, format="json").json()
    assert r["demo_code"] and verify_otp("254711000999", "hotspot_login", r["demo_code"])
    settings.SMS = {**settings.SMS, "MODE": "sandbox"}
    from apps.core import integrations
    orig = integrations.integration_mode
    try:
        integrations.integration_mode = lambda kind: "sandbox" if kind == "sms" else orig(kind)
        import apps.notifications.providers as prov
        prov_orig = prov.send_sms
        prov.send_sms = lambda to, text: {"status": "sent"}
        r2 = c.post("/api/v1/hotspot/portal/otp/", {"phone": "0711000998", "accept_terms": True}, format="json").json()
        assert "demo_code" not in r2
    finally:
        integrations.integration_mode = orig
        prov.send_sms = prov_orig
