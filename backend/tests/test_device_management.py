"""Device management beyond watching: fibre boxes authorised ON the OLT (command line through the site agent, or
directly), Starlink restart/stow, wireless links / switches / UPS over SNMP, RouterOS updates, settings templates,
restoring a backup, and the install guides."""
import hashlib
import importlib.util
import json
import socket
import sys
import threading
from datetime import timedelta
from pathlib import Path

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import AuditLog, SecurityAlert
from apps.network import snmp_devices
from apps.network.models import AgentToken, ConfigTemplate, DistributionNode, Router, RouterCommand, SiteCommand, SnmpDevice, StarlinkTerminal
from apps.ops import onu_jobs
from apps.ops.cli_runner import run as cli_run
from apps.ops.models import OLT, OpticalUnit, RouterConfigBackup

from .conftest import login

pytestmark = pytest.mark.django_db
ROOT = Path(__file__).resolve().parents[2]
INGEST = "/api/v1/network/ingest/"


def _site(code="BSA", version="2.6"):
    node = DistributionNode.objects.create(name=f"Site {code}", code=code)
    router = Router.objects.create(name=f"{code}-core", host="192.168.88.1", node=node, management="agent", provisioning_method="radius", role="core")
    secret = f"agent-{code}"
    tok = AgentToken.objects.create(name=f"{code} agent", node=node, token_hash=hashlib.sha256(secret.encode()).hexdigest(),
                                    last_heartbeat={"version": version}, last_used_at=timezone.now())
    return node, router, secret, tok


def _ingest(secret, **body):
    body.setdefault("heartbeat", {"version": "2.6", "host": "pi"})
    return APIClient().post(INGEST, body, format="json", HTTP_AUTHORIZATION=f"Agent {secret}").json()


def _olt(router, brand="huawei", **kw):
    base = {"line_profile": "10", "service_profile": "10", "default_vlan": 100, "cli_username": "netpilot", "lan_ip": "192.168.50.10"}
    o = OLT.objects.create(name=kw.pop("name", "OLT Busia"), brand=brand, router=router, **{**base, **kw})
    o.cli_password = "olt-secret-pw"
    o.save()
    return o


# ------------------------------------------------------------------------------------------------ command lines
def test_huawei_and_zte_lines_are_filled_in_correctly(db):
    _, r, _, _ = _site()
    hw = _olt(r)
    onu = OpticalUnit.objects.create(serial="HWTC1A2B3C4D", olt=hw, port="0/1/3", onu_id=7, status="waiting")
    lines = onu_jobs.preview(onu, "authorize")
    assert "interface gpon 0/1" in lines
    assert any("ont add 3 7 sn-auth HWTC1A2B3C4D omci ont-lineprofile-id 10 ont-srvprofile-id 10" in x for x in lines)
    assert "service-port vlan 100 gpon 0/1/3 ont 7 gemport 1 multi-service user-vlan 100 tag-transform translate" in lines
    assert any("native-vlan 3 7 eth 1 vlan 100" in x for x in lines)  # bridge mode
    assert not any("native-vlan" in x for x in onu_jobs.preview(onu, "authorize", {"mode": "router"}))
    assert "ont reset 3 7" in onu_jobs.preview(onu, "reboot")
    assert "display ont optical-info 3 7" in onu_jobs.preview(onu, "signal")
    zte = _olt(r, brand="zte", name="OLT ZTE", gpon_frame=1, line_profile="SMARTOLT-1G")
    z = OpticalUnit.objects.create(serial="ZTEGC0FFEE12", olt=zte, port="2/4", onu_id=3, onu_type="F660")
    zl = onu_jobs.preview(z, "authorize")
    assert "interface gpon-olt_1/2/4" in zl and "onu 3 type F660 sn ZTEGC0FFEE12" in zl
    assert "service-port 1 vport 1 user-vlan 100 vlan 100" in zl and zl[-1] == "write"
    assert "no onu 3" in onu_jobs.preview(z, "remove")


@pytest.mark.parametrize("bad", [{"onu_id": None}, {"vlan": 5000}, {"port": "abc"}, {"onu_type": "F660\nreboot"}, {"line_profile": "1\n"}])
def test_bad_values_never_reach_the_olt(db, bad):
    _, r, _, _ = _site()
    o = OpticalUnit.objects.create(serial="HWTC1A2B3C4D", olt=_olt(r), port="0/1/3", onu_id=1)
    if bad == {"onu_id": None}:
        o.onu_id = None
        o.save()
        bad = {}
    with pytest.raises(onu_jobs.JobError):
        onu_jobs.preview(o, "authorize", bad)
    with pytest.raises(onu_jobs.JobError):
        onu_jobs.clean_serial("bad sn!")
    # a description can't carry a second command: it is cleaned to letters, numbers, spaces, . and -
    assert onu_jobs.values(OpticalUnit(serial="HWTC1A2B3C4D", port="0/1/3", onu_id=1), o.olt, {"desc": "x; reboot\nsave"})["desc"] == "x rebootsave"


def test_parse_signal_and_new_boxes():
    hw = "  Rx optical power(dBm)                  : -21.35\n  Tx optical power(dBm)                  : 2.11\n"
    assert onu_jobs.parse_signal(hw) == (-21.35, 2.11)
    zte = "OLT                  ONU              Attenuation\n up      Rx :-7.55(dbm)      Tx:2.65(dbm)        10.20(dB)\n down    Tx :5.12(dbm)       Rx:-23.40(dbm)      28.52(dB)"
    rx, _ = onu_jobs.parse_signal(zte.split("\n", 2)[2])
    assert rx == -23.40
    found = onu_jobs.parse_new("F/S/P : 0/1/2\nOnt SN : 485754431A2B3C4D (HWTC-1A2B3C4D)\nF/S/P : 0/1/5\nOnt SN : 48575443DEADBEEF (HWTC-DEADBEEF)")
    assert found == [{"serial": "HWTC1A2B3C4D", "port": "0/1/2"}, {"serial": "HWTCDEADBEEF", "port": "0/1/5"}]
    z = onu_jobs.parse_new("OnuIndex                 Sn                  State\ngpon-onu_1/2/1:1         ZTEGC1234567        unknown")
    assert z == [{"serial": "ZTEGC1234567", "port": "1/2/1"}]


# ------------------------------------------------------------------------------------------------ through the agent
def test_authorise_goes_to_the_site_agent_and_comes_back(seeded):
    node, r, secret, _ = _site()
    olt = _olt(r)
    onu = OpticalUnit.objects.create(serial="HWTC1A2B3C4D", port="0/1/3", status="waiting")
    owner = login("owner@demo.netpilot.co.ke")
    res = owner.post(f"/api/v1/ops/onus/{onu.pk}/job/", {"job": "authorize", "olt": olt.pk, "onu_id": 4, "vlan": 100, "mode": "bridge"}, format="json")
    assert res.status_code == 200, res.content
    assert res.json()["state"] == "waiting"
    cmd = SiteCommand.objects.get(action="olt_cli")
    assert cmd.node == node and cmd.args["password"] == "olt-secret-pw" and cmd.args["host"] == "192.168.50.10"
    assert any("ont add 3 4 sn-auth HWTC1A2B3C4D" in x for x in cmd.args["lines"])
    # the agent collects it…
    reply = _ingest(secret)
    assert [c["id"] for c in reply["site_commands"]] == [cmd.pk]
    assert reply["site_commands"][0]["args"]["lines"] == cmd.args["lines"]
    # …and reports what the OLT said
    _ingest(secret, site_results=[{"id": cmd.pk, "ok": True, "detail": "MA5608T(config-if-gpon-0/1)#ont add ...\n  Number of ONTs that can be added: 1, success: 1"}])
    onu.refresh_from_db()
    cmd.refresh_from_db()
    assert onu.status == "online" and onu.job_state == "done" and onu.onu_id == 4 and onu.vlan == 100 and onu.olt == olt
    assert cmd.status == "done" and cmd.args["password"] == "***"  # OLT password never kept after the job
    assert not AuditLog.objects.filter(metadata__icontains="olt-secret-pw").exists()
    # a failed job is shown with the OLT's answer
    sig = owner.post(f"/api/v1/ops/onus/{onu.pk}/job/", {"job": "signal"}, format="json").json()
    c2 = SiteCommand.objects.get(pk=sig["command"])
    _ingest(secret, site_results=[{"id": c2.pk, "ok": True, "detail": "Rx optical power(dBm)   : -26.10\nTx optical power(dBm) : 2.0"}])
    onu.refresh_from_db()
    assert onu.rx_power == -26.10
    rb = owner.post(f"/api/v1/ops/onus/{onu.pk}/job/", {"job": "reboot"}, format="json").json()
    _ingest(secret, site_results=[{"id": rb["command"], "ok": False, "detail": "Failure: The ONT does not exist"}])
    onu.refresh_from_db()
    assert onu.job_state == "failed" and "does not exist" in onu.job_detail


def test_find_new_boxes_creates_waiting_onus(seeded):
    _, r, secret, _ = _site()
    olt = _olt(r)
    owner = login("owner@demo.netpilot.co.ke")
    res = owner.post(f"/api/v1/ops/olts/{olt.pk}/find-new/").json()
    _ingest(secret, site_results=[{"id": res["command"], "ok": True,
                                   "detail": "F/S/P : 0/1/2\nOnt SN : 485754431A2B3C4D (HWTC-1A2B3C4D)\n"}])
    o = OpticalUnit.objects.get(serial="HWTC1A2B3C4D")
    assert o.status == "waiting" and o.port == "0/1/2" and o.olt == olt


def test_old_agent_is_told_to_update(seeded):
    _, r, secret, tok = _site(version="2.5")
    olt = _olt(r)
    onu = OpticalUnit.objects.create(serial="HWTC1A2B3C4D", olt=olt, port="0/1/3", onu_id=1, status="online")
    login("owner@demo.netpilot.co.ke").post(f"/api/v1/ops/onus/{onu.pk}/job/", {"job": "reboot"}, format="json")
    reply = _ingest(secret, heartbeat={"version": "2.5"})
    assert reply["site_commands"] == []
    onu.refresh_from_db()
    assert onu.job_state == "failed" and "older than version 2.6" in onu.job_detail


def test_unchecked_brand_and_permissions(seeded):
    _, r, _, _ = _site()
    vsol = _olt(r, brand="vsol", name="V-SOL")
    onu = OpticalUnit.objects.create(serial="GPON00ABCDEF", olt=vsol, port="0/1", onu_id=2)
    owner = login("owner@demo.netpilot.co.ke")
    res = owner.post(f"/api/v1/ops/onus/{onu.pk}/job/", {"job": "authorize"}, format="json")
    assert res.status_code == 400 and "Commands" in res.json()["detail"]
    c = owner.get(f"/api/v1/ops/olts/{vsol.pk}/commands/").json()
    assert c["built_in"] is False and c["checked"] is False and c["templates"]["authorize"]
    saved = owner.put(f"/api/v1/ops/olts/{vsol.pk}/commands/", {"authorize": "enable\nonu add {onu_id} sn {sn}", "remove": ["onu delete {onu_id}"]}, format="json").json()
    assert saved["checked"] is True and saved["templates"]["authorize"] == ["enable", "onu add {onu_id} sn {sn}"]
    assert owner.post(f"/api/v1/ops/onus/{onu.pk}/job/", {"job": "authorize", "preview": True}, format="json").json()["lines"] == ["enable", "onu add 2 sn GPON00ABCDEF"]
    assert login("customer@demo.netpilot.co.ke").post(f"/api/v1/ops/onus/{onu.pk}/job/", {"job": "authorize"}, format="json").status_code == 403
    # passwords never come back from the API
    got = owner.get(f"/api/v1/ops/olts/{vsol.pk}/").json()
    assert "cli_password" not in got and got["has_cli_password"] is True and "olt-secret-pw" not in json.dumps(got)


def test_demo_olt_authorises_instantly(seeded):
    r = Router.objects.filter(is_demo=True).first() or Router.objects.first()
    Router.objects.filter(pk=r.pk).update(is_demo=True, management="direct")
    olt = _olt(Router.objects.get(pk=r.pk))
    onu = OpticalUnit.objects.create(serial="HWTC11112222", port="0/1/1", status="waiting")
    res = login("owner@demo.netpilot.co.ke").post(f"/api/v1/ops/onus/{onu.pk}/authorize/", {"olt": olt.pk, "onu_id": 1}, format="json").json()
    assert res["state"] == "done" and res["onu"]["status"] == "online"


# ------------------------------------------------------------------------------------------------ real telnet session
class FakeHuaweiOlt(threading.Thread):
    """A tiny Telnet OLT: asks for user/password, shows prompts, asks the { <cr> } question and (y/n)."""

    def __init__(self):
        super().__init__(daemon=True)
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(1)
        self.port = self.srv.getsockname()[1]
        self.got = []

    def run(self):
        c, _ = self.srv.accept()
        f = c.makefile("rwb", buffering=0)

        def say(t):
            f.write(t.encode())

        def ask():
            line = b""
            while not line.endswith(b"\n"):
                ch = f.read(1)
                if not ch:
                    return None
                line += ch
            return line.decode().strip()

        say(bytes([255, 251, 1]).decode("latin1") + "\r\n>>User name:")
        user = ask()
        say("\r\n>>User password:")
        pw = ask()
        if (user, pw) != ("netpilot", "pw1"):
            say("\r\nUsername or password invalid\r\n")
            c.close()
            return
        say("\r\n  Huawei Integrated Access Software (MA5608T).\r\nMA5608T>")
        prompt = "MA5608T>"
        while True:
            cmd = ask()
            if cmd is None:
                break
            self.got.append(cmd)
            if cmd == "enable":
                prompt = "MA5608T#"
            elif cmd == "config":
                prompt = "MA5608T(config)#"
            elif cmd.startswith("interface gpon"):
                prompt = "MA5608T(config-if-gpon-0/1)#"
            elif cmd.startswith("display ont optical-info"):
                say("\r\n{ <cr>|ont-id<U><0,127> }:")
                ask()
                say("\r\n  Rx optical power(dBm)   : -19.87\r\n  Tx optical power(dBm)   : 2.30\r\n---- More ( Press 'Q' to break ) ----")
                f.read(1)
                say("\r\n  Temperature(C)  : 41\r\n")
            elif cmd.startswith("ont reset"):
                say("\r\n  Are you sure to reset the ONT(s)? (y/n)[n]:")
                self.got.append("answer:" + (ask() or ""))
            elif cmd == "bad command":
                say("\r\n                ^\r\n  % Unknown command, the error locates at '^'\r\n")
            elif cmd == "quit":
                prompt = "MA5608T(config)#" if "gpon" in prompt else "MA5608T#"
            say("\r\n" + prompt)
        c.close()


def test_cli_runner_talks_to_a_real_telnet_olt():
    olt = FakeHuaweiOlt()
    olt.start()
    ok, out = cli_run("127.0.0.1", olt.port, "telnet", "netpilot", "pw1",
                      ["enable", "config", "interface gpon 0/1", "display ont optical-info 3 7", "ont reset 3 7", "quit", "quit"], timeout=5)
    assert ok, out
    assert onu_jobs.parse_signal(out) == (-19.87, 2.30)
    assert "answer:y" in olt.got and olt.got[:3] == ["enable", "config", "interface gpon 0/1"]
    olt2 = FakeHuaweiOlt()
    olt2.start()
    ok, out = cli_run("127.0.0.1", olt2.port, "telnet", "netpilot", "pw1", ["enable", "bad command", "config"], timeout=5)
    assert not ok and "Unknown command" in out and "config" not in olt2.got  # stops at the first error
    olt3 = FakeHuaweiOlt()
    olt3.start()
    from apps.ops.cli_runner import CliError

    with pytest.raises(CliError):
        cli_run("127.0.0.1", olt3.port, "telnet", "netpilot", "wrong", ["enable"], timeout=4)


# ------------------------------------------------------------------------------------------------ Starlink
def test_starlink_restart_goes_to_the_site_agent(seeded):
    node, _, secret, _ = _site()
    dish = StarlinkTerminal.objects.create(name="Busia dish", node=node)
    owner = login("owner@demo.netpilot.co.ke")
    res = owner.post(f"/api/v1/network/starlink/{dish.pk}/control/", {"action": "reboot"}, format="json").json()
    assert res["state"] == "waiting"
    reply = _ingest(secret)
    job = reply["site_commands"][0]
    assert job["action"] == "starlink_reboot" and job["args"]["dish"] == "192.168.100.1"
    _ingest(secret, site_results=[{"id": job["id"], "ok": True, "detail": "dish restarting"}])
    dish.refresh_from_db()
    assert dish.latest_metrics["last_action"]["what"] == "reboot" and dish.latest_metrics["last_action"]["ok"]
    assert owner.post(f"/api/v1/network/starlink/{dish.pk}/control/", {"action": "explode"}, format="json").status_code == 400
    assert login("tech@demo.netpilot.co.ke").post(f"/api/v1/network/starlink/{dish.pk}/control/", {"action": "stow"}, format="json").status_code == 403
    hist = owner.get(f"/api/v1/network/starlink/{dish.pk}/history/").json()
    assert hist["last_action"]["what"] == "reboot"


def test_starlink_demo_and_no_agent(seeded):
    dish = StarlinkTerminal.objects.create(name="Demo dish")
    owner = login("owner@demo.netpilot.co.ke")
    assert owner.post(f"/api/v1/network/starlink/{dish.pk}/control/", {"action": "stow"}, format="json").json()["state"] == "done"


def test_demo_generator_never_overwrites_a_real_dish(seeded):
    from apps.network.tasks import poll_starlink_terminals

    node, _, secret, _ = _site()
    dish = StarlinkTerminal.objects.create(name="Real", node=node)
    _ingest(secret, starlink=[{"terminal_id": dish.pk, "metrics": {"state": "CONNECTED", "latency_ms": 31, "obstruction_percent": 0.4}}])
    poll_starlink_terminals()
    dish.refresh_from_db()
    assert dish.latest_metrics["simulated"] is False and dish.latest_metrics["latency_ms"] == 31


# ------------------------------------------------------------------------------------------------ SNMP devices
def test_wireless_link_switch_and_ups_through_the_agent(seeded):
    node, _, secret, _ = _site()
    owner = login("owner@demo.netpilot.co.ke")
    link = owner.post("/api/v1/network/snmp-devices/", {"name": "Busia → Tower B", "kind": "wireless_link", "profile": "ubiquiti_airmax", "node": node.pk,
                                                        "host": "192.168.88.20", "community": "np-ro-1", "link_peer": "Tower B"}, format="json")
    assert link.status_code == 201, link.content
    assert "community" not in link.json() and link.json()["has_community"]
    ups = owner.post("/api/v1/network/snmp-devices/", {"name": "Busia UPS", "kind": "ups", "profile": "ups_standard", "node": node.pk, "host": "192.168.88.30"}, format="json").json()
    sw = owner.post("/api/v1/network/snmp-devices/", {"name": "Cabinet switch", "kind": "switch", "profile": "switch", "node": node.pk, "host": "192.168.88.40"}, format="json").json()
    assert owner.post("/api/v1/network/snmp-devices/", {"name": "x", "kind": "switch", "profile": "switch", "host": "1.2.3.4"}, format="json").status_code == 400  # site needed
    reply = _ingest(secret)
    watch = {w["id"]: w for w in reply["snmp_watch"]}
    assert watch[link.json()["id"]]["community"] == "np-ro-1" and "signal_dbm" in watch[link.json()["id"]]["get"]
    assert "port_status" in watch[sw["id"]]["walk"]
    _ingest(secret, snmp=[
        {"id": link.json()["id"], "ok": True, "get": {"signal_dbm": -74, "noise_dbm": -95, "ccq_percent": 91, "stations": 1, "sys_uptime": 8640000}},
        {"id": ups["id"], "ok": True, "get": {"battery_status": 2, "charge_percent": 88, "runtime_min": 52, "output_source": 5, "input_voltage": 0}},
        {"id": sw["id"], "ok": True, "get": {"ports_total": 8}, "walk": {"port_status": [1, 1, 2, 1, 2, 2, 2, 1]}},
    ])
    d = {x.pk: x for x in SnmpDevice.objects.all()}
    l, u, s = d[link.json()["id"]], d[ups["id"]], d[sw["id"]]
    assert l.status == "degraded" and "Weak link" in l.problem and l.readings["snr_db"] == 21 and l.readings["uptime_seconds"] == 86400
    assert u.status == "degraded" and "running on battery" in u.problem
    assert s.status == "online" and s.readings["ports_up"] == 4 and s.readings["ports_down"] == 4
    snmp_devices.poll_direct()  # raises the alerts
    assert SecurityAlert.objects.filter(code="ops.power_on_battery", acknowledged_at__isnull=True).exists()
    assert SecurityAlert.objects.filter(code="ops.wireless_link_weak", acknowledged_at__isnull=True).exists()
    devs = owner.get("/api/v1/ops/devices/").json()
    types = {r["type"] for r in devs["results"]}
    assert {"wireless_link", "ups", "switch"} <= types
    assert any(x["type"] == "ups" and x["total"] == 1 for x in devs["summary"])
    # another site's agent can't report for these
    _, _, other, _ = _site("KSM")
    _ingest(other, snmp=[{"id": ups["id"], "ok": True, "get": {"charge_percent": 5}}])
    u.refresh_from_db()
    assert u.readings["charge_percent"] == 88
    assert login("tech@demo.netpilot.co.ke").post("/api/v1/network/snmp-devices/", {"name": "x"}, format="json").status_code == 403


def test_demo_snmp_device_reads(seeded):
    d = SnmpDevice.objects.create(name="Demo link", kind="wireless_link", profile="ubiquiti_airmax", host="demo", is_demo=True, reach="direct")
    r = login("owner@demo.netpilot.co.ke").post(f"/api/v1/network/snmp-devices/{d.pk}/check/").json()
    assert r["device"]["status"] == "online" and r["device"]["readings"]["signal_dbm"] < -50


# ------------------------------------------------------------------------------------------------ router upkeep
def test_router_updates_templates_and_restore(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    demo = Router.objects.filter(management="direct").first()
    Router.objects.filter(pk=demo.pk).update(is_demo=True)
    chk = owner.post(f"/api/v1/network/routers/{demo.pk}/upkeep/", {"action": "check"}, format="json").json()
    assert chk["state"] == "done" and chk["result"]["latest"]
    assert owner.get(f"/api/v1/network/routers/{demo.pk}/upkeep/").json()["update_check"]["data"]["latest"]
    _, agent_router, secret, _ = _site()
    q = owner.post(f"/api/v1/network/routers/{agent_router.pk}/upkeep/", {"action": "install"}, format="json").json()
    assert q["state"] == "waiting" and RouterCommand.objects.filter(router=agent_router, action="install_update").exists()
    assert login("tech@demo.netpilot.co.ke").post(f"/api/v1/network/routers/{agent_router.pk}/upkeep/", {"action": "install"}, format="json").status_code == 403
    # templates: dangerous lines refused
    bad = owner.post("/api/v1/network/config-templates/", {"name": "bad", "body": "/system reset-configuration no-defaults=yes"}, format="json")
    assert bad.status_code == 400
    t = owner.post("/api/v1/network/config-templates/", {"name": "DNS & time", "body": "# basics\n/ip dns set servers=1.1.1.1\n/system ntp client set enabled=yes"}, format="json").json()
    pv = owner.post(f"/api/v1/network/config-templates/{t['id']}/apply/", {"routers": [demo.pk, agent_router.pk]}, format="json").json()
    assert pv["dry_run"] and pv["lines"] == ["/ip dns set servers=1.1.1.1", "/system ntp client set enabled=yes"]
    assert not RouterCommand.objects.filter(action="run_script").exists()  # preview changes nothing
    sent = owner.post(f"/api/v1/network/config-templates/{t['id']}/apply/", {"routers": [demo.pk, agent_router.pk], "confirm": True}, format="json").json()
    states = {r["router"]: r["state"] for r in sent["results"]}
    assert states[demo.name] == "done" and states[agent_router.name] == "waiting"
    cmd = RouterCommand.objects.get(router=agent_router, action="run_script")
    assert "/ip dns set servers=1.1.1.1" in cmd.args[1]
    # restore: only safe sections, never logins
    b = RouterConfigBackup.objects.create(router=agent_router, data={"ppp/profile": [{"name": "np-10m", "rate-limit": "10M/10M"}],
                                                                     "ppp/secret": [{"name": "cust1", "profile": "np-10m"}],
                                                                     "ip/pool": [{"name": "pool1", "ranges": "100.64.10.2-100.64.13.254"}]})
    p = owner.post(f"/api/v1/ops/router-backups/{b.pk}/restore/", {}, format="json").json()
    assert p["dry_run"] and any("ppp profile add" in x for x in p["lines"]) and not any("secret" in x for x in p["lines"])
    done = owner.post(f"/api/v1/ops/router-backups/{b.pk}/restore/", {"confirm": True}, format="json").json()
    assert done["state"] == "waiting"


def test_agent_runs_site_jobs_and_reads_snmp(monkeypatch):
    agent = _agent_module()
    assert {"olt_cli", "starlink_reboot"} <= agent.SITE_ALLOWED and "run_script" in agent.ALLOWED
    ran = []
    monkeypatch.setattr(agent, "olt_cli", lambda a: (ran.append(a["lines"]) or (True, "ok")))
    monkeypatch.setattr(agent, "starlink_job", lambda action, a: (True, action))
    res = agent.apply_site([{"id": 1, "action": "olt_cli", "args": {"lines": ["enable"]}}, {"id": 2, "action": "starlink_stow", "args": {}},
                            {"id": 3, "action": "rm_rf", "args": {}}])
    assert [r["ok"] for r in res] == [True, True, False] and ran == [["enable"]]
    monkeypatch.setattr(agent, "SNMP_WATCH", [{"id": 9, "host": "127.0.0.1", "port": 9, "community": "x", "get": {"a": "1.3.6.1.2.1.1.3.0"}, "walk": {}}])
    out = agent.read_snmp()
    assert out[0]["id"] == 9 and out[0]["ok"] is False  # nothing listens: reported, never crashes


def _agent_module():
    path = ROOT / "edge-agent" / "agent.py"
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location("netpilot_edge_agent_dm", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_agent_copies_match_the_server():
    """The site agent ships its own copies of the SNMP reader and the OLT command-line runner."""
    assert (ROOT / "edge-agent" / "snmp.py").read_text() == (ROOT / "backend" / "apps" / "ops" / "snmp.py").read_text()
    assert (ROOT / "edge-agent" / "clirun.py").read_text() == (ROOT / "backend" / "apps" / "ops" / "cli_runner.py").read_text()
    assert "COPY agent.py snmp.py clirun.py" in (ROOT / "edge-agent" / "Dockerfile").read_text()


def test_guides_cover_every_device():
    data = json.loads((ROOT / "frontend" / "src" / "content" / "deviceGuides.json").read_text())
    ids = [g["id"] for g in data["guides"]]
    for need in ("starlink", "mikrotik", "radius", "agent", "ap", "omada", "ruijie", "olt", "onu", "customer-router", "tr069", "links", "switch", "ups"):
        assert need in ids
    for g in data["guides"]:
        assert g["steps"] and all(s["t"] and s["d"] for s in g["steps"])
    md = (ROOT / "docs" / "DEVICE_SETUP_GUIDE.md").read_text()
    assert all(g["title"] in md for g in data["guides"])
