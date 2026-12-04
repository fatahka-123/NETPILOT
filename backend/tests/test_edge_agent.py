"""A site behind Starlink: NetPilot can't reach the router, so the site agent carries instructions and reports back."""
import hashlib
import importlib.util
from datetime import timedelta
from pathlib import Path

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core import operations
from apps.core.models import SecurityAlert
from apps.network import mikrotik
from apps.network.models import AgentToken, DistributionNode, Router, RouterCommand, StarlinkTerminal
from apps.subscriptions import services as subs
from apps.subscriptions.models import Subscription

from .conftest import login

pytestmark = pytest.mark.django_db
INGEST = "/api/v1/network/ingest/"


def _site(code="KTG"):
    node = DistributionNode.objects.create(name=f"Site {code}", code=code)
    router = Router.objects.create(name=f"{code}-core", host="192.168.88.1", node=node, management="agent",
                                   provisioning_method="api", role="core")
    dish = StarlinkTerminal.objects.create(name=f"{code}-dish", node=node)
    secret = f"agent-{code}"
    AgentToken.objects.create(name=f"{code} agent", node=node, token_hash=hashlib.sha256(secret.encode()).hexdigest())
    return node, router, dish, secret


def _report(secret, router, ppp=(), secrets=None, hotspot=(), results=(), ok=True, dish=None):
    body = {"heartbeat": {"version": "2.0", "host": "pi"}, "results": list(results),
            "routers": [{"router_id": router.pk, "ok": ok, "identity": "netpilot-ktg",
                         "resources": {"cpu_load": 12.0, "memory_used_percent": 40.0},
                         "ppp_active": [{"name": n} for n in ppp], "ppp_secrets": secrets or {},
                         "hotspot_active": list(hotspot)}]}
    if dish:
        body["starlink"] = [{"terminal_id": dish.pk, "metrics": {"state": "CONNECTED", "latency_ms": 38, "packet_loss_percent": 0.2}}]
    return APIClient().post(INGEST, body, format="json", HTTP_AUTHORIZATION=f"Agent {secret}").json()


def _move_customer_to(router):
    sub = Subscription.objects.filter(status="active", pppoe__isnull=False, package__category="internet").select_related("pppoe").first()
    type(sub.pppoe).objects.filter(pk=sub.pppoe.pk).update(router=router)
    Subscription.objects.filter(pk=sub.pk).update(router=router)
    sub.refresh_from_db()
    return sub


def test_site_reports_and_router_comes_online(seeded):
    node, router, dish, secret = _site()
    reply = _report(secret, router, ppp=["np-a", "np-b"], dish=dish)
    router.refresh_from_db()
    dish.refresh_from_db()
    assert router.status == "online" and router.identity == "netpilot-ktg"
    assert len(router.agent_snapshot["ppp_active"]) == 2 and dish.status == "online"
    assert reply["routers"][0]["id"] == router.pk


def test_block_and_unblock_travel_through_the_agent(seeded):
    node, router, dish, secret = _site()
    _report(secret, router)
    sub = _move_customer_to(router)
    from apps.network import provisioning
    provisioning.provision(sub)                                  # NetPilot can't reach the router: instructions queue
    reply = _report(secret, router)
    actions = [c["action"] for c in reply["commands"]]
    assert "upsert_ppp_secret" in actions and "ensure_ppp_profile" in actions
    up = next(c for c in reply["commands"] if c["action"] == "upsert_ppp_secret")
    assert up["args"][1] == sub.pppoe.password                    # the agent needs the password once…
    _report(secret, router, results=[{"id": c["id"], "ok": True} for c in reply["commands"]])
    stored = RouterCommand.objects.get(pk=up["id"])
    assert stored.status == "done" and stored.args[1] == "***"   # …NetPilot's copy is wiped afterwards
    # plan ends → block + sign out go out on the next report
    Subscription.objects.filter(pk=sub.pk).update(status="expired")
    sub.refresh_from_db()
    subs._network(sub, "suspend")
    reply = _report(secret, router)
    got = {(c["action"], tuple(c["args"][:2])) for c in reply["commands"]}
    assert ("set_ppp_secret_disabled", (sub.pppoe.username, True)) in got
    assert any(a == "kick_active_session" for a, _ in got)


def test_block_before_create_is_merged_not_lost(seeded):
    node, router, dish, secret = _site()
    _report(secret, router)
    client = mikrotik.client_for(router)
    client.upsert_ppp_secret("np-x", "pw", "home-10", None, False, "")
    client.set_ppp_secret_disabled("np-x", True)
    reply = _report(secret, router)
    ups = [c for c in reply["commands"] if c["action"] == "upsert_ppp_secret"]
    assert len(ups) == 1 and ups[0]["args"][4] is True
    assert not [c for c in reply["commands"] if c["action"] == "set_ppp_secret_disabled"]


def test_failed_instructions_are_retried_then_reported(seeded):
    node, router, dish, secret = _site()
    _report(secret, router)
    mikrotik.call(router, "kick_active_session", "np-y")
    reply = _report(secret, router)
    for _ in range(10):  # like the agent: report the failure, get the instruction back, try again
        if not reply["commands"]:
            break
        reply = _report(secret, router, results=[{"id": c["id"], "ok": False, "error": "trap"} for c in reply["commands"]])
    assert RouterCommand.objects.filter(router=router, status="failed").exists()
    operations.watch()
    assert SecurityAlert.objects.filter(code="ops.commands_failed", acknowledged_at__isnull=True).exists()


def test_another_sites_agent_cant_touch_this_router(seeded):
    node, router, dish, secret = _site("AAA")
    _n2, _r2, _d2, other = _site("BBB")
    mikrotik.call(router, "kick_active_session", "np-z")
    reply = _report(other, router)             # reports for a router of another site are ignored
    assert not [c for c in reply["commands"] if c["router_id"] == router.pk]
    router.refresh_from_db()
    assert router.agent_reported_at is None


def test_silent_site_is_marked_offline_and_alerted(seeded, monkeypatch):
    node, router, dish, secret = _site()
    _report(secret, router, dish=dish)
    old = timezone.now() - timedelta(minutes=8)
    Router.objects.filter(pk=router.pk).update(agent_reported_at=old)
    StarlinkTerminal.objects.filter(pk=dish.pk).update(last_seen_at=old)
    AgentToken.objects.filter(node=node).update(last_used_at=old)
    monkeypatch.setattr("apps.core.integrations.integration_mode", lambda kind: "live" if kind == "starlink" else "demo")
    operations.watch()
    router.refresh_from_db()
    dish.refresh_from_db()
    assert router.status == "offline" and dish.status == "offline"
    for code in (f"ops.router_offline.{router.pk}", f"ops.starlink_silent.{dish.pk}"):
        assert SecurityAlert.objects.filter(code=code, acknowledged_at__isnull=True).exists()
    assert SecurityAlert.objects.filter(code__startswith="ops.agent_silent", acknowledged_at__isnull=True).exists()
    # the site comes back: alerts close themselves
    _report(secret, router, dish=dish)
    operations.watch()
    assert not SecurityAlert.objects.filter(code=f"ops.router_offline.{router.pk}", acknowledged_at__isnull=True).exists()
    assert not SecurityAlert.objects.filter(code__startswith="ops.agent_silent", acknowledged_at__isnull=True).exists()


def test_stale_report_is_never_used_for_decisions(seeded):
    node, router, dish, secret = _site()
    _report(secret, router, ppp=["stranger"])
    Router.objects.filter(pk=router.pk).update(agent_reported_at=timezone.now() - timedelta(minutes=20))
    router.refresh_from_db()
    with pytest.raises(Exception):
        mikrotik.call(router, "active_ppp")


def test_unpaid_session_behind_starlink_is_signed_out(seeded):
    node, router, dish, secret = _site()
    _report(secret, router, ppp=["neighbour-free"])
    operations.audit_router_sessions()
    reply = _report(secret, router, ppp=["neighbour-free"])
    got = {(c["action"], c["args"][0]) for c in reply["commands"]}
    assert ("kick_active_session", "neighbour-free") in got and ("set_ppp_secret_disabled", "neighbour-free") in got
    assert SecurityAlert.objects.filter(code="ops.unknown_router_login").exists()


def test_health_board_shows_each_site(seeded):
    node, router, dish, secret = _site()
    _report(secret, router, ppp=["np-a"], dish=dish)
    board = login("noc@demo.netpilot.co.ke").get("/api/v1/network/health-board/").json()
    site = next(s for s in board["sites"] if s["id"] == node.pk)
    assert site["light"] == "green" and site["customers_online"] == 1
    assert site["routers"][0]["management"] == "agent" and site["dishes"][0]["latency_ms"] == 38
    assert site["agents"][0]["version"] == "2.0"
    assert login("customer@demo.netpilot.co.ke").get("/api/v1/network/health-board/").status_code == 403


def test_router_api_never_exposes_the_agent_report(seeded):
    node, router, dish, secret = _site()
    _report(secret, router, secrets={"np-a": {"profile": "home", "disabled": False}})
    r = login("noc@demo.netpilot.co.ke").get(f"/api/v1/network/routers/{router.pk}/").json()
    assert "agent_snapshot" not in r and r["management"] == "agent"


# ------------------------------------------------------------------ the agent program itself
def _agent_module():
    path = Path(__file__).resolve().parents[2] / "edge-agent" / "agent.py"
    spec = importlib.util.spec_from_file_location("netpilot_edge_agent", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_agent_applies_only_allowed_instructions_on_its_own_routers(monkeypatch):
    agent = _agent_module()
    calls = []

    class FakeRouter:
        def __init__(self, cfg):
            self.cfg = cfg

        def close(self):
            pass

        def set_ppp_secret_disabled(self, user, disabled):
            calls.append((self.cfg["id"], user, disabled))
            return "blocked"

    monkeypatch.setattr(agent, "Router", FakeRouter)
    monkeypatch.setenv("MIKROTIK_ROUTERS", '[{"id": 5, "host": "192.168.88.1"}]')
    res = agent.apply([
        {"id": 1, "router_id": 5, "action": "set_ppp_secret_disabled", "args": ["np-a", True]},
        {"id": 2, "router_id": 5, "action": "system_reset", "args": []},
        {"id": 3, "router_id": 9, "action": "set_ppp_secret_disabled", "args": ["np-b", True]},
    ])
    assert calls == [(5, "np-a", True)]
    assert [r["ok"] for r in res] == [True, False, False]
