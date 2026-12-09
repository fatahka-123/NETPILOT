"""Access points: watched before the brand is chosen (through the router), richer once it is (MikroTik/UniFi/Omada),
alerts that close themselves, restart, and routers behind Starlink (site agent pings them)."""
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import SecurityAlert
from apps.network import ap_monitor, mikrotik
from apps.network.models import AccessPoint, APController, Router

from .conftest import login
from .test_edge_agent import INGEST, _site

pytestmark = pytest.mark.django_db


def _router():
    return Router.objects.filter(management="direct").exclude(role="hotspot").first() or Router.objects.first()


def _ap(**kw):
    defaults = {"name": "Food court AP", "router": _router(), "ip_address": "192.168.88.20", "mac_address": "24:5A:4C:11:22:33",
                "max_clients": 40}
    defaults.update(kw)
    return AccessPoint.objects.create(**defaults)


def test_brand_not_chosen_yet_is_still_watched_through_its_router(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    r = owner.post("/api/v1/network/access-points/", {"name": "Lobby AP", "router": _router().pk, "ip_address": "192.168.88.21",
                                                       "vendor": "", "purpose": "hotspot", "status": "online",
                                                       "connected_clients": 99}, format="json")
    assert r.status_code == 201, r.content
    assert r.json()["status"] == "unknown" and r.json()["connected_clients"] == 0  # readings can't be typed in
    assert r.json()["vendor_label"] == "Not chosen yet"
    no_ip = _ap(name="No address yet", ip_address=None)
    ap_monitor.poll_all()
    ap = AccessPoint.objects.get(pk=r.json()["id"])
    assert ap.status == "online" and ap.checked_via == "router" and ap.ping_ms is not None and ap.last_seen_at
    no_ip.refresh_from_db()
    assert no_ip.status == "unknown" and "IP address" in no_ip.last_error
    s = owner.get("/api/v1/network/access-points/summary/").json()
    assert s["online"] >= 1 and s["brand_not_chosen"] >= 1


def test_mikrotik_access_point_counts_its_wifi_users(seeded):
    ap = _ap(vendor="mikrotik", radio_name="cap-0")
    ap_monitor.poll_all()
    ap.refresh_from_db()
    expected = sum(1 for w in mikrotik.client_for(ap.router).wifi_clients() if "cap-0" in w["interface"])
    assert ap.status == "online" and abs(ap.connected_clients - expected) <= 2


def test_down_access_point_alerts_with_who_is_affected_and_closes_when_back(seeded, monkeypatch):
    ap = _ap()
    from apps.customers.models import ServiceLocation
    from apps.subscriptions.models import Subscription

    sub = Subscription.objects.filter(status="active", package__category="internet").first()
    loc = ServiceLocation.objects.create(customer=sub.customer, address_line="Plot 12", access_point=ap)
    Subscription.objects.filter(pk=sub.pk).update(location=loc)
    monkeypatch.setattr(mikrotik.DemoRouterClient, "ping", lambda self, a, count=4: {"sent": count, "received": 0, "avg_ms": None})
    ap_monitor.poll_all()
    ap.refresh_from_db()
    assert ap.status == "offline" and ap.offline_since and ap.connected_clients == 0
    assert not SecurityAlert.objects.filter(code="ops.access_points_down").exists()  # not for a blip
    AccessPoint.objects.filter(pk=ap.pk).update(offline_since=timezone.now() - timedelta(minutes=8))
    ap_monitor.poll_all()
    alert = SecurityAlert.objects.get(code="ops.access_points_down", acknowledged_at__isnull=True)
    assert "Food court AP" in alert.detail and "home customer" in alert.detail
    monkeypatch.undo()
    ap_monitor.poll_all()
    ap.refresh_from_db()
    assert ap.status == "online" and ap.offline_since is None
    assert not SecurityAlert.objects.filter(code="ops.access_points_down", acknowledged_at__isnull=True).exists()


def test_nearly_full_access_point_warns(seeded):
    ap = _ap(vendor="mikrotik", radio_name="cap", max_clients=2)
    ap_monitor.poll_all()
    ap.refresh_from_db()
    assert ap.connected_clients >= 2
    assert SecurityAlert.objects.filter(code="ops.access_points_full", acknowledged_at__isnull=True).exists()


class FakeResp:
    def __init__(self, status=200, data=None, headers=None):
        self.status_code, self._data, self.headers = status, data or {}, headers or {}

    def json(self):
        return self._data


def test_unifi_controller_gives_status_users_firmware_and_restarts(seeded, monkeypatch):
    import requests

    calls = []

    def post(self, url, json=None, params=None, timeout=None, **kw):
        calls.append(("POST", url, json))
        if url.endswith("/api/auth/login"):
            return FakeResp(200, headers={"X-CSRF-Token": "t"})
        return FakeResp(200, {"meta": {"rc": "ok"}})

    def get(self, url, timeout=None, **kw):
        calls.append(("GET", url))
        return FakeResp(200, {"data": [{"mac": "24:5a:4c:11:22:33", "state": 1, "num_sta": 17, "uptime": 7200, "version": "6.6.77"}]})

    monkeypatch.setattr(requests.Session, "post", post)
    monkeypatch.setattr(requests.Session, "get", get)
    owner = login("owner@demo.netpilot.co.ke")
    c = owner.post("/api/v1/network/ap-controllers/", {"name": "Office UniFi", "vendor": "unifi", "url": "https://10.0.0.5:8443",
                                                        "site": "default", "username": "netpilot", "password": "s3cret"},
                   format="json")
    assert c.status_code == 201 and "password" not in c.json() and c.json()["has_password"]
    ctrl = APController.objects.get(pk=c.json()["id"])
    assert ctrl._password != "s3cret" and ctrl.password == "s3cret"  # stored encrypted
    assert owner.post(f"/api/v1/network/ap-controllers/{ctrl.pk}/test/").json()["devices"] == 1
    ap = _ap(vendor="unifi", controller=ctrl)
    ap_monitor.poll_all()
    ap.refresh_from_db()
    assert ap.status == "online" and ap.connected_clients == 17 and ap.firmware == "6.6.77" and ap.checked_via == "controller"
    assert any("/proxy/network/api/s/default/stat/device" in c[1] for c in calls if c[0] == "GET")
    r = owner.post(f"/api/v1/network/access-points/{ap.pk}/restart/")
    assert r.status_code == 200 and r.json()["how"] == "controller"
    assert any(c[0] == "POST" and c[1].endswith("/cmd/devmgr") and c[2]["cmd"] == "restart" for c in calls)
    # a UniFi controller can't be attached to an Omada access point
    other = owner.post("/api/v1/network/access-points/", {"name": "x", "vendor": "omada", "controller": ctrl.pk}, format="json")
    assert other.status_code == 400


def test_unreachable_controller_falls_back_to_the_router(seeded, monkeypatch):
    import requests

    def boom(self, *a, **k):
        raise requests.ConnectionError("no route")

    monkeypatch.setattr(requests.Session, "post", boom)
    ctrl = APController(name="Down", vendor="unifi", url="https://10.9.9.9", username="u")
    ctrl.password = "p"
    ctrl.save()
    ap = _ap(vendor="unifi", controller=ctrl)
    ap_monitor.poll_all()
    ap.refresh_from_db()
    ctrl.refresh_from_db()
    assert ap.status == "online" and ap.checked_via == "router" and "no route" in ctrl.last_error


def test_restart_by_poe_port_and_who_may_restart(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    ap = _ap()
    r = owner.post(f"/api/v1/network/access-points/{ap.pk}/restart/")
    assert r.status_code == 400 and "PoE port" in r.content.decode()
    AccessPoint.objects.filter(pk=ap.pk).update(router_port="ether5")
    r = owner.post(f"/api/v1/network/access-points/{ap.pk}/restart/")
    assert r.status_code == 200 and r.json()["how"] == "poe" and "ether5" in r.json()["detail"]
    assert login("finance@demo.netpilot.co.ke").post(f"/api/v1/network/access-points/{ap.pk}/restart/").status_code in (403, 404)
    assert login("customer@demo.netpilot.co.ke").get("/api/v1/network/access-points/").status_code in (403, 200)


def test_site_behind_starlink_agent_pings_access_points_it_is_told_to_watch(seeded):
    node, router, dish, secret = _site()
    ap = _ap(router=router, ip_address="192.168.88.30", vendor="")
    body = {"heartbeat": {"version": "2.1"}, "routers": [{"router_id": router.pk, "ok": True, "identity": "ktg"}]}
    reply = APIClient().post(INGEST, body, format="json", HTTP_AUTHORIZATION=f"Agent {secret}").json()
    assert reply["watch"] == {str(router.pk): ["192.168.88.30"]}
    ap_monitor.poll_all()
    ap.refresh_from_db()
    assert ap.status == "unknown"  # agent hasn't pinged it yet — never called down without evidence
    body["routers"][0]["pings"] = {"192.168.88.30": {"sent": 2, "received": 2, "avg_ms": 3.5, "loss_percent": 0}}
    body["routers"][0]["wifi_clients"] = [{"interface": "cap-lobby", "mac": "AA"}]
    APIClient().post(INGEST, body, format="json", HTTP_AUTHORIZATION=f"Agent {secret}")
    ap_monitor.poll_all()
    ap.refresh_from_db()
    assert ap.status == "online" and ap.ping_ms == 3.5
    # restart through the agent is queued for it
    AccessPoint.objects.filter(pk=ap.pk).update(router_port="ether4")
    ap.refresh_from_db()
    ap_monitor.restart(ap, None)
    from apps.network.models import RouterCommand

    assert RouterCommand.objects.filter(router=router, action="poe_cycle", args=["ether4"]).exists()


def test_edge_agent_knows_how_to_power_cycle():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("edge_agent", Path(__file__).resolve().parents[2] / "edge-agent" / "agent.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert "poe_cycle" in mod.ALLOWED and hasattr(mod.Router, "poe_cycle") and hasattr(mod.Router, "_pings")
