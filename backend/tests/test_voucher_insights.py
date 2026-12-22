"""Hotspot vouchers follow-ups: daily voucher report, QR codes that open the sign-in page, shared-code spotting,
codes left per batch."""
from datetime import timedelta

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.core.models import SystemSetting
from apps.hotspot import insights, services
from apps.hotspot.models import HotspotLocation, HotspotSession, Voucher
from apps.notifications.models import Notification
from apps.ops.models import AgentFloatEntry, VoucherAgent

from .conftest import login
from .test_hotspot_reuse import _sold, _venue

pytestmark = pytest.mark.django_db
H = "/api/v1/hotspot"


def _pkg(loc):
    return loc.packages.order_by("price").first()


def _use(v, when):
    Voucher.objects.filter(pk=v.pk).update(first_used_at=when, status="active")


def test_daily_report_counts_sources_money_agents_and_stock(seeded):
    loc = _venue()
    pkg = _pkg(loc)
    day = timezone.localdate() - timedelta(days=1)
    noon = timezone.make_aware(timezone.datetime.combine(day, timezone.datetime.min.time())) + timedelta(hours=12)
    printed = services.generate_batch(pkg, 5, None, loc, name="Shop")          # owner-made: released
    _use(printed.vouchers.first(), noon)
    agent = VoucherAgent.objects.create(name="Kiosk", phone="254711000123", float_balance=1000)
    ab = services.generate_batch(pkg, 2, None, loc, name="Kiosk codes")
    ab.agent = agent
    ab.save(update_fields=["agent"])
    _use(ab.vouchers.first(), noon)
    AgentFloatEntry.objects.filter(pk=AgentFloatEntry.objects.create(agent=agent, kind="topup", amount=500, balance_after=1500).pk).update(created_at=noon)
    sold = _sold(loc)  # M-Pesa sale
    _use(sold, noon)
    r = insights.daily_report(day)
    row = next(p for p in r["packages"] if p["package"] == pkg.name)
    assert (row["printed"], row["agent"], row["mpesa"]) == (1, 1, 1) and row["total"] == 3
    assert r["agent_float_in"] == 500 and r["money_in"] >= 500
    a = next(x for x in r["agents"] if x["agent"] == "Kiosk")
    assert a["codes_used"] == 1 and a["float_paid_in"] == 500
    st = next(s for s in r["stock"] if s["package"] == pkg.name)
    assert st["working"] >= 4  # the 4 unused printed codes (agents' codes aren't shop stock)
    text = insights.report_text(r)
    assert "Kiosk" in text and pkg.name in text and "Money in" in text
    # API + permissions
    owner = login("owner@demo.netpilot.co.ke")
    assert owner.get(f"{H}/voucher-report/?date={day.isoformat()}").json()["codes_used"] == 3
    assert owner.get(f"{H}/voucher-report/?date=2999-01-01").status_code == 400
    assert login("customer@demo.netpilot.co.ke").get(f"{H}/voucher-report/").status_code == 403


def test_report_settings_send_now_and_once_a_day(seeded, monkeypatch):
    owner = login("owner@demo.netpilot.co.ke")
    assert owner.get(f"{H}/voucher-report/settings/").json() == {"enabled": True, "channels": ["in_app", "email"]}
    s = owner.post(f"{H}/voucher-report/settings/", {"channels": ["in_app", "telegram", "fax"]}, format="json").json()
    assert s["channels"] == ["in_app", "telegram"]
    assert login("support@demo.netpilot.co.ke").post(f"{H}/voucher-report/settings/", {"enabled": False}, format="json").status_code == 403
    me = User.objects.get(email="owner@demo.netpilot.co.ke")
    before = Notification.objects.filter(user=me).count()
    assert owner.post(f"{H}/voucher-report/", {}, format="json").json()["sent"] is True
    assert Notification.objects.filter(user=me).count() == before + 1
    # the morning run sends yesterday's report once
    late = timezone.localtime().replace(hour=8)
    monkeypatch.setattr(insights.timezone, "localtime", lambda *a: late)
    SystemSetting.objects.filter(key=f"{insights.SETTING}_for").delete()
    assert insights.send_daily() is not None
    assert insights.send_daily() is None
    # switched off: nothing goes out
    owner.post(f"{H}/voucher-report/settings/", {"enabled": False}, format="json")
    SystemSetting.objects.filter(key=f"{insights.SETTING}_for").delete()
    assert insights.send_daily() is None


def test_printed_cards_carry_a_scan_link_and_the_page_takes_it(seeded):
    loc = _venue()
    b = services.generate_batch(_pkg(loc), 2, None, loc, name="QR")
    rows = login("owner@demo.netpilot.co.ke").get(f"/api/v1/ops/print-vouchers/?batch={b.pk}").json()["rows"]
    assert rows and all(r["scan_url"].endswith(f"/wifi/{loc.slug}?code={r['code']}") for r in rows)
    anywhere = services.generate_batch(_pkg(loc), 1, None, None, name="Any place")
    r = login("owner@demo.netpilot.co.ke").get(f"/api/v1/ops/print-vouchers/?batch={anywhere.pk}").json()["rows"][0]
    assert "/wifi/" in r["scan_url"] and r["scan_url"].endswith(f"?code={r['code']}")


def test_codes_left_per_batch(seeded):
    loc = _venue()
    b = services.generate_batch(_pkg(loc), 4, None, loc, name="Left")
    _use(b.vouchers.first(), timezone.now())
    row = next(x for x in login("owner@demo.netpilot.co.ke").get(f"{H}/voucher-batches/?page_size=100").json()["results"] if x["id"] == b.pk)
    assert row["codes_left"] == 3 and row["codes_used"] == 1


def test_shared_code_is_spotted_alerted_and_can_be_cut_off(seeded):
    cache.clear()
    loc = _venue()
    v = _sold(loc)
    c = APIClient()
    assert c.post(f"{H}/portal/login/", {"location": loc.slug, "code": v.code, "mac": "AA:00:00:00:00:01"}, format="json").status_code == 200
    for i in range(2, 5):  # three other phones try the same code
        assert c.post(f"{H}/portal/login/", {"location": loc.slug, "code": v.code, "mac": f"AA:00:00:00:00:0{i}"}, format="json").status_code == 400
    owner = login("owner@demo.netpilot.co.ke")
    rows = owner.get(f"{H}/shared-codes/").json()["results"]
    row = next(r for r in rows if r["code"] == v.code)
    assert row["refused"] == 3 and row["suspicious"] and row["devices_seen"] >= 4 and row["devices_allowed"] >= 1
    me = User.objects.get(email="owner@demo.netpilot.co.ke")
    assert Notification.objects.filter(user=me, title__contains=v.code).count() == 1  # told once
    c.post(f"{H}/portal/login/", {"location": loc.slug, "code": v.code, "mac": "AA:00:00:00:00:09"}, format="json")
    assert Notification.objects.filter(user=me, title__contains=v.code).count() == 1  # not again the same day
    assert owner.post(f"{H}/vouchers/{v.pk}/revoke/", {"reason": "Shared code"}, format="json").status_code == 200
    v.refresh_from_db()
    assert v.status == "revoked"
    assert login("customer@demo.netpilot.co.ke").get(f"{H}/shared-codes/").status_code == 403


def test_code_used_at_two_venues_is_listed(seeded):
    loc = _venue()
    other = HotspotLocation.objects.create(name="Second venue", slug="second-venue", router=loc.router)
    v = _sold(loc)
    now = timezone.now()
    HotspotSession.objects.create(voucher=v, location=loc, mac_address="AA:00:00:00:00:01", started_at=now, expires_at=now + timedelta(hours=1))
    HotspotSession.objects.create(voucher=v, location=other, mac_address="AA:00:00:00:00:01", started_at=now, expires_at=now + timedelta(hours=1))
    row = next(r for r in insights.shared_codes(7) if r["code"] == v.code)
    assert row["places"] == 2 and row["suspicious"]
