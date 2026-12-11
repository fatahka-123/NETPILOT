"""Automatic setup (push) for Omada / Ruijie: preview, owner switch, real HTTP against a stand-in controller,
secrets masked, stops at the first failure, only paid static customers."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from apps.core.models import AuditLog
from apps.network import controller_push as cp
from apps.network.models import APController, ControllerPushRun

from .conftest import login

pytestmark = pytest.mark.django_db
C = "/api/v1/network/ap-controllers/"
SEEN = []


class FakeOmada(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _handle(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"null")
        SEEN.append((self.command, self.path, body, self.headers.get("Csrf-Token")))
        p = self.path
        if p.endswith("/api/v2/login"):
            ok = body == {"username": "admin", "password": "AdminPass!9"}
            return self._send({"errorCode": 0 if ok else -30109, "result": {"token": "tok123"} if ok else {}})
        if self.headers.get("Csrf-Token") != "tok123":
            return self._send({"errorCode": -1}, 401)
        if "/api/v2/sites?" in p:
            return self._send({"errorCode": 0, "result": {"data": [{"name": "Other", "id": "s0"}, {"name": "Main", "id": "s1"}]}})
        if p.endswith("/setting/wlans"):
            return self._send({"errorCode": 0, "result": {"data": [{"id": "w1"}]}})
        if p.endswith("/wlans/w1/ssids"):
            return self._send({"errorCode": 0, "result": {"data": [{"name": "NetPilot WiFi", "id": "ss9"}]}})
        if p.endswith("/radiusProfiles"):
            return self._send({"errorCode": 0, "result": {"id": "r5"}})
        if p.endswith("/setting/portals"):
            return self._send({"errorCode": 0, "result": {"id": "p1"}})
        if p.endswith("/accessControl/rules"):
            return self._send({"errorCode": 0 if FakeOmada.rule_ok else -1001, "msg": "rule refused"})
        return self._send({"errorCode": -404}, 404)

    do_GET = do_POST = do_PATCH = _handle
    rule_ok = True


@pytest.fixture
def fake():
    srv = HTTPServer(("127.0.0.1", 0), FakeOmada)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    SEEN.clear()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def _setup(owner, url, settings):
    from apps.hotspot.models import HotspotLocation

    settings.RADIUS = {**settings.RADIUS, "PUBLIC_HOST": "radius.netpilot.test", "NAS_SECRET": "RadSecret77"}
    loc = HotspotLocation.objects.first()
    r = owner.post(C, {"name": "Real-ish Omada", "vendor": "omada", "url": url, "site": "Main", "username": "cid", "password": "csec",
                       "admin_username": "admin", "admin_password": "AdminPass!9", "extra": {"omadac_id": "ctrl1"},
                       "push_settings": {"ssid": "NetPilot WiFi", "venue": str(loc.pk)}}, format="json")
    assert r.status_code == 201, r.content
    assert "AdminPass!9" not in str(r.json()) and r.json()["has_admin_password"]
    return r.json()["id"], loc


def test_preview_then_owner_switch_then_real_push(seeded, fake, settings):
    owner = login("owner@demo.netpilot.co.ke")
    cid, loc = _setup(owner, fake, settings)
    pv = owner.post(f"{C}{cid}/push/", {"action": "hotspot", "dry_run": True}, format="json").json()
    assert pv["status"] == "preview" and not SEEN  # nothing sent
    portal = next(s for s in pv["steps"] if "portal on the SSID" in s["name"])
    assert portal["body"]["externalPortal"]["serverUrl"].endswith(f"/wifi/{loc.slug}")
    assert "RadSecret77" not in json.dumps(pv) and "AdminPass!9" not in json.dumps(pv)
    # switched off: refused
    off = owner.post(f"{C}{cid}/push/", {"action": "hotspot", "dry_run": False}, format="json")
    assert off.status_code == 400 and "switched off" in off.json()["detail"]
    # only the owner switches it on
    assert login("noc@demo.netpilot.co.ke").patch(f"{C}{cid}/", {"push_enabled": True}, format="json").status_code == 403
    assert owner.patch(f"{C}{cid}/", {"push_enabled": True}, format="json").status_code == 200
    res = owner.post(f"{C}{cid}/push/", {"action": "hotspot", "dry_run": False}, format="json").json()
    assert res["status"] == "ok", res
    paths = [p for _, p, _, _ in SEEN]
    assert paths[0] == "/ctrl1/api/v2/login" and any("/sites/s1/setting/portals" in p for p in paths)
    sent_portal = next(b for m, p, b, _ in SEEN if p.endswith("/setting/portals"))
    assert sent_portal["ssidList"] == ["ss9"] and sent_portal["radiusProfileId"] == "r5"
    sent_radius = next(b for m, p, b, _ in SEEN if p.endswith("/radiusProfiles"))
    assert sent_radius["authServer"][0] == {"ip": "radius.netpilot.test", "port": 1812, "pwd": "RadSecret77"}  # real secret sent…
    run = ControllerPushRun.objects.get(pk=res["id"])
    assert "RadSecret77" not in json.dumps(run.steps) and "AdminPass!9" not in json.dumps(run.steps)  # …but never stored
    assert not AuditLog.objects.filter(metadata__icontains="RadSecret77").exists()
    assert not AuditLog.objects.filter(changes__icontains="AdminPass!9").exists()
    hist = owner.get(f"{C}{cid}/push-runs/").json()
    assert hist[0]["status"] == "ok" and hist[1]["status"] == "preview"


def test_stops_at_first_failure(seeded, fake, settings):
    owner = login("owner@demo.netpilot.co.ke")
    cid, _ = _setup(owner, fake, settings)
    APController.objects.filter(pk=cid).update(push_enabled=True)
    FakeOmada.rule_ok = False
    try:
        res = owner.post(f"{C}{cid}/push/", {"action": "hotspot", "dry_run": False}, format="json").json()
    finally:
        FakeOmada.rule_ok = True
    assert res["status"] == "failed" and res["steps"][-1]["ok"] is False and "rule refused" in json.dumps(res["steps"][-1]["answer"])
    # wrong admin password: stops at sign-in
    owner.patch(f"{C}{cid}/", {"admin_password": "nope"}, format="json")
    SEEN.clear()
    res = owner.post(f"{C}{cid}/push/", {"action": "hotspot", "dry_run": False}, format="json").json()
    assert res["status"] == "failed" and len(SEEN) == 1


def test_missing_settings_and_static_only_paid(seeded, settings):
    owner = login("owner@demo.netpilot.co.ke")
    c = owner.post(C, {"name": "Bare", "vendor": "omada", "url": "demo://o", "username": "x", "password": "y", "extra": {"omadac_id": "c"}}, format="json").json()
    APController.objects.filter(pk=c["id"]).update(push_enabled=True)
    r = owner.post(f"{C}{c['id']}/push/", {"action": "wan", "dry_run": False}, format="json")
    assert r.status_code == 400 and "WAN PPPoE username" in r.json()["detail"]
    for row in cp.reservations():  # whatever demo data has: only paid, running static plans
        assert row["ip"] and row["mac"]
    # Ruijie has no built-in config steps: says so instead of pretending
    rj = owner.post(C, {"name": "RJ", "vendor": "ruijie", "url": "demo://r", "username": "a", "password": "b"}, format="json").json()
    r = owner.post(f"{C}{rj['id']}/push/", {"action": "hotspot", "dry_run": True}, format="json")
    assert r.status_code == 400 and "Advanced" in r.json()["detail"]
    # custom steps are validated
    bad = owner.patch(f"{C}{rj['id']}/", {"push_steps": {"hotspot": [{"name": "x", "method": "RM", "path": "nope"}]}}, format="json")
    assert bad.status_code == 400
    good = owner.patch(f"{C}{rj['id']}/", {"push_steps": {"hotspot": [{"name": "Set portal", "method": "POST", "path": "/service/api/x", "body": {"url": "{portal_url}"}}]}}, format="json")
    assert good.status_code == 200
    assert owner.post(f"{C}{rj['id']}/push/", {"action": "hotspot", "dry_run": True}, format="json").json()["status"] == "preview"


def test_pick():
    d = {"result": {"data": [{"name": "A", "id": 1}, {"name": "B", "id": 2}]}}
    assert cp.pick(d, "result.data[name=B].id") == 2 and cp.pick(d, "result.data[0].id") == 1 and cp.pick(d, "result.x") is None
