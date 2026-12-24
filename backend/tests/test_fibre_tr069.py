"""Fibre map points/cables checks, and the real GenieACS (TR-069) connection: settings, sync, sending changes."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.ops.models import FiberNode, ManagedDevice

from .conftest import login

pytestmark = pytest.mark.django_db
OWNER, NOC, TECH = "owner@demo.netpilot.co.ke", "noc@demo.netpilot.co.ke", "tech@demo.netpilot.co.ke"


class FakeResp:
    def __init__(self, status=200, data=None, text=""):
        self.status_code, self._data, self.text = status, data, text

    def json(self):
        if self._data is None:
            raise ValueError("not json")
        return self._data


@pytest.fixture
def acs(monkeypatch):
    calls, answers = [], {"GET": FakeResp(200, []), "POST": FakeResp(200, {})}

    def fake(method, url, **kw):
        calls.append((method, url, kw))
        return answers[method]

    monkeypatch.setattr("requests.request", fake)
    return calls, answers


def _connect():
    r = login(OWNER).put("/api/v1/ops/acs-devices/connection/", {"url": "http://10.9.9.9:7557/", "username": "nbi", "password": "s3cret"}, format="json")
    assert r.status_code == 200, r.content
    return r.json()


# ---------------------------------------------------------------------------------------------------- fibre map
def test_fibre_point_checks(seeded):
    c = login(NOC)
    bad = c.post("/api/v1/ops/fiber-nodes/", {"name": "X", "kind": "odb", "latitude": "95", "longitude": "34.1"}, format="json")
    assert bad.status_code == 400 and "latitude" in bad.json()
    full = c.post("/api/v1/ops/fiber-nodes/", {"name": "X", "kind": "odb", "latitude": "0.46", "longitude": "34.1", "ports": 8, "ports_used": 9}, format="json")
    assert full.status_code == 400 and "ports_used" in full.json()
    assert c.post("/api/v1/ops/fiber-nodes/", {"name": "Box 1", "kind": "odb", "latitude": "0.46", "longitude": "34.11", "ports": 8}, format="json").status_code == 201
    assert login(TECH).post("/api/v1/ops/fiber-nodes/", {"name": "Y", "kind": "pole", "latitude": "0.46", "longitude": "34.1"}, format="json").status_code == 403


def test_cable_from_two_points_draws_and_measures_itself(seeded):
    a = FiberNode.objects.create(name="POP", kind="pop", latitude="0.460000", longitude="34.110000")
    b = FiberNode.objects.create(name="Box", kind="odb", latitude="0.469000", longitude="34.110000")
    c = login(NOC)
    r = c.post("/api/v1/ops/fiber-routes/", {"name": "Trunk A", "kind": "trunk", "from_node": a.id, "to_node": b.id}, format="json")
    assert r.status_code == 201, r.content
    body = r.json()
    assert body["coordinates"] == [[0.46, 34.11], [0.469, 34.11]]
    assert 950 < body["length_m"] < 1050  # 0.009° of latitude ≈ 1 km
    assert c.post("/api/v1/ops/fiber-routes/", {"name": "Loop", "from_node": a.id, "to_node": a.id}, format="json").status_code == 400
    assert c.post("/api/v1/ops/fiber-routes/", {"name": "Junk", "coordinates": [["x"]]}, format="json").status_code == 400
    geo = c.get("/api/v1/ops/fiber-routes/geojson/").json()["features"]
    line = [f for f in geo if f["geometry"]["type"] == "LineString"][0]
    assert line["geometry"]["coordinates"][0] == [34.11, 0.46] and line["properties"]["length_m"] == body["length_m"]


def test_bad_old_cable_doesnt_break_the_map(seeded):
    from apps.ops.models import FiberRoute

    FiberRoute.objects.create(name="Old", coordinates=[[1]])
    assert login(TECH).get("/api/v1/ops/fiber-routes/geojson/").status_code == 200


# ---------------------------------------------------------------------------------------------------- TR-069
def test_connection_owner_only_and_password_never_returned(seeded):
    assert login(NOC).put("/api/v1/ops/acs-devices/connection/", {"url": "http://x:7557"}, format="json").status_code == 403
    assert login(OWNER).put("/api/v1/ops/acs-devices/connection/", {"url": "ftp://x"}, format="json").status_code == 400
    data = _connect()
    assert data["url"] == "http://10.9.9.9:7557" and data["has_password"] and "password" not in data
    seen = login(TECH).get("/api/v1/ops/acs-devices/connection/").json()
    assert "password" not in seen and "password_enc" not in str(seen) and seen["url"] == "http://10.9.9.9:7557"
    assert login(TECH).put("/api/v1/ops/acs-devices/connection/", {"url": "http://evil:7557"}, format="json").status_code == 403
    assert login(TECH).post("/api/v1/ops/acs-devices/connection/test/").status_code == 403


def test_sync_reads_routers_and_hides_samples(seeded, acs):
    calls, answers = acs
    login(NOC).post("/api/v1/ops/acs-devices/sync/")  # not connected: sample routers
    assert ManagedDevice.objects.filter(is_demo=True).count() == 4
    _connect()
    now = timezone.now().isoformat().replace("+00:00", "Z")
    answers["GET"] = FakeResp(200, [{"_id": "00259E-HG8245-ABC123", "_lastInform": now,
                                     "_deviceId": {"_SerialNumber": "HWTC0001", "_ProductClass": "HG8245H", "_Manufacturer": "Huawei"},
                                     "InternetGatewayDevice": {"LANDevice": {"1": {"WLANConfiguration": {"1": {"SSID": {"_value": "Mama Wanjiku"}}}}},
                                                               "DeviceInfo": {"SoftwareVersion": {"_value": "V3R017"}}}}])
    r = login(NOC).post("/api/v1/ops/acs-devices/sync/")
    assert r.json() == {"mode": "live", "count": 1}
    assert calls[-1][2]["auth"] == ("nbi", "s3cret")
    d = ManagedDevice.objects.get(serial="HWTC0001")
    assert d.acs_id == "00259E-HG8245-ABC123" and d.ssid == "Mama Wanjiku" and d.firmware == "V3R017" and not d.is_demo
    rows = login(TECH).get("/api/v1/ops/acs-devices/").json()["results"]
    assert [x["serial"] for x in rows] == ["HWTC0001"]
    assert login(TECH).get("/api/v1/ops/acs-devices/?online=true").json()["count"] == 1


def test_online_filter_matches_badge(seeded):
    ManagedDevice.objects.create(serial="OLD1", online=True, last_inform_at=timezone.now() - timedelta(days=2), is_demo=True)
    c = login(TECH)
    assert c.get("/api/v1/ops/acs-devices/?online=true").json()["count"] == 0
    assert c.get("/api/v1/ops/acs-devices/?online=false").json()["count"] == 1


def test_change_is_really_sent_to_genieacs(seeded, acs):
    calls, answers = acs
    _connect()
    d = ManagedDevice.objects.create(serial="HWTC0002", acs_id="ABC/1", acs_root="InternetGatewayDevice", is_demo=False)
    c = login(NOC)
    assert c.post(f"/api/v1/ops/acs-devices/{d.id}/command/", {"kind": "wifi", "wifi_password": "short"}, format="json").status_code == 400
    r = c.post(f"/api/v1/ops/acs-devices/{d.id}/command/", {"kind": "wifi", "ssid": "Home", "wifi_password": "longenough1"}, format="json")
    assert r.status_code == 200 and r.json()["state"] == "done"
    method, url, kw = calls[-1]
    assert method == "POST" and url == "http://10.9.9.9:7557/devices/ABC%2F1/tasks" and "connection_request" in kw["params"]
    assert kw["json"]["name"] == "setParameterValues"
    assert ["InternetGatewayDevice.LANDevice.1.WLANConfiguration.1.SSID", "Home", "xsd:string"] in kw["json"]["parameterValues"]
    d.refresh_from_db()
    assert d.ssid == "Home" and d.pending[-1]["wifi_password"] == "••••" and d.pending[-1]["state"] == "done"
    answers["POST"] = FakeResp(202, {})
    assert c.post(f"/api/v1/ops/acs-devices/{d.id}/command/", {"kind": "reboot"}, format="json").json()["state"] == "queued"
    assert calls[-1][2]["json"] == {"name": "reboot"}


def test_failed_send_is_reported_not_hidden(seeded, acs):
    calls, answers = acs
    _connect()
    d = ManagedDevice.objects.create(serial="HWTC0003", acs_id="X", is_demo=False)
    answers["POST"] = FakeResp(500, None, "boom")
    r = login(NOC).post(f"/api/v1/ops/acs-devices/{d.id}/command/", {"kind": "reboot"}, format="json")
    assert r.status_code == 400 and "500" in r.json()["detail"]
    d.refresh_from_db()
    assert d.pending[-1]["state"] == "failed"


def test_sample_router_sends_nothing_and_roles(seeded, acs):
    calls, _ = acs
    d = ManagedDevice.objects.create(serial="DEMO9", is_demo=True)
    assert login(TECH).post(f"/api/v1/ops/acs-devices/{d.id}/command/", {"kind": "reboot"}, format="json").status_code == 403
    assert login(NOC).post(f"/api/v1/ops/acs-devices/{d.id}/command/", {"kind": "factory_reset"}, format="json").status_code == 403
    r = login(OWNER).post(f"/api/v1/ops/acs-devices/{d.id}/command/", {"kind": "factory_reset"}, format="json")
    assert r.status_code == 200 and r.json()["state"] == "sample" and not calls
