"""Devices review: a device that went quiet isn't shown as fine, sample devices can be hidden, resolved alerts don't
linger, the right roles can restart/restore, and failed backups never push out good ones."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.network.models import AccessPoint, NetworkAlert, Router, StarlinkTerminal

from .conftest import login

pytestmark = pytest.mark.django_db


def _router(**kw):
    now = timezone.now()
    d = dict(name="Field router", host="10.9.9.1", status="online", is_managed=True, last_seen_at=now, is_demo=False)
    d.update(kw)
    return Router.objects.create(**d)


def _find(rows, name):
    return next(r for r in rows if r["name"] == name)


def test_quiet_device_is_not_shown_as_online(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    _router(name="Fresh router")
    _router(name="Quiet router", host="10.9.9.2", last_seen_at=timezone.now() - timedelta(days=3))
    _router(name="Agent router", host="10.9.9.3", management="agent", last_seen_at=None, agent_reported_at=timezone.now() - timedelta(minutes=2))
    rows = owner.get("/api/v1/ops/devices/?type=router").json()["results"]
    assert _find(rows, "Fresh router")["health"] == "online"
    q = _find(rows, "Quiet router")
    assert q["health"] == "warning" and "No report for 3 days" in q["problem"]
    a = _find(rows, "Agent router")
    assert a["health"] == "online" and a["last_seen_text"] == "2 min ago"  # agent routers use the agent's report time


def test_sample_devices_can_be_hidden(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    _router(name="My real router")
    d = owner.get("/api/v1/ops/devices/").json()
    assert d["samples"] > 0 and d["real"] >= 1 and any(r["sample"] for r in d["results"])
    h = owner.get("/api/v1/ops/devices/?samples=hide").json()
    assert h["results"] and not any(r["sample"] for r in h["results"]) and h["samples"] == d["samples"]
    assert sum(s["total"] for s in h["summary"]) == d["real"]


def test_health_board_hides_resolved_alerts_and_counts_quiet_routers(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    r = _router(name="Board router", last_seen_at=timezone.now() - timedelta(hours=5))
    NetworkAlert.objects.create(kind="router_offline", router=r, message="Board router down (old)", resolved_at=timezone.now())
    NetworkAlert.objects.create(kind="cpu", router=r, message="CPU high now")
    d = owner.get("/api/v1/network/health-board/").json()
    row = next(x for s in d["sites"] for x in s["routers"] if x["name"] == "Board router")
    assert [a["message"] for a in row["alerts"]] == ["CPU high now"]
    assert row["light"] == "amber" and "No recent report" in row["problem"]
    online_fresh = sum(1 for x in Router.objects.filter(is_managed=True, status="online")
                       if x.management != "agent" and x.last_seen_at and x.last_seen_at > timezone.now() - timedelta(minutes=10))
    assert d["totals"]["routers_online"] <= online_fresh + Router.objects.filter(management="agent").count()


def test_topology_greys_out_quiet_devices(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    r = _router(name="Topo quiet", last_seen_at=timezone.now() - timedelta(days=1))
    nodes = owner.get("/api/v1/network/topology/").json()["nodes"]
    assert next(n for n in nodes if n["id"] == f"r-{r.id}")["status"] == "unknown"


def test_access_point_total_counts_only_counted_devices(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    AccessPoint.objects.all().delete()
    rt = _router(name="AP host")
    AccessPoint.objects.create(name="Counted", vendor="mikrotik", router=rt, status="online", connected_clients=10, max_clients=60)
    AccessPoint.objects.create(name="Uncounted", vendor="", router=rt, status="online", connected_clients=21, max_clients=60)
    assert owner.get("/api/v1/network/access-points/summary/").json()["devices_connected"] == 10


def test_restart_and_restore_need_the_right_role(seeded):
    from apps.ops.models import RouterConfigBackup

    dish = StarlinkTerminal.objects.first()
    ops, noc = login("ops@demo.netpilot.co.ke"), login("noc@demo.netpilot.co.ke")
    assert ops.post(f"/api/v1/network/starlink/{dish.id}/control/", {"action": "reboot"}, format="json").status_code == 403
    assert noc.post(f"/api/v1/network/starlink/{dish.id}/control/", {"action": "bogus"}, format="json").status_code == 400  # allowed, bad action
    b = RouterConfigBackup.objects.create(router=_router(name="Restore me"), ok=True, sections=1, data={"ip/dns": []})
    assert ops.post(f"/api/v1/ops/router-backups/{b.id}/restore/", {}, format="json").status_code == 403
    assert noc.post(f"/api/v1/ops/router-backups/{b.id}/restore/", {}, format="json").status_code in (200, 400)


def test_failed_backups_never_push_out_good_ones(seeded, monkeypatch):
    from apps.network import mikrotik
    from apps.ops import services
    from apps.ops.models import RouterConfigBackup

    r = _router(name="Backup router")
    for i in range(7):
        b = RouterConfigBackup.objects.create(router=r, ok=True, sections=3, data={"x": [i]})
        RouterConfigBackup.objects.filter(pk=b.pk).update(created_at=timezone.now() - timedelta(days=i + 2))

    def boom(router, op, *a, **k):
        raise RuntimeError("router unreachable")
    monkeypatch.setattr(mikrotik, "call", boom)
    for _ in range(5):
        services.backup_router(r)
    assert RouterConfigBackup.objects.filter(router=r, ok=True).count() == 7
    assert RouterConfigBackup.objects.filter(router=r, ok=False).count() == 1
    st = next(x for x in services.backup_status() if x["router_id"] == r.id)
    assert st["state"] == "old" and "unreachable" in st["last_error"]


def test_agent_router_backup_is_collected_on_the_next_round(seeded, monkeypatch):
    from apps.network import mikrotik
    from apps.ops import services
    from apps.ops.models import RouterConfigBackup

    r = _router(name="Agent backup", management="agent", agent_reported_at=timezone.now())
    Router.objects.exclude(pk=r.pk).update(is_managed=False)
    asked = {"n": 0}

    def agent(router, op, path):
        if asked["n"] < len(services.BACKUP_SECTIONS):
            asked["n"] += 1
            raise RuntimeError("Asked the site agent for this; it arrives within a minute — open it again shortly.")
        return [{"name": path}]
    monkeypatch.setattr(mikrotik, "call", agent)
    services.backup_all()  # round 1: only asks the agent — nothing saved, nothing marked failed
    assert not RouterConfigBackup.objects.filter(router=r).exists()
    services.backup_all()  # round 2 (5 minutes later): the agent's answers are there
    assert RouterConfigBackup.objects.filter(router=r, ok=True).count() == 1
    assert services.backup_all() == 0  # already done today


def test_manual_backup_of_agent_router_says_to_try_again(seeded, monkeypatch):
    from apps.network import mikrotik

    r = _router(name="Agent manual", management="agent")
    monkeypatch.setattr(mikrotik, "call", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Asked the site agent for this; soon")))
    res = login("noc@demo.netpilot.co.ke").post("/api/v1/ops/router-backups/", {"router": r.id}, format="json")
    assert res.status_code == 202 and "again in a minute" in res.json()["detail"]
    st = login("owner@demo.netpilot.co.ke").get("/api/v1/ops/router-backups/status/").json()
    assert next(x for x in st if x["router_id"] == r.id)["state"] == "never"


def test_tr069_online_only_while_checking_in(seeded):
    from apps.ops.models import ManagedDevice

    d = ManagedDevice.objects.create(serial="ZTEGQUIET01", online=True, last_inform_at=timezone.now() - timedelta(days=2))
    f = ManagedDevice.objects.create(serial="ZTEGFRESH01", online=True, last_inform_at=timezone.now() - timedelta(minutes=3))
    rows = {x["serial"]: x for x in login("owner@demo.netpilot.co.ke").get("/api/v1/ops/acs-devices/?page_size=100").json()["results"]}
    assert rows[d.serial]["online"] is False and rows[f.serial]["online"] is True


def test_alerts_have_plain_names_and_device(seeded):
    r = _router(name="Alert router")
    NetworkAlert.objects.create(kind="cpu", router=r, message="CPU 95%")
    a = next(x for x in login("tech@demo.netpilot.co.ke").get("/api/v1/network/alerts/?open=true").json()["results"] if x["message"] == "CPU 95%")
    assert a["kind_label"] == "High CPU" and a["device"] == "Alert router"
    assert login("tech@demo.netpilot.co.ke").post(f"/api/v1/network/alerts/{a['id']}/resolve/").status_code == 403


def test_router_whose_agent_is_down_is_not_flooded_with_requests(seeded):
    from apps.network.models import RouterCommand
    from apps.ops import services
    from apps.ops.models import RouterConfigBackup

    r = _router(name="Dead agent", management="agent", agent_reported_at=None)
    Router.objects.exclude(pk=r.pk).update(is_managed=False)
    for _ in range(6):
        services.backup_all()
    assert RouterCommand.objects.filter(router=r).count() == 0
    fails = RouterConfigBackup.objects.filter(router=r, ok=False)
    assert fails.count() == 1 and "agent isn't reporting" in fails.first().error


def test_agent_reads_are_not_stacked(seeded):
    from apps.network import mikrotik
    from apps.network.models import RouterCommand

    r = _router(name="Stack test", management="agent", agent_reported_at=timezone.now())
    for _ in range(4):
        with pytest.raises(Exception):
            mikrotik.call(r, "read_path", "ip/pool")
    assert RouterCommand.objects.filter(router=r, action="read_path", key="read:ip/pool").count() == 1
