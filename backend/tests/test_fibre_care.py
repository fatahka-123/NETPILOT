"""Fibre & TR-069 care: box-full alerts, weakening TR-069 signal, customer self-service Wi-Fi, new-router set-up,
fibre cut finder. None of it may touch a customer's plan or price."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.customers.models import Customer
from apps.network.models import NetworkIncident, PPPoEAccount
from apps.ops import fibre_care
from apps.ops.models import (
    AcsSignalReading,
    FiberNode,
    FiberRoute,
    ManagedDevice,
    OpticalUnit,
)
from apps.subscriptions.models import Subscription

from .conftest import login

pytestmark = pytest.mark.django_db
OWNER, NOC, TECH, JANE = "owner@demo.netpilot.co.ke", "noc@demo.netpilot.co.ke", "tech@demo.netpilot.co.ke", "customer@demo.netpilot.co.ke"


@pytest.fixture
def phone(monkeypatch):
    sent = []
    monkeypatch.setattr("apps.core.alerts.notify_owner", lambda title, body, **k: sent.append((title, body)) or True)
    return sent


class FakeResp:
    def __init__(self, status=200, data=None):
        self.status_code, self._data, self.text = status, data, ""

    def json(self):
        return self._data


@pytest.fixture
def acs(monkeypatch):
    calls = []
    monkeypatch.setattr("requests.request", lambda m, u, **kw: calls.append((m, u, kw)) or FakeResp(200, []))
    login(OWNER).put("/api/v1/ops/acs-devices/connection/", {"url": "http://10.9.9.9:7557"}, format="json")
    return calls


def _plans():
    from apps.customers.models import Customer as C

    return (list(Subscription.objects.order_by("id").values_list("id", "package_id", "status", "expires_at")),
            list(C.objects.order_by("id").values_list("id", "balance") if hasattr(C, "balance") else []))


# ---------------------------------------------------------------------------------------------------- 1. boxes
def test_box_alert_once_then_full_then_rearms(seeded, phone):
    box = FiberNode.objects.create(name="Market ODB", kind="odb", latitude="0.46", longitude="34.11", ports=8, ports_used=5)
    assert fibre_care.box_alerts() == 0
    FiberNode.objects.filter(pk=box.pk).update(ports_used=6)
    assert fibre_care.box_alerts() == 1 and "nearly full" in phone[-1][0]
    assert fibre_care.box_alerts() == 0  # not again
    FiberNode.objects.filter(pk=box.pk).update(ports_used=8)
    assert fibre_care.box_alerts() == 1 and "full" in phone[-1][0].lower()
    FiberNode.objects.filter(pk=box.pk).update(ports_used=2)
    assert fibre_care.box_alerts() == 0
    FiberNode.objects.filter(pk=box.pk).update(ports_used=7)
    assert fibre_care.box_alerts() == 1  # re-armed after it had room again


def test_linked_boxes_count_as_used(seeded):
    box = FiberNode.objects.create(name="Splitter", kind="splitter", latitude="0.46", longitude="34.11", ports=2, ports_used=0)
    for i in range(2):
        OpticalUnit.objects.create(serial=f"HWTCLINK000{i}", status="online", fiber_node=box)
    row = next(r for r in login(TECH).get("/api/v1/ops/fibre-care/boxes/").json()["rows"] if r["id"] == box.id)
    assert row["used"] == 2 and row["state"] == "full"


# ---------------------------------------------------------------------------------------------------- 2. weak signal
def test_weakening_router_listed_and_monday_alert(seeded, phone):
    d = ManagedDevice.objects.create(serial="HWTCWEAK01", rx_power=-24.5, is_demo=False)
    now = timezone.now()
    for days, rx in ((10, -20.0), (9, -20.2), (3, -24.0), (1, -24.5)):
        AcsSignalReading.objects.create(device=d, rx_power=rx, at=now - timedelta(days=days))
    ManagedDevice.objects.create(serial="HWTCFINE01", rx_power=-19.0, is_demo=False)
    rows = login(TECH).get("/api/v1/ops/fibre-care/weak/").json()["rows"]
    assert [r["serial"] for r in rows] == ["HWTCWEAK01"] and rows[0]["drop"] >= 4
    local = timezone.localtime(now)
    monday = (local - timedelta(days=local.weekday())).replace(hour=9, minute=0)  # this week's Monday 9 am
    AcsSignalReading.objects.all().delete()
    for days, rx in ((10, -20.0), (9, -20.2), (3, -24.0), (1, -24.5)):
        AcsSignalReading.objects.create(device=d, rx_power=rx, at=monday - timedelta(days=days))
    assert fibre_care.weak_weekly(monday + timedelta(days=1)) is None  # only on Mondays
    assert fibre_care.weak_weekly(monday) == 1 and "weakening" in phone[-1][0]
    assert fibre_care.weak_weekly(monday + timedelta(hours=2)) is None  # once a week


def test_signal_kept_hourly_not_every_sync(seeded):
    d = ManagedDevice.objects.create(serial="HWTCREAD01")
    now = timezone.now()
    assert fibre_care.record_signal(d, -20.0, now)
    assert fibre_care.record_signal(d, -20.1, now + timedelta(minutes=5)) is None
    assert fibre_care.record_signal(d, -21.0, now + timedelta(minutes=6))  # moved 1 dB
    assert fibre_care.record_signal(d, -21.0, now + timedelta(hours=2))


def test_rx_units():
    from apps.ops.acs import rx_dbm

    assert rx_dbm("-19.5") == -19.5 and rx_dbm(-19500) == -19.5 and rx_dbm(120) == -19.21 and rx_dbm("x") is None


# ---------------------------------------------------------------------------------------------------- 3. self-service Wi-Fi
def test_customer_changes_own_wifi_only(seeded, acs):
    jane = Customer.objects.get(user__email=JANE)
    mine = ManagedDevice.objects.create(serial="HWTCJANE01", acs_id="J1", customer=jane, ssid="Old", is_demo=False)
    other = ManagedDevice.objects.create(serial="HWTCOTHR01", acs_id="O1", is_demo=False)
    before = _plans()
    c = login(JANE)
    seen = c.get("/api/v1/ops/my-wifi/").json()
    assert seen["enabled"] and [r["id"] for r in seen["routers"]] == [mine.id]
    assert c.post("/api/v1/ops/my-wifi/", {"router": other.id, "ssid": "Hack"}, format="json").status_code == 400
    assert c.post("/api/v1/ops/my-wifi/", {"router": mine.id, "wifi_password": "short"}, format="json").status_code == 400
    r = c.post("/api/v1/ops/my-wifi/", {"router": mine.id, "ssid": "Jane Home", "wifi_password": "verysecret1"}, format="json")
    assert r.status_code == 200 and r.json()["state"] == "done"
    assert acs[-1][1].endswith("/devices/J1/tasks")
    mine.refresh_from_db()
    assert mine.ssid == "Jane Home" and mine.pending[-1]["wifi_password"] == "••••" and mine.pending[-1]["who"] == "Customer (self-service)"
    for _ in range(4):
        c.post("/api/v1/ops/my-wifi/", {"router": mine.id, "ssid": "Again"}, format="json")
    assert c.post("/api/v1/ops/my-wifi/", {"router": mine.id, "ssid": "Too many"}, format="json").status_code == 400  # 5 a day
    assert _plans() == before
    assert login(NOC).get("/api/v1/ops/my-wifi/").status_code == 403  # staff aren't customers


def test_self_wifi_switch(seeded):
    jane = Customer.objects.get(user__email=JANE)
    d = ManagedDevice.objects.create(serial="HWTCJANE02", customer=jane, is_demo=True)
    login(NOC).post("/api/v1/ops/fibre-care/settings/", {"self_wifi": False}, format="json")
    c = login(JANE)
    assert c.get("/api/v1/ops/my-wifi/").json()["enabled"] is False
    assert c.post("/api/v1/ops/my-wifi/", {"router": d.id, "ssid": "X"}, format="json").status_code == 400


# ---------------------------------------------------------------------------------------------------- 5. new router
def test_new_router_linked_by_hex_serial_and_pppoe_only_when_switched_on(seeded, acs):
    jane = Customer.objects.get(user__email=JANE)
    OpticalUnit.objects.create(serial="HWTCA1B2C3D4", customer=jane, status="online")
    acc = PPPoEAccount.objects.filter(subscription__customer=jane).first()
    before = _plans()
    d = ManagedDevice.objects.create(serial="48575443A1B2C3D4", acs_id="NEW1", is_demo=False)
    res = fibre_care.welcome(d)
    d.refresh_from_db()
    assert d.customer == jane and res["result"] == "checked" and not acs[1:]  # linked, nothing sent (set-up is off)
    assert login(NOC).post("/api/v1/ops/fibre-care/settings/", {"welcome_setup": True}, format="json").status_code == 403
    assert login(OWNER).post("/api/v1/ops/fibre-care/settings/", {"welcome_setup": True}, format="json").status_code == 200
    d2 = ManagedDevice.objects.create(serial="HWTCA1B2C3D4", acs_id="NEW2", is_demo=False)
    fibre_care.welcome(d2)
    d2.refresh_from_db()
    m, url, kw = acs[-1]
    assert url.endswith("/devices/NEW2/tasks") and [p[1] for p in kw["json"]["parameterValues"]] == [acc.username, acc.password]
    assert d2.pppoe_username == acc.username and d2.welcomed_at
    assert _plans() == before


def test_set_up_from_account_button(seeded, acs):
    jane = Customer.objects.get(user__email=JANE)
    d = ManagedDevice.objects.create(serial="HWTCBTN001", acs_id="B1", is_demo=False)
    assert login(TECH).post(f"/api/v1/ops/acs-devices/{d.id}/welcome/").status_code == 403
    assert login(NOC).post(f"/api/v1/ops/acs-devices/{d.id}/welcome/").status_code == 400  # no customer yet
    r = login(NOC).post(f"/api/v1/ops/acs-devices/{d.id}/welcome/", {"customer": jane.id}, format="json")
    assert r.status_code == 200 and r.json()["result"] == "done" and acs[-1][1].endswith("/devices/B1/tasks")


# ---------------------------------------------------------------------------------------------------- 6. cut finder
def _tree():
    pop = FiberNode.objects.create(name="POP", kind="pop", latitude="0.4600", longitude="34.1100")
    cl = FiberNode.objects.create(name="Closure", kind="closure", latitude="0.4650", longitude="34.1100")
    a = FiberNode.objects.create(name="Box A", kind="odb", latitude="0.4700", longitude="34.1100")
    b = FiberNode.objects.create(name="Box B", kind="odb", latitude="0.4700", longitude="34.1200")
    trunk = FiberRoute.objects.create(name="Trunk", from_node=pop, to_node=cl, coordinates=[[0.46, 34.11], [0.465, 34.11]])
    ra = FiberRoute.objects.create(name="To A", from_node=cl, to_node=a, coordinates=[[0.465, 34.11], [0.47, 34.11]])
    rb = FiberRoute.objects.create(name="To B", from_node=cl, to_node=b, coordinates=[[0.465, 34.11], [0.47, 34.12]])
    boxes = {n: [OpticalUnit.objects.create(serial=f"HWTC{n.name[-1]}{i:07d}", status="online", fiber_node=n) for i in range(2)] for n in (a, b)}
    return trunk, ra, rb, a, b, boxes


def test_cut_on_shared_trunk_then_back(seeded, phone):
    trunk, ra, rb, a, b, boxes = _tree()
    before = _plans()
    assert fibre_care.cut_round()["open"] == 0
    OpticalUnit.objects.filter(fiber_node__in=[a, b]).update(status="los")
    res = fibre_care.cut_round()
    trunk.refresh_from_db()
    assert res["open"] == 1 and trunk.cut_suspected_at and trunk.cut_incident.title == "Likely fibre cut: Trunk"
    assert trunk.cut_incident.is_public is False and not trunk.cut_incident.customers_notified_at
    assert "Likely fibre cut" in phone[-1][0]
    assert fibre_care.cut_round()["open"] == 0  # not again
    geo = login(TECH).get("/api/v1/ops/fiber-routes/geojson/").json()["features"]
    assert any(f["properties"].get("cut") for f in geo if f["properties"]["name"] == "Trunk")
    OpticalUnit.objects.filter(fiber_node__in=[a, b]).update(status="online")
    assert fibre_care.cut_round()["cleared"] == 1
    inc = NetworkIncident.objects.get(title="Likely fibre cut: Trunk")
    assert inc.status == "resolved" and "Fibre back" in phone[-1][0]
    assert _plans() == before


def test_cut_only_one_branch_and_not_when_box_partly_lit(seeded, phone):
    trunk, ra, rb, a, b, boxes = _tree()
    OpticalUnit.objects.filter(pk=boxes[a][0].pk).update(status="los")
    assert fibre_care.cut_round()["now"] == 0  # one box only: a drop cable, not a cut
    OpticalUnit.objects.filter(fiber_node=a).update(status="los")
    fibre_care.cut_round()
    ra.refresh_from_db()
    trunk.refresh_from_db()
    assert ra.cut_suspected_at and not trunk.cut_suspected_at
    assert login(TECH).get("/api/v1/ops/fibre-care/cuts/").json()["rows"][0]["name"] == "To A"


def test_sample_boxes_never_raise_a_cut(seeded, phone):
    trunk, ra, rb, a, b, boxes = _tree()
    OpticalUnit.objects.filter(fiber_node__in=[a, b]).update(status="los", is_demo=True)
    assert fibre_care.cut_round()["now"] == 0


def test_care_settings_roles(seeded):
    assert login(TECH).get("/api/v1/ops/fibre-care/settings/").status_code == 200
    assert login(TECH).post("/api/v1/ops/fibre-care/settings/", {"box_alert": False}, format="json").status_code == 403
    assert login(TECH).post("/api/v1/ops/fibre-care/check/").status_code == 403
    assert login(NOC).post("/api/v1/ops/fibre-care/check/").status_code == 200
    assert login("finance@demo.netpilot.co.ke").get("/api/v1/ops/fibre-care/settings/").status_code == 403
