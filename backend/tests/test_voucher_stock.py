"""Hotspot vouchers: unguessable codes in four formats, guess lockout, automatic stock that follows demand,
unused/used lists, delete rules, voucher customers and the agent sales report."""
from collections import Counter
from datetime import timedelta

import pytest
from django.core.cache import cache
from django.utils import timezone

from apps.hotspot import services, stock
from apps.hotspot.models import Voucher, VoucherBatch, VoucherStockRule
from apps.notifications.models import Notification

from .conftest import login
from .test_hotspot_reuse import _venue

pytestmark = pytest.mark.django_db
H = "/api/v1/hotspot"


def _pkg(loc):
    return loc.packages.order_by("price").first()


def test_formats_lengths_and_no_lookalikes(seeded):
    loc = _venue()
    for fmt, short in (("numbers", 12), ("upper", 8), ("lower", 8), ("mixed", 8)):
        b = services.generate_batch(_pkg(loc), 50, None, loc, code_format=fmt, length=4, prefix="kt")
        codes = list(b.vouchers.values_list("code", flat=True))
        body = [c[2:] if fmt != "numbers" else c for c in codes]  # numbers drop the letter prefix
        assert all(len(c) >= short for c in body), fmt
        allowed = set(Voucher.ALPHABETS[fmt])
        assert all(set(c) <= allowed for c in body), fmt
        assert not any(ch in "".join(body) for ch in "0O1Il"), fmt
    assert len({c.lower() for c in Voucher.objects.values_list("code", flat=True)}) == Voucher.objects.count()  # unique ignoring case


def test_codes_are_unpredictable(seeded):
    loc = _venue()
    b = services.generate_batch(_pkg(loc), 3000, None, loc, code_format="upper", length=10)
    codes = list(b.vouchers.values_list("code", flat=True))
    assert len(set(codes)) == 3000
    counts = Counter("".join(codes))  # every character used about equally often (no favourite characters)
    expected = 30000 / len(Voucher.ALPHABETS["upper"])
    assert all(0.8 * expected < n < 1.2 * expected for n in counts.values())
    by_id = list(b.vouchers.order_by("id").values_list("code", flat=True))  # codes made one after another share nothing
    same = sum(a == c for x, y in zip(by_id, by_id[1:]) for a, c in zip(x, y))
    assert same / (len(by_id) - 1) < 1.0  # ~0.32 expected by chance


def test_login_any_case_and_guess_lockout(seeded):
    cache.clear()
    loc = _venue()
    b = services.generate_batch(_pkg(loc), 2, None, loc, code_format="mixed", length=10)
    good = b.vouchers.first().code
    c = login("owner@demo.netpilot.co.ke")
    c.credentials()  # anonymous portal call
    r = c.post(f"{H}/portal/login/", {"location": loc.slug, "code": good.swapcase(), "mac": "AA:BB:CC:00:11:01"}, format="json")
    assert r.status_code == 200, r.content
    for _ in range(5):
        assert c.post(f"{H}/portal/login/", {"location": loc.slug, "code": "NOPE1234XY", "mac": "AA:BB:CC:00:11:02"}, format="json").status_code == 400
    locked = c.post(f"{H}/portal/login/", {"location": loc.slug, "code": b.vouchers.last().code, "mac": "AA:BB:CC:00:11:02"}, format="json")
    assert locked.status_code == 400 and "Too many wrong codes" in str(locked.json())
    cache.clear()
    before = Notification.objects.count()
    for i in range(services.VENUE_ALERT_AT):
        services.record_wrong_code(loc, f"AA:BB:CC:00:12:{i:02d}", None)
    assert Notification.objects.count() > before  # staff told someone may be guessing


def test_stock_rule_refills_to_demand_and_replaces_used_and_stale(seeded):
    loc = _venue()
    owner = login("owner@demo.netpilot.co.ke")
    r = owner.post(f"{H}/voucher-stock/", {"product": _pkg(loc).id, "location": loc.id, "min_stock": 20, "max_stock": 200, "cover_days": 3,
                                           "sell_by_days": 30, "code_format": "upper", "length": 10, "prefix": "KT"}, format="json")
    assert r.status_code == 201, r.content
    rule = VoucherStockRule.objects.get(pk=r.json()["id"])
    res = stock.run_rule(rule)
    assert res["made"] == 20
    batch = VoucherBatch.objects.filter(auto_rule=rule).latest("id")
    assert batch.approved_at is None  # finance releases it (no auto-release)
    assert stock.run_rule(rule)["made"] == 0  # waiting codes count: no flood of batches
    services.release_batch(batch, login_user("finance@demo.netpilot.co.ke"))
    now = timezone.now()
    used = list(batch.vouchers.all()[:15])  # busy week: 15 used → 15/7 a day × 3 days = 7 → min 20 still wins
    Voucher.objects.filter(pk__in=[v.pk for v in used]).update(first_used_at=now - timedelta(days=1), status="active")
    res = stock.run_rule(rule)
    assert res["made"] == 15  # used codes replaced
    rule.cover_days = 20  # demand-based: 15/7 × 20 = 43 wanted
    rule.save()
    res = stock.run_rule(rule)
    assert res["wanted"] == 43 and res["unused"] + res["made"] == 43
    stale = batch.vouchers.filter(first_used_at__isnull=True)
    stale.update(created_at=now - timedelta(days=40))
    n = stale.count()
    res = stock.run_rule(rule)
    assert res["retired"] == n and res["made"] == n  # old unsold codes retired and replaced
    assert not Voucher.objects.filter(pk__in=[v.pk for v in stale], status="available").exists()


def login_user(email):
    from apps.accounts.models import User

    return User.objects.get(email=email)


def test_auto_release_owner_only_and_rule_validation(seeded):
    loc = _venue()
    ops = login("ops@demo.netpilot.co.ke")
    base = {"product": _pkg(loc).id, "location": loc.id, "min_stock": 5, "max_stock": 50, "code_format": "upper", "length": 10}
    assert ops.post(f"{H}/voucher-stock/", {**base, "auto_release": True}, format="json").status_code in (400, 403)
    assert login("owner@demo.netpilot.co.ke").post(f"{H}/voucher-stock/", {**base, "length": 6}, format="json").status_code == 400  # guessable
    assert login("owner@demo.netpilot.co.ke").post(f"{H}/voucher-stock/", {**base, "code_format": "numbers", "length": 8}, format="json").status_code == 400
    r = login("owner@demo.netpilot.co.ke").post(f"{H}/voucher-stock/", {**base, "auto_release": True}, format="json")
    assert r.status_code == 201, r.content
    stock.run_rule(VoucherStockRule.objects.get(pk=r.json()["id"]))
    assert VoucherBatch.objects.filter(auto_rule_id=r.json()["id"]).latest("id").approved_at is not None
    assert login("owner@demo.netpilot.co.ke").get(f"{H}/voucher-stock/{r.json()['id']}/preview/").json()["ready"] == 5


def test_unused_used_lists_and_delete_rules(seeded):
    from apps.ops.models import VoucherAgent

    loc = _venue()
    owner = login("owner@demo.netpilot.co.ke")
    b = services.generate_batch(_pkg(loc), 6, None, loc)
    agent = VoucherAgent.objects.create(name="Kiosk", phone="0711000123")
    ab = services.generate_batch(_pkg(loc), 2, None, loc)
    VoucherBatch.objects.filter(pk=ab.pk).update(agent=agent)
    v = b.vouchers.first()
    Voucher.objects.filter(pk=v.pk).update(first_used_at=timezone.now(), status="active")
    unused = owner.get(f"{H}/vouchers/?used=0&page_size=500").json()["results"]
    used = owner.get(f"{H}/vouchers/?used=1&page_size=500").json()["results"]
    assert v.id in [x["id"] for x in used] and v.id not in [x["id"] for x in unused]
    r = owner.post("/api/v1/ops/voucher-bulk/", {"action": "delete_all_unused", "filters": {"location": loc.id}}, format="json")
    assert r.status_code == 200 and r.json()["deleted"] >= 5
    assert Voucher.objects.filter(pk=v.pk).exists() and ab.vouchers.count() == 2  # used + agent-paid codes kept
    assert login("ops@demo.netpilot.co.ke").post("/api/v1/ops/voucher-bulk/", {"action": "delete_old_used"}, format="json").status_code == 403
    Voucher.objects.filter(pk=v.pk).update(expires_at=timezone.now() - timedelta(days=100), status="expired")
    assert owner.post("/api/v1/ops/voucher-bulk/", {"action": "delete_old_used"}, format="json").json()["deleted"] >= 1


def test_voucher_customers_and_agent_sales(seeded):
    from apps.hotspot.models import HotspotSession
    from apps.ops.models import VoucherAgent

    loc = _venue()
    owner = login("owner@demo.netpilot.co.ke")
    agent = VoucherAgent.objects.create(name="Mama Mboga", phone="0711000124", commission_percent=10)
    b = services.generate_batch(_pkg(loc), 3, None, loc)
    VoucherBatch.objects.filter(pk=b.pk).update(agent=agent)
    v = b.vouchers.first()
    now = timezone.now()
    Voucher.objects.filter(pk=v.pk).update(first_used_at=now, status="active", expires_at=now + timedelta(hours=1))
    HotspotSession.objects.create(voucher=v, location=loc, phone="254711222444", mac_address="AA:BB:CC:00:13:01", started_at=now,
                                  expires_at=now + timedelta(hours=1), status="active")
    vc = owner.get("/api/v1/ops/lists/vouchers/").json()["results"]
    assert any(r["username"] == v.code and r["method"] == "Agent voucher" for r in vc)
    d = owner.get(f"/api/v1/ops/agent-sales/?agent={agent.id}").json()
    t = d["tiles"]
    price = float(_pkg(loc).price)
    assert t["issued"] == 3 and t["sold"] == 1 and t["unsold"] == 2
    assert float(t["sold_value"]) == price and float(t["commission"]) == round(3 * price * 0.1, 2)
    sold = owner.get(f"/api/v1/ops/agent-sales/?agent={agent.id}&status=sold").json()["results"]
    assert len(sold) == 1 and sold[0]["customer"] == "254711222444" and sold[0]["batch"]


# ------------------------------------------------------------------ Dec 22 voucher review
def test_one_rule_per_package_and_place_in_plain_words(seeded):
    loc = _venue()
    owner = login("owner@demo.netpilot.co.ke")
    base = {"product": _pkg(loc).id, "location": loc.id, "min_stock": 5, "max_stock": 50, "code_format": "upper", "length": 10}
    first = owner.post(f"{H}/voucher-stock/", base, format="json")
    assert first.status_code == 201
    again = owner.post(f"{H}/voucher-stock/", base, format="json")
    assert again.status_code == 400 and "already a stock rule" in str(again.json())
    # editing the existing rule is still fine
    assert owner.patch(f"{H}/voucher-stock/{first.json()['id']}/", {"min_stock": 8}, format="json").status_code == 200


def test_agent_needs_a_real_phone_and_sane_commission(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    O = "/api/v1/ops"
    assert owner.post(f"{O}/agents/", {"name": "Shop", "phone": "Mama Mboga Shop"}, format="json").status_code == 400
    assert owner.post(f"{O}/agents/", {"name": "Shop", "phone": "0712000333", "commission_percent": "90"}, format="json").status_code == 400
    a = owner.post(f"{O}/agents/", {"name": "Shop", "phone": "0712 000 333", "commission_percent": "10"}, format="json")
    assert a.status_code == 201 and a.json()["phone"] == "254712000333"
    assert owner.patch(f"{O}/agents/{a.json()['id']}/", {"phone": "abc"}, format="json").status_code == 400


def test_export_shows_kenya_time_and_print_marks_only_the_printed_batch(seeded):
    loc = _venue()
    owner = login("owner@demo.netpilot.co.ke")
    b1 = services.generate_batch(_pkg(loc), 2, None, loc, name="Same name")
    b2 = services.generate_batch(_pkg(loc), 2, None, loc, name="Same name")
    ids = list(b1.vouchers.values_list("pk", flat=True))
    csv_text = owner.post("/api/v1/ops/voucher-bulk/", {"ids": ids, "action": "export"}, format="json").content.decode()
    v = b1.vouchers.first()
    assert timezone.localtime(v.valid_until).strftime("%Y-%m-%d %H:%M") in csv_text and "+00:00" not in csv_text
    rows = owner.get(f"/api/v1/ops/print-vouchers/?batch={b1.pk}").json()["rows"]
    assert {r["batch_id"] for r in rows} == {b1.pk}
    owner.post("/api/v1/ops/print-vouchers/", {"batches": [b1.pk]}, format="json")
    b1.refresh_from_db(); b2.refresh_from_db()
    assert b1.printed_at and not b2.printed_at
