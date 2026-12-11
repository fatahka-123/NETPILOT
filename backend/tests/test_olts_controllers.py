"""OLTs over SNMP (via the BNG router), Omada / Ruijie hubs (devices, import, Wi-Fi portal setup, events), and
secrets kept out of the audit log."""
import shutil
import subprocess
import time

import pytest

from apps.core.models import AuditLog
from apps.network.models import AccessPoint, APController, Router
from apps.ops import olt as olt_svc
from apps.ops.models import OLT

from .conftest import login

pytestmark = pytest.mark.django_db
O = "/api/v1/ops/olts/"
C = "/api/v1/network/ap-controllers/"


def _router():
    return Router.objects.filter(management="direct").first() or Router.objects.first()


def test_olt_create_community_once_and_ports(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    r = _router()
    a = owner.post(O, {"name": "OLT Kahawa", "brand": "vsol", "router": r.pk, "lan_ip": "192.168.1.100"}, format="json")
    assert a.status_code == 201, a.content
    body = a.json()
    assert body["community_once"].startswith("np") and len(body["community_once"]) > 15
    assert body["external_port"] == olt_svc.PORT_START and "dst-port=16100" in body["forward_command"]
    assert "community" not in owner.get(f"{O}{body['id']}/").json()  # never shown again
    assert OLT.objects.get(pk=body["id"]).community == body["community_once"]  # stored (encrypted at rest)
    assert body["community_once"] not in OLT.objects.get(pk=body["id"])._community
    b = owner.post(O, {"name": "OLT 2", "brand": "huawei", "router": r.pk, "lan_ip": "192.168.1.101"}, format="json").json()
    assert b["external_port"] == olt_svc.PORT_START + 1
    dup = owner.post(O, {"name": "OLT 3", "router": r.pk, "lan_ip": "192.168.1.102", "external_port": olt_svc.PORT_START}, format="json")
    assert dup.status_code == 400
    # demo routers: polling simulated, ONU counts filled, shown in Devices
    ck = owner.post(f"{O}{body['id']}/check/").json()
    assert ck["onus_total"] > 0 and "ONUs online" in ck["detail"]
    dev = owner.get("/api/v1/ops/devices/?type=olt").json()["results"]
    assert any(d["name"] == "OLT Kahawa" and d["health"] in ("online", "warning") for d in dev)
    fw = owner.post(f"{O}{body['id']}/forward/").json()
    assert fw["done"] is True
    nc = owner.post(f"{O}{body['id']}/new-community/").json()
    assert nc["community_once"] != body["community_once"]
    assert not AuditLog.objects.filter(metadata__icontains=nc["community_once"]).exists()
    assert not AuditLog.objects.filter(changes__icontains=nc["community_once"]).exists()
    tech = login("tech@demo.netpilot.co.ke")
    assert tech.post(O, {"name": "x", "router": r.pk, "lan_ip": "10.0.0.1"}, format="json").status_code == 403
    assert login("customer@demo.netpilot.co.ke").get(O).status_code == 403


def test_olt_agent_router_gives_command(seeded):
    r = _router()
    Router.objects.filter(pk=r.pk).update(management="agent")
    owner = login("owner@demo.netpilot.co.ke")
    o = owner.post(O, {"name": "OLT A", "router": r.pk, "lan_ip": "192.168.5.5"}, format="json").json()
    fw = owner.post(f"{O}{o['id']}/forward/").json()
    assert fw["done"] is False and "to-addresses=192.168.5.5" in fw["command"]


@pytest.mark.skipif(not shutil.which("snmpd"), reason="snmpd not installed")
def test_olt_poll_real_snmp(seeded, tmp_path, monkeypatch):
    conf = tmp_path / "snmpd.conf"
    conf.write_text("agentAddress udp:127.0.0.1:16171\nrocommunity npRealTest123 127.0.0.1\nsysName olt-lab\n")
    proc = subprocess.Popen(["snmpd", "-f", "-Lo", "-C", "-c", str(conf)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1.5)
        monkeypatch.setattr(olt_svc, "simulated", lambda o: False)
        o = OLT.objects.create(name="Lab", router=_router(), lan_ip="127.0.0.1", target_host="127.0.0.1", external_port=16171, brand="generic")
        o.community = "npRealTest123"
        o.save()
        r = olt_svc.poll(o)
        o.refresh_from_db()
        assert r["ok"] and o.status == "online" and o.sys_name == "olt-lab" and o.uptime_seconds is not None
        o.community = "wrong"
        o.save()
        r2 = olt_svc.poll(o)
        o.refresh_from_db()
        assert not r2["ok"] and o.status == "offline" and "No answer" in o.last_error
    finally:
        proc.terminate()


@pytest.mark.parametrize("vendor", ["omada", "ruijie"])
def test_controller_hub_devices_import_portal_events(seeded, vendor):
    owner = login("owner@demo.netpilot.co.ke")
    c = owner.post(C, {"name": f"My {vendor}", "vendor": vendor, "url": "demo://x", "username": "id", "password": "s3cret-value",
                       "extra": {"omadac_id": "abc"} if vendor == "omada" else {"token_type": "app"}}, format="json")
    assert c.status_code == 201, c.content
    cid = c.json()["id"]
    assert "s3cret-value" not in str(c.json())
    assert owner.post(f"{C}{cid}/test/").status_code == 200
    devs = owner.get(f"{C}{cid}/devices/").json()["results"]
    assert len(devs) == 2 and all(d["access_point"] is None for d in devs)
    imp = owner.post(f"{C}{cid}/import/", {"macs": [devs[0]["mac"]], "purpose": "hotspot"}, format="json").json()
    assert imp["imported"] == 1
    ap = AccessPoint.objects.get(controller_id=cid)
    assert ap.vendor == vendor
    assert owner.post(f"{C}{cid}/import/", {"macs": [devs[0]["mac"]]}, format="json").json()["imported"] == 0  # no duplicates
    assert owner.get(f"{C}{cid}/devices/").json()["results"][0]["access_point"] == ap.pk or \
        any(d["access_point"] == ap.pk for d in owner.get(f"{C}{cid}/devices/").json()["results"])
    hs = owner.get(f"{C}{cid}/hotspot/").json()
    assert hs["venues"] and hs["venues"][0]["portal_url"].endswith(hs["venues"][0]["portal_url"].split("/wifi/")[1])
    noc = login("noc@demo.netpilot.co.ke").get(f"{C}{cid}/hotspot/").json()
    assert noc["radius"]["secret"] == ""  # only the owner sees the RADIUS secret
    ev = owner.get(f"{C}{cid}/events/").json()
    assert {"network.controller_tested", "network.controller_import"} <= {e["action"] for e in ev}
    # changing the secret never lands in the audit log
    owner.patch(f"{C}{cid}/", {"password": "another-secret-99"}, format="json")
    assert not AuditLog.objects.filter(changes__icontains="another-secret-99").exists()
    assert APController.objects.get(pk=cid).password == "another-secret-99"
    dev = owner.get("/api/v1/ops/devices/?type=controller").json()["results"]
    assert any(d["name"] == f"My {vendor}" and d["href"].endswith(vendor) for d in dev)
    assert login("tech@demo.netpilot.co.ke").post(f"{C}{cid}/import/", {"macs": [devs[1]["mac"]]}, format="json").status_code == 403


def test_audit_redaction():
    from apps.core.audit import redact

    assert redact({"password": "x", "name": "a", "nested": {"api_token": "t"}, "password_changed": True, "shipping": "ok"}) == \
        {"password": "***", "name": "a", "nested": {"api_token": "***"}, "password_changed": True, "shipping": "ok"}
