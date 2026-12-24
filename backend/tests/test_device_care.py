"""Device care: site agent stopped/back alerts, weekly fibre signal check, uptime report, spare parts."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.network.models import AgentToken, DeviceStatusChange, Router
from apps.ops import device_care as dc
from apps.ops.models import OnuSignalReading, OpticalUnit, SparePlan

from .conftest import login

pytestmark = pytest.mark.django_db


@pytest.fixture
def phone(monkeypatch):
    sent = []
    monkeypatch.setattr("apps.core.alerts.notify_owner", lambda title, body, **k: sent.append((title, body)) or True)
    return sent


def test_agent_down_alert_once_and_back(seeded, phone):
    now = timezone.now()
    tok = AgentToken.objects.create(name="Busia market agent", token_hash="x1", last_used_at=now - timedelta(minutes=12))
    never = AgentToken.objects.create(name="Never used", token_hash="x2", last_used_at=None)
    assert dc.agent_watch(now)["down"] == 1
    assert "Site agent stopped: Busia market agent" in phone[0][0] and "12 min" in phone[0][1]
    assert dc.agent_watch(now + timedelta(minutes=5))["down"] == 0  # one alert per outage, not every 5 minutes
    assert not any("Never used" in t for t, _ in phone)
    AgentToken.objects.filter(pk=tok.pk).update(last_used_at=now + timedelta(minutes=30))
    assert dc.agent_watch(now + timedelta(minutes=31))["back"] == 1
    assert phone[-1][0].startswith("Site agent back") and "42 min" in phone[-1][1]
    # it can alert again for a new outage
    assert dc.agent_watch(now + timedelta(minutes=50))["down"] == 1
    assert never.pk  # untouched


def test_agent_alert_can_be_switched_off(seeded, phone):
    owner = login("owner@demo.netpilot.co.ke")
    assert owner.post("/api/v1/ops/device-care/settings/", {"agent_alert": False, "agent_minutes": 2}, format="json").json()["agent_minutes"] == 5
    AgentToken.objects.create(name="Quiet", token_hash="x3", last_used_at=timezone.now() - timedelta(hours=1))
    assert dc.agent_watch()["down"] == 0 and not [t for t, _ in phone if "Site agent" in t]
    assert login("tech@demo.netpilot.co.ke").post("/api/v1/ops/device-care/settings/", {"agent_alert": True}, format="json").status_code == 403


def _onu(serial, rx, **kw):
    return OpticalUnit.objects.create(serial=serial, status=kw.pop("status", "online"), rx_power=rx, is_demo=False, **kw)


def test_signal_history_and_weak_or_weakening_lines(seeded, phone):
    good = _onu("HWTCGOOD0001", -19.0)
    weak = _onu("HWTCWEAK0001", -28.2)
    fading = _onu("HWTCFADE0001", -20.0)
    OnuSignalReading.objects.filter(onu=fading).update(at=timezone.now() - timedelta(days=21))
    fading.rx_power = -24.1  # 4 dB worse than three weeks ago
    fading.save()
    st = dc.fibre_status()
    rows = {r["serial"]: r for r in st["rows"]}
    assert rows[good.serial]["state"] == "good" and rows[weak.serial]["state"] == "weak"
    assert rows[fading.serial]["state"] == "weakening" and rows[fading.serial]["drop"] == 4.1
    assert st["weak"] == 1 and st["weakening"] == 1
    monday = timezone.make_aware(timezone.datetime(2026, 12, 28, 9, 0))
    assert dc.fibre_report(monday) is not None
    assert "1 weak, 1 getting weaker" in phone[-1][0] and weak.serial in phone[-1][1]
    n = len(phone)
    dc.fibre_report(monday + timedelta(hours=2))
    assert len(phone) == n  # once a week
    assert dc.fibre_report(monday + timedelta(days=1)) is None  # only on Mondays


def test_weekly_round_reads_boxes_not_read_this_week(seeded, monkeypatch):
    asked = []
    monkeypatch.setattr("apps.ops.onu_jobs.start", lambda onu, job, **k: asked.append(onu.serial))
    from apps.ops.models import OLT

    OpticalUnit.objects.all().delete()
    olt = OLT.objects.create(name="Test OLT", router=Router.objects.first(), lan_ip="192.168.100.2")
    fresh = _onu("HWTCFRESH001", -20.0, olt=olt)  # read just now (creating it recorded a reading)
    old = _onu("HWTCOLD00001", -21.0, olt=olt)
    _onu("HWTCNOOLT001", None)  # no OLT: can't be read, so it's skipped
    OnuSignalReading.objects.filter(onu=old).update(at=timezone.now() - timedelta(days=8))
    _onu("HWTCOFF00001", None, status="offline", olt=olt)
    now = timezone.now()
    assert dc.fibre_round(now) == 1 and asked == [old.serial]
    assert dc.fibre_round(now) == 0  # one round an hour
    assert fresh.pk


def test_same_level_read_still_counts_as_checked(seeded):
    from apps.ops import onu_jobs

    o = _onu("HWTCSAME0001", -21.35)
    before = OnuSignalReading.objects.filter(onu=o).count()
    onu_jobs.finish(None, o, "signal", True, "Rx optical power(dBm) : -21.35\nTx optical power(dBm) : 2.11")
    assert OnuSignalReading.objects.filter(onu=o).count() == before + 1


def test_uptime_from_status_changes(seeded):
    now = timezone.now()
    r = Router.objects.create(name="Uptime router", host="10.7.7.7", status="online", is_managed=True)
    DeviceStatusChange.objects.filter(kind="router", object_id=r.pk).update(at=now - timedelta(days=10))
    for hours_ago, st in ((48, "offline"), (46, "online"), (5, "offline"), (4, "online")):
        DeviceStatusChange.objects.create(kind="router", object_id=r.pk, name=r.name, status=st, at=now - timedelta(hours=hours_ago))
    d = dc.uptime(7, now)
    row = next(x for x in d["rows"] if x["kind"] == "router" and x["id"] == r.pk)
    assert row["outages"] == 2 and row["down_seconds"] == 3 * 3600 and row["longest_seconds"] == 2 * 3600
    assert row["uptime"] == round((7 * 24 - 3) / (7 * 24) * 100, 2) and row["full_period"]
    api = login("tech@demo.netpilot.co.ke").get("/api/v1/ops/device-care/uptime/?days=7").json()
    assert any(x["id"] == r.pk for x in api["rows"])


def test_status_change_is_recorded_on_save(seeded):
    r = Router.objects.create(name="Flappy", host="10.7.7.8", status="online", is_managed=True)
    r.status = "offline"
    r.save(update_fields=["status"])
    r.save()  # no change: nothing new
    assert list(DeviceStatusChange.objects.filter(kind="router", object_id=r.pk).values_list("status", flat=True)) == ["online", "offline"]


def test_new_device_starts_tracking_now(seeded):
    r = Router.objects.create(name="Brand new", host="10.7.7.9", status="online", is_managed=True)
    DeviceStatusChange.objects.filter(kind="router", object_id=r.pk).delete()  # as if it existed before tracking began
    row = next(x for x in dc.uptime(7)["rows"] if x["kind"] == "router" and x["id"] == r.pk)
    assert not row["full_period"] and row["outages"] == 0


def test_spares_and_serials(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    for i in range(6):
        Router.objects.create(name=f"Field {i}", host=f"10.8.0.{i}", model="hAP ax2", is_demo=False)
    sp = owner.get("/api/v1/ops/device-care/spares/").json()
    row = next(r for r in sp["rows"] if r["model"] == "hAP ax2")
    assert row["in_use"] == 6 and row["suggested"] == 2 and row["keep"] == 2 and row["short"] == 2 and not row["planned"]
    p = owner.post("/api/v1/ops/spare-plans/", {"kind": "router", "model": "hAP ax2", "keep": 3, "in_stock": 1}, format="json")
    assert p.status_code == 201, p.content
    row = next(r for r in owner.get("/api/v1/ops/device-care/spares/").json()["rows"] if r["model"] == "hAP ax2")
    assert row["keep"] == 3 and row["in_stock"] == 1 and row["short"] == 2 and row["planned"]
    from apps.coverage.models import InventoryItem

    item = InventoryItem.objects.create(sku="HAPAX2", name="hAP ax2", category="router", quantity=4, status="in_stock")
    SparePlan.objects.filter(pk=p.json()["id"]).update(stock_item=item)
    row = next(r for r in owner.get("/api/v1/ops/device-care/spares/").json()["rows"] if r["model"] == "hAP ax2")
    assert row["in_stock"] == 4 and row["short"] == 0 and row["stock_item_name"] == "hAP ax2"
    r0 = Router.objects.get(name="Field 0")
    assert owner.post("/api/v1/ops/device-care/serial/", {"kind": "router", "id": r0.pk, "serial": " HFX0123 "}, format="json").json()["serial"] == "HFX0123"
    eq = {(e["kind"], e["id"]): e for e in owner.get("/api/v1/ops/device-care/equipment/").json()}
    assert eq[("router", r0.pk)]["serial"] == "HFX0123"
    assert owner.post("/api/v1/ops/device-care/serial/", {"kind": "onu", "id": 1, "serial": "x"}, format="json").status_code == 400
    Router.objects.create(name="No model", host="10.8.1.1", model="", is_demo=False)
    sp = owner.get("/api/v1/ops/device-care/spares/").json()
    assert not any(r["model"] == "Unknown model" for r in sp["rows"]) and sp["missing_models"] >= 1
    tech = login("tech@demo.netpilot.co.ke")
    assert tech.get("/api/v1/ops/device-care/spares/").status_code == 200
    assert tech.post("/api/v1/ops/device-care/serial/", {"kind": "router", "id": r0.pk, "serial": "Z"}, format="json").status_code == 403
    assert tech.post("/api/v1/ops/spare-plans/", {"kind": "router", "model": "x", "keep": 1}, format="json").status_code == 403


def test_scheduler_entry_never_raises(seeded, phone, monkeypatch):
    monkeypatch.setattr(dc, "fibre_round", lambda *a, **k: 1 / 0)
    out = dc.run()
    assert str(out["fibre_round"]).startswith("error") and "agents" in out
