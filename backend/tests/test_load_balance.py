"""Load balancing: two or more internet links on one MikroTik, with a Safe-Mode style automatic undo."""
import hashlib
import importlib.util
from pathlib import Path

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import AuditLog
from apps.network import loadbalance as lb
from apps.network.models import AgentToken, DistributionNode, LoadBalance, Router, RouterCommand

from .conftest import login

pytestmark = pytest.mark.django_db
TWO = [{"port": "ether1-starlink", "gateway": "192.168.1.1", "weight": 2}, {"port": "ether5-safaricom", "gateway": "10.71.20.1", "weight": 1}]


def _demo():
    return Router.objects.create(name="Busia core", host="192.168.88.1", role="core", is_demo=True)


def _url(r, action=""):
    return f"/api/v1/network/routers/{r.pk}/load-balance/" + (f"{action}/" if action else "")


# ---------------------------------------------------------------------------------------------- the plan
def test_share_plan_splits_by_weight_and_every_link_backs_up_the_others():
    plan = lb.build_plan(TWO, "share")
    assert all(row["data"]["comment"] == lb.TAG and row["path"] in lb.PATHS for row in plan)
    pcc = [r["data"] for r in plan if "per-connection-classifier" in r["data"]]
    assert [p["per-connection-classifier"] for p in pcc] == ["both-addresses:3/0", "both-addresses:3/1", "both-addresses:3/2"]
    assert [p["new-connection-mark"] for p in pcc] == ["np-c-ether1-starlink"] * 2 + ["np-c-ether5-safaricom"]
    defaults = [r["data"] for r in plan if r["path"] == "ip/route" and r["data"].get("dst-address") == "0.0.0.0/0"]
    assert len(defaults) == 4  # 2 tables x 2 links
    own = [d for d in defaults if d["routing-table"] == "np-lb-ether1-starlink"]
    assert [(d["gateway"], d["distance"]) for d in own] == [("198.41.0.4", "1"), ("192.33.4.12", "2")]
    assert all(d["check-gateway"] == "ping" and d["target-scope"] == "11" for d in defaults)
    # each link is checked through itself: the probe host is pinned to that link's gateway
    assert {"dst-address": "198.41.0.4/32", "gateway": "192.168.1.1", "scope": "10", "comment": lb.TAG} in [r["data"] for r in plan]
    # private and customer networks are left alone
    assert plan[[r["path"] for r in plan].index("ip/firewall/mangle")]["data"]["action"] == "accept"
    assert "/ip firewall mangle add" in lb.plan_script(plan)


def test_backup_plan_sends_everything_to_the_main_link():
    plan = lb.build_plan(TWO, "backup", "ether5-safaricom")
    marks = [r["data"] for r in plan if r["data"].get("action") == "mark-connection" and "in-interface" not in r["data"]
             and r["data"]["chain"] == "prerouting"]
    assert len(marks) == 1 and marks[0]["new-connection-mark"] == "np-c-ether5-safaricom"
    assert not any("per-connection-classifier" in r["data"] for r in plan)
    main = [r["data"] for r in plan if r["data"].get("routing-table") == "np-lb-ether5-safaricom" and r["data"].get("dst-address") == "0.0.0.0/0"]
    assert [(d["gateway"], d["distance"]) for d in main] == [("192.33.4.12", "1"), ("198.41.0.4", "2")]


@pytest.mark.parametrize("links,mode,main,msg", [
    (TWO[:1], "share", "", "at least two"),
    ([TWO[0], TWO[0]], "share", "", "once"),
    ([TWO[0], {"port": "ether5-safaricom", "gateway": ""}], "share", "", "gateway"),
    ([TWO[0], {"port": "ether2-dist", "gateway": "10.0.0.1"}], "share", "", "bridge"),
    ([TWO[0], {"port": "ether9", "gateway": "10.0.0.1"}], "share", "", "isn't on this router"),
    (TWO, "backup", "lte1", "main link"),
    (TWO, "ecmp", "", "Choose"),
    ([TWO[0], {**TWO[1], "weight": 50}], "share", "", "between 1 and 10"),
])
def test_settings_that_cannot_work_are_refused(links, mode, main, msg):
    ports = [{"name": "ether1-starlink", "bridge": ""}, {"name": "ether5-safaricom", "bridge": ""},
             {"name": "ether2-dist", "bridge": "bridge-customers"}, {"name": "lte1", "bridge": ""}]
    with pytest.raises(ValueError, match=msg):
        lb.validate(lb.clean_links(links), mode, main, ports)


# ------------------------------------------------------------------------------------ RouterOS steps (fake)
class FakePath(list):
    def __init__(self, store, key, fail_on=None):
        super().__init__(store.setdefault(key, []))
        self.store, self.key, self.fail_on = store, key, fail_on

    def add(self, **data):
        if self.fail_on and self.fail_on(self.key, data):
            raise RuntimeError("failure: bad value")
        rows = self.store[self.key]
        rows.append({".id": f"*{len(rows) + 1}{self.key}", **data})

    def remove(self, rid):
        self.store[self.key] = [r for r in self.store[self.key] if r[".id"] != rid]


def _opener(store, fail_on=None):
    return lambda *parts: FakePath(store, "/".join(parts), fail_on)


def test_turning_off_removes_only_what_netpilot_added():
    store = {"ip/firewall/nat": [{".id": "*A", "chain": "srcnat", "action": "masquerade", "comment": "defconf"}],
             "ip/route": [{".id": "*R", "dst-address": "0.0.0.0/0", "gateway": "192.168.1.1", "dynamic": True, "comment": ""}]}
    p = _opener(store)
    n = lb.routeros_apply(p, lb.build_plan(TWO, "share"))
    assert n == sum(len(v) for v in store.values()) - 2
    lb.routeros_remove(p)
    assert store["ip/firewall/nat"] == [{".id": "*A", "chain": "srcnat", "action": "masquerade", "comment": "defconf"}]
    assert len(store["ip/route"]) == 1 and all(not v for k, v in store.items() if k not in ("ip/firewall/nat", "ip/route"))


def test_a_refused_entry_rolls_everything_back():
    store = {}
    p = _opener(store, fail_on=lambda key, data: key == "ip/route" and data.get("distance") == "2")
    with pytest.raises(RuntimeError):
        lb.routeros_apply(p, lb.build_plan(TWO, "share"))
    assert all(not v for v in store.values())


def test_plan_outside_load_balancing_is_refused():
    with pytest.raises(ValueError):
        lb.routeros_apply(_opener({}), [{"path": "ip/firewall/filter", "data": {"chain": "forward", "action": "accept"}}])


def test_reading_ports_finds_gateways_and_bridged_ports():
    store = {"interface": [{"name": "ether1", "type": "ether", "running": True}, {"name": "ether2", "type": "ether", "running": True},
                           {"name": "bridge1", "type": "bridge"}, {"name": "pppoe-out1", "type": "pppoe-out", "running": True}],
             "ip/address": [{"address": "192.168.1.20/24", "interface": "ether1"}],
             "ip/dhcp-client": [{"interface": "ether1", "gateway": "192.168.1.1"}],
             "interface/bridge/port": [{"interface": "ether2", "bridge": "bridge1"}],
             "ip/route": [{"dst-address": "0.0.0.0/0", "immediate-gw": "192.168.1.1%ether1"}]}
    ports = {p["name"]: p for p in lb.routeros_ports(_opener(store))}
    assert set(ports) == {"ether1", "ether2", "pppoe-out1"}
    assert ports["ether1"]["gateway"] == "192.168.1.1" and ports["ether1"]["source"] == "dhcp"
    assert ports["ether2"]["bridge"] == "bridge1" and ports["pppoe-out1"]["gateway"] == "pppoe-out1"


def test_site_agent_runs_the_same_steps():
    spec = importlib.util.spec_from_file_location("edge_agent_lb", Path(__file__).resolve().parents[2] / "edge-agent" / "agent.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert {"lb_apply", "lb_remove"} <= mod.ALLOWED and hasattr(mod.Router, "lb_apply") and hasattr(mod.Router, "_lb")
    assert mod.LB_TAG == lb.TAG and mod.LB_PATHS == lb.PATHS
    a, b = {}, {}
    plan = lb.build_plan(TWO, "share")
    lb.routeros_apply(_opener(a), plan)
    mod.routeros_apply(_opener(b), plan)
    assert a == b
    mod.routeros_remove(_opener(b))
    assert all(not v for v in b.values())


# ------------------------------------------------------------------------------------------------- API
def test_turn_on_keep_and_turn_off_on_a_router(seeded):
    r = _demo()
    c = login("owner@demo.netpilot.co.ke")
    view = c.get(_url(r)).json()
    assert view["state"] == "off" and {p["name"] for p in view["ports"]} >= {"ether1-starlink", "ether5-safaricom", "ether2-dist"}
    on = c.post(_url(r, "on"), {"mode": "share", "links": TWO}, format="json")
    assert on.status_code == 200, on.content
    body = on.json()
    assert body["state"] == "trial" and 0 < body["seconds_left"] <= lb.TRIAL_MINUTES * 60 and body["installed"]
    assert [(h["port"], h["up"], h["carried_by"]) for h in body["health"]] == [
        ("ether1-starlink", True, "ether1-starlink"), ("ether5-safaricom", True, "ether5-safaricom")]
    assert all(h["ping_ms"] for h in body["health"]) and "per-connection-classifier" in body["script"]
    assert c.post(_url(r, "keep")).json()["state"] == "on"
    off = c.post(_url(r, "off")).json()
    assert off["state"] == "off" and off["installed"] is False
    actions = set(AuditLog.objects.filter(action__startswith="network.load_balance").values_list("action", flat=True))
    assert actions == {"network.load_balance_on", "network.load_balance_kept", "network.load_balance_off"}


def test_bad_settings_get_a_plain_reason(seeded):
    r = _demo()
    res = login("owner@demo.netpilot.co.ke").post(_url(r, "on"), {"mode": "share", "links": [TWO[0], {"port": "ether2-dist", "gateway": "x"}]}, format="json")
    assert res.status_code == 400 and "bridge" in str(res.json())
    assert not LoadBalance.objects.filter(router=r, state="trial").exists()


@pytest.mark.parametrize("who", ["noc", "ops", "support"])
def test_only_the_owner_or_super_admin_can_change_it(seeded, who):
    r = _demo()
    c = login(f"{who}@demo.netpilot.co.ke")
    view = c.get(_url(r))
    assert view.status_code == 200 and view.json()["can_change"] is False
    for action in ("on", "keep", "off"):
        res = c.post(_url(r, action), {"mode": "share", "links": TWO}, format="json")
        assert res.status_code == 403 and "owner" in str(res.json())
    assert c.post(_url(r, "check")).status_code == 200  # anyone who can see the network can re-check the links
    assert not LoadBalance.objects.filter(router=r).exclude(state="off").exists()


def test_owner_can_change_it(seeded):
    assert login("owner@demo.netpilot.co.ke").get(_url(_demo())).json()["can_change"] is True


def test_nobody_confirms_so_it_undoes_itself(seeded):
    r = _demo()
    c = login("owner@demo.netpilot.co.ke")
    c.post(_url(r, "on"), {"mode": "backup", "links": TWO, "main_port": "ether1-starlink"}, format="json")
    LoadBalance.objects.filter(router=r).update(confirm_by=timezone.now() - timezone.timedelta(seconds=1))
    assert lb.undo_unconfirmed() == {"undone": 1}
    row = LoadBalance.objects.get(router=r)
    assert row.state == "off" and "by itself" in row.last_note
    assert c.get(_url(r)).json()["installed"] is False
    assert lb.undo_unconfirmed() == {"undone": 0}


def test_router_behind_starlink_goes_through_the_site_agent(seeded):
    node = DistributionNode.objects.create(name="Site LB", code="SLB")
    r = Router.objects.create(name="SLB-core", host="192.168.88.1", node=node, management="agent", provisioning_method="api", role="core")
    secret = "agent-SLB"
    AgentToken.objects.create(name="SLB agent", node=node, token_hash=hashlib.sha256(secret.encode()).hexdigest())
    c = login("owner@demo.netpilot.co.ke")

    def report(extra):
        body = {"heartbeat": {"version": "2.4", "host": "pi"}, "results": [],
                "routers": [{"router_id": r.pk, "ok": True, "identity": "slb", "resources": {}, **extra}]}
        return APIClient().post("/api/v1/network/ingest/", body, format="json", HTTP_AUTHORIZATION=f"Agent {secret}")

    report({})  # an older agent that doesn't read load balancing
    assert "Update the site agent" in c.get(_url(r)).json()["ports_error"]
    ports = [{"name": "ether1", "type": "ether", "running": True, "gateway": "192.168.1.1", "bridge": ""},
             {"name": "ether2", "type": "ether", "running": True, "gateway": "10.0.0.1", "bridge": "", "password": "x"}]
    report({"lb": {"ports": ports, "status": {"installed": False, "tables": {}, "pings": {}}}})
    view = c.get(_url(r)).json()
    assert [p["name"] for p in view["ports"]] == ["ether1", "ether2"] and "password" not in view["ports"][1]
    links = [{"port": "ether1", "gateway": "192.168.1.1"}, {"port": "ether2", "gateway": "10.0.0.1"}]
    assert c.post(_url(r, "on"), {"mode": "share", "links": links}, format="json").json()["state"] == "trial"
    c.post(_url(r, "off"))
    cmds = list(RouterCommand.objects.filter(router=r, key="lb").values_list("action", "status"))
    assert cmds == [("lb_apply", "superseded"), ("lb_remove", "queued")]


# ------------------------------------------------------------------------------------------- Dec 21 fixes
def test_link_checks_never_use_dns_server_addresses():
    dns = {"1.1.1.1", "1.0.0.1", "8.8.8.8", "8.8.4.4", "9.9.9.9", "208.67.222.222", "208.67.220.220"}
    assert not dns & set(lb.PROBES) and len(set(lb.PROBES)) == lb.MAX_LINKS
    pinned = {r["data"]["dst-address"] for r in lb.build_plan(TWO, "share") if r["path"] == "ip/route" and r["data"]["dst-address"] != "0.0.0.0/0"}
    assert not {p.split("/")[0] for p in pinned} & dns


def test_setups_saved_before_the_change_still_show_their_health():
    status = {"tables": {"np-lb-ether1-starlink": [{"via": "1.1.1.1", "distance": 1, "active": True}]},
              "pings": {"1.1.1.1": {"avg_ms": 30}}}
    h = lb.link_health(lb.clean_links(TWO), status, "share")
    assert h[0]["up"] is True and h[0]["ping_ms"] == 30 and h[0]["carried_by"] == "ether1-starlink"


def test_keep_waits_until_the_router_has_applied_it(seeded, monkeypatch):
    r = _demo()
    c = login("owner@demo.netpilot.co.ke")
    c.post(_url(r, "on"), {"mode": "share", "links": TWO}, format="json")
    real = lb._call
    monkeypatch.setattr(lb, "_call", lambda router, m, *a: {"installed": False, "tables": {}, "pings": {}} if m == "lb_status" else real(router, m, *a))
    res = c.post(_url(r, "keep"))
    assert res.status_code == 400 and "hasn't applied it yet" in str(res.json())
    assert LoadBalance.objects.get(router=r).state == "trial"


def test_link_checks_are_reused_for_a_short_while(seeded, monkeypatch):
    r = _demo()
    c = login("owner@demo.netpilot.co.ke")
    c.post(_url(r, "on"), {"mode": "share", "links": TWO}, format="json")
    calls = []
    real = lb._call
    monkeypatch.setattr(lb, "_call", lambda router, m, *a: calls.append(m) or real(router, m, *a))
    lb._forget_status(r)
    c.get(_url(r))
    c.get(_url(r))
    assert calls.count("lb_status") == 1  # the second view reuses the first reading
    c.post(_url(r, "check"))
    assert calls.count("lb_status") == 2  # "Check links now" always asks the router


def test_a_dhcp_link_whose_gateway_changed_is_followed(seeded, monkeypatch):
    r = _demo()
    c = login("owner@demo.netpilot.co.ke")
    c.post(_url(r, "on"), {"mode": "share", "links": TWO}, format="json")
    applied = []
    real = lb._call

    def fake(router, m, *a):
        if m == "lb_ports":
            return [{"name": "ether1-starlink", "source": "dhcp", "gateway": "100.64.0.1"},
                    {"name": "ether5-safaricom", "source": "static", "gateway": "10.71.20.9"}]
        if m == "lb_apply":
            applied.append(a[0])
        return real(router, m, *a)

    monkeypatch.setattr(lb, "_call", fake)
    assert lb.follow_gateways() == {"updated": 1}
    row = LoadBalance.objects.get(router=r)
    assert [l["gateway"] for l in row.links] == ["100.64.0.1", "10.71.20.1"]  # static links are never changed
    assert "100.64.0.1" in str(applied[0]) and "Gateway changed" in row.last_note
    assert lb.follow_gateways() == {"updated": 0}


# ------------------------------------------------------------------------------------- "Set up this port"
class FakeRouter:
    """A tiny RouterOS: just the menus the port setup reads and changes."""

    def __init__(self, uplink_on="ether1"):
        self.data = {
            ("interface",): [{"name": "ether1", "type": "ether", "running": "true"}, {"name": "ether3", "type": "ether", "running": "true"},
                             {"name": "bridge", "type": "bridge"}],
            ("interface", "bridge", "port"): [{".id": "*1", "bridge": "bridge", "interface": "ether3", "pvid": "1"},
                                              {".id": "*2", "bridge": "bridge", "interface": "ether1"}],
            ("interface", "bridge", "host"): [{"mac-address": "AA:AA", "on-interface": uplink_on}],
            ("ip", "route"): [{"dst-address": "0.0.0.0/0", "active": "true", "immediate-gw": "192.168.88.254%bridge"}],
            ("ip", "arp"): [{"address": "192.168.88.254", "mac-address": "AA:AA"}],
            ("ip", "address"): [{"address": "192.168.88.1/24", "interface": "bridge"}],
            ("ip", "dhcp-client"): [],
        }
        self.n = 10

    def __call__(self, *path):
        rows, outer = self.data.setdefault(path, []), self

        class P(list):
            def add(self, **d):
                outer.n += 1
                rows.append({".id": f"*{outer.n}", **d})

            def remove(self, rid):
                rows[:] = [r for r in rows if r[".id"] != rid]
        return P(rows)


def test_port_setup_takes_the_port_off_the_bridge_and_restores_it_exactly():
    r = FakeRouter()
    assert lb.routeros_port_check(r, "ether3")["ok"] is True
    prev = lb.routeros_port_setup(r, "ether3")["previous"]
    assert prev == {"bridge": "bridge", "pvid": "1", "comment": ""}
    assert not any(b["interface"] == "ether3" for b in r.data[("interface", "bridge", "port")])
    dc = r.data[("ip", "dhcp-client")][0]
    assert dc["interface"] == "ether3" and dc["add-default-route"] == "no" and dc["use-peer-dns"] == "no"  # current internet untouched
    dc.update(status="bound", address="192.168.88.50/24", gateway="192.168.88.254")
    assert lb.routeros_port_status(r, "ether3")["clash"] == ["192.168.88.1/24 on bridge"]  # modem uses the customer range
    lb.routeros_port_restore(r, "ether3", prev)
    assert r.data[("ip", "dhcp-client")] == []
    assert {"bridge": "bridge", "interface": "ether3", "pvid": "1"}.items() <= next(b for b in r.data[("interface", "bridge", "port")] if b["interface"] == "ether3").items()


def test_the_port_carrying_the_current_internet_is_refused():
    r = FakeRouter(uplink_on="ether3")
    res = lb.routeros_port_check(r, "ether3")
    assert res["ok"] is False and "current internet" in res["reason"]


def test_port_setup_on_a_router_keep_and_auto_restore(seeded):
    r = _demo()
    c = login("owner@demo.netpilot.co.ke")
    assert c.post(_url(r, "port-setup"), {"port": "ether2-dist"}, format="json").status_code == 400  # distribution switch
    body = c.post(_url(r, "port-setup"), {"port": "ether3"}, format="json").json()
    assert body["port_setup"]["state"] == "trial" and 0 < body["port_setup"]["seconds_left"] <= lb.TRIAL_MINUTES * 60
    p = next(x for x in body["ports"] if x["name"] == "ether3")
    assert p["bridge"] == "" and p["source"] == "dhcp" and p["gateway"] == "192.168.8.1"  # now usable as a link
    st = c.post(_url(r, "port-status")).json()
    assert st["status"] == "bound" and "Keep the port setup" in st["advice"]
    assert c.post(_url(r, "port-keep")).json()["port_setup"]["state"] == "kept"
    # a second set-up that nobody keeps is undone by itself
    c.post(_url(r, "port-restore"))
    c.post(_url(r, "port-setup"), {"port": "ether3"}, format="json")
    row = LoadBalance.objects.get(router=r)
    row.port_setup = {**row.port_setup, "expires_at": (timezone.now() - timezone.timedelta(seconds=5)).isoformat()}
    row.save()
    lb.undo_unconfirmed()
    row.refresh_from_db()
    assert row.port_setup["state"] == "restored" and "by itself" in row.port_setup["note"]
    assert next(x for x in c.get(_url(r)).json()["ports"] if x["name"] == "ether3")["bridge"] == "bridge-customers"


@pytest.mark.parametrize("who", ["noc", "ops"])
def test_only_the_owner_sets_up_ports(seeded, who):
    r = _demo()
    res = login(f"{who}@demo.netpilot.co.ke").post(_url(r, "port-setup"), {"port": "ether3"}, format="json")
    assert res.status_code == 403


# ------------------------------------------------------------------------- Dec 22: no outage, no interruption
def test_only_new_connections_are_moved_so_running_sessions_are_not_cut():
    for plan in (lb.build_plan(TWO, "share"), lb.build_plan(TWO, "backup")):
        marks = [r["data"] for r in plan if r["data"].get("action") == "mark-connection"]
        assert marks and all(m["connection-state"] == "new" for m in marks)


def test_the_routers_own_traffic_fails_over_too():
    """The router's DNS (what customers resolve with), hotspot logins and its link to NetPilot follow the main link's
    table, which falls back to the other links, instead of the plain route that dies with the main link."""
    plan = lb.build_plan(TWO, "backup", "ether5-safaricom")
    own = [r["data"] for r in plan if r["data"].get("chain") == "output" and r["data"].get("action") == "mark-connection"]
    assert len(own) == 1 and own[0]["new-connection-mark"] == "np-c-ether5-safaricom"
    assert own[0]["dst-address-list"] == f"!{lb.LOCAL_LIST}" and own[0]["connection-state"] == "new"
    share = lb.build_plan(TWO, "share")  # the link with the biggest share
    assert [r["data"]["new-connection-mark"] for r in share if r["data"].get("chain") == "output"
            and r["data"].get("action") == "mark-connection"] == ["np-c-ether1-starlink"]


def test_the_router_undoes_it_by_itself_if_nobody_keeps_it():
    store = {}
    p = _opener(store)
    plan = lb.build_plan(TWO, "share", failsafe=True)
    assert plan[0]["path"] == "system/scheduler"  # first, so even a change cut off halfway is undone
    script = plan[0]["data"]["on-event"]
    assert f">= {lb.FAILSAFE_MINUTES}" in script and lb.FAILSAFE_MINUTES > lb.TRIAL_MINUTES
    for path in lb.PATHS:
        assert f'/{path.replace("/", " ")} remove [find comment="{lb.TAG}"]' in script
    assert script.rstrip(" }").endswith(f'/system scheduler remove [find comment="{lb.TAG}"]')  # itself, last
    lb.routeros_apply(p, plan)
    assert len(store["system/scheduler"]) == 1 and store["ip/route"]
    assert lb.routeros_keep(p) == 1 and not store["system/scheduler"] and store["ip/route"]  # kept: only the timer goes
    assert '\\"NetPilot LB\\"' in lb.plan_script(plan)  # pasteable: quotes inside the script are escaped


def test_keep_stops_the_routers_timer(seeded):
    r = _demo()
    c = login("owner@demo.netpilot.co.ke")
    c.post(_url(r, "on"), {"mode": "share", "links": TWO}, format="json")
    from apps.network.mikrotik import client_for

    paths = lambda: {row["path"] for row in client_for(r)._state()["lb_plan"]}  # noqa: E731
    assert "system/scheduler" in paths()
    assert "np-lb-failsafe" in c.get(_url(r)).json()["script"]  # shown in the commands while waiting
    kept = c.post(_url(r, "keep")).json()
    assert kept["state"] == "on" and "np-lb-failsafe" not in kept["script"]
    assert "system/scheduler" not in paths() and "ip/route" in paths()


def test_older_site_agents_get_no_timer_and_new_ones_do(seeded):
    node = DistributionNode.objects.create(name="Site FS", code="SFS")
    r = Router.objects.create(name="SFS-core", host="192.168.88.1", node=node, management="agent", provisioning_method="api", role="core")
    secret = "agent-SFS"
    AgentToken.objects.create(name="SFS agent", node=node, token_hash=hashlib.sha256(secret.encode()).hexdigest())
    c = login("owner@demo.netpilot.co.ke")
    ports = [{"name": "ether1", "type": "ether", "running": True, "gateway": "192.168.1.1", "bridge": ""},
             {"name": "ether2", "type": "ether", "running": True, "gateway": "10.0.0.1", "bridge": ""}]
    links = [{"port": "ether1", "gateway": "192.168.1.1"}, {"port": "ether2", "gateway": "10.0.0.1"}]

    def report(version):
        body = {"heartbeat": {"version": "2.8", "host": "pi"}, "results": [],
                "routers": [{"router_id": r.pk, "ok": True, "identity": "sfs", "resources": {},
                             "lb": {"ports": ports, "version": version, "status": {"installed": False, "tables": {}, "pings": {}}}}]}
        APIClient().post("/api/v1/network/ingest/", body, format="json", HTTP_AUTHORIZATION=f"Agent {secret}")

    def sent_paths():
        cmd = RouterCommand.objects.filter(router=r, action="lb_apply").order_by("-pk").first()
        return {row["path"] for row in cmd.args[0]}

    report(2)
    c.post(_url(r, "on"), {"mode": "share", "links": links}, format="json")
    assert "system/scheduler" not in sent_paths()  # an old agent would refuse it
    c.post(_url(r, "off"))
    report(3)
    c.post(_url(r, "on"), {"mode": "share", "links": links}, format="json")
    assert "system/scheduler" in sent_paths()


def test_two_identical_modems_are_refused_with_a_clear_way_out():
    same = [{"port": "ether1", "gateway": "192.168.1.1"}, {"port": "ether2", "gateway": "192.168.1.1"}]
    with pytest.raises(ValueError, match="both use the gateway 192.168.1.1.*Bypass mode"):
        lb.validate(same, "share", None)
