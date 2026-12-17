"""Hotspot setup guard: free websites, sign-in page switched off, side doors and reset routers (every 5 minutes)."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.core.models import SecurityAlert
from apps.core.operations import audit_hotspot_setup
from apps.network import mikrotik
from apps.network.agent import _clean_snapshot
from apps.network.mikrotik import hotspot_guard_from

from .conftest import login
from .test_hotspot_reuse import _venue

pytestmark = pytest.mark.django_db


def _demo(loc, **changes):
    client = mikrotik.client_for(loc.router)
    st = client._state()
    st.update(changes)
    client._save(st)
    return client


def _alerts(code):
    return SecurityAlert.objects.filter(code=code, acknowledged_at__isnull=True)


def test_clean_router_raises_nothing(seeded):
    loc = _venue()
    _demo(loc, hotspot_enabled=True, walled_garden=[], extra_dhcp=[])
    r = audit_hotspot_setup()
    assert r == {"free_sites_removed": 0, "switched_on": 0, "side_doors": 0, "reset": 0}
    assert not SecurityAlert.objects.filter(code__startswith="ops.hotspot_").exists()


def test_free_websites_are_removed_but_netpilot_and_owner_sites_stay(seeded):
    from apps.hotspot.admin_api import _hosts

    loc = _venue()
    site, _ = _hosts()
    loc.allowed_free_sites = "kenyalaw.org"
    loc.save(update_fields=["allowed_free_sites"])
    wild = "*." + site.split(".", 1)[1] if "." in site else site
    client = _demo(loc, walled_garden=[{"host": site}, {"host": wild}, {"host": "kenyalaw.org"}, {"host": "*.youtube.com"},
                                       {"host": "facebook.com"}, {"host": "41.90.1.1"}])
    r = audit_hotspot_setup()
    assert r["free_sites_removed"] == 2
    left = {w["host"] for w in client._state()["walled_garden"]}
    assert left == {site, wild, "kenyalaw.org", "41.90.1.1"}  # an address is reported, never removed
    assert _alerts("ops.hotspot_free_sites").exists() and _alerts("ops.hotspot_free_addresses").exists()


def test_sign_in_page_switched_off_is_switched_back_on(seeded):
    loc = _venue()
    client = _demo(loc, hotspot_enabled=False)
    assert audit_hotspot_setup()["switched_on"] == 1
    assert client._state()["hotspot_enabled"] is True
    assert _alerts("ops.hotspot_off").exists()


def test_owner_pause_is_respected(seeded):
    from apps.ops.models import HotspotPause

    loc = _venue()
    HotspotPause.objects.create(router=loc.router, until=timezone.now() + timedelta(minutes=30), reason="M-Pesa down")
    client = _demo(loc, hotspot_enabled=False)
    assert audit_hotspot_setup()["switched_on"] == 0
    assert client._state()["hotspot_enabled"] is False


def test_side_door_is_reported_unless_trusted_and_never_switched_off(seeded):
    loc = _venue()
    client = _demo(loc, extra_dhcp=[{"name": "defconf", "interface": "bridge", "disabled": False}])
    assert audit_hotspot_setup()["side_doors"] == 1
    assert _alerts("ops.hotspot_side_door").exists()
    assert client._state()["extra_dhcp"][0]["disabled"] is False  # reported only
    loc.trusted_links = "bridge"
    loc.save(update_fields=["trusted_links"])
    assert audit_hotspot_setup()["side_doors"] == 0
    assert not _alerts("ops.hotspot_side_door").exists()  # the alert closes itself


def test_reset_router_is_reported(seeded):
    loc = _venue()
    _demo(loc, hotspot_wiped=True)
    assert audit_hotspot_setup()["reset"] == 1
    assert _alerts("ops.hotspot_reset").exists()


def test_only_the_owner_can_add_free_sites_or_trusted_links(seeded):
    loc = _venue()
    url = f"/api/v1/hotspot/locations/{loc.pk}/"
    ops = login("ops@demo.netpilot.co.ke")
    r = ops.patch(url, {"allowed_free_sites": "youtube.com"}, format="json")
    assert r.status_code in (400, 403), r.content
    owner = login("owner@demo.netpilot.co.ke")
    r = owner.patch(url, {"allowed_free_sites": "kenyalaw.org", "trusted_links": "ether5"}, format="json")
    assert r.status_code == 200, r.content


def test_routeros_rows_are_read_safely():
    data = {("system", "identity"): [{"name": "venue-1"}],
            ("ip", "hotspot"): [{"name": "netpilot", "interface": "bridge-hotspot", "disabled": "false"}],
            ("ip", "hotspot", "walled-garden"): [{"dst-host": "x.com", "comment": ""}, {"dst-host": "y.com", "action": "deny"},
                                                 {"dst-host": "z.com", "disabled": "true"}],
            ("ip", "dhcp-server"): [{"name": "d", "interface": "bridge", "disabled": "no"}]}

    def read(*p):
        if p not in data:
            raise RuntimeError("no such menu")
        return data[p]

    st = hotspot_guard_from(read)
    assert st["identity"] == "venue-1" and st["servers"][0]["disabled"] is False
    assert [w["host"] for w in st["walled"]] == ["x.com"]  # blocked and switched-off entries aren't free sites
    assert st["dhcp"] == [{"name": "d", "interface": "bridge", "disabled": False}]


def test_agent_report_keeps_the_guard_and_free_access_parts():
    snap = _clean_snapshot({"identity": "r", "hotspot_guard": {"identity": "r", "servers": [{"name": "a", "interface": "b",
                                                                                              "disabled": False}],
                                                                "walled": [], "dhcp": None},
                            "hotspot_free": {"bypassed": [{"mac": "AA"}], "local_users": ["bob"]}})
    assert snap["hotspot_guard"]["servers"][0]["interface"] == "b" and snap["hotspot_guard"]["dhcp"] is None
    assert snap["hotspot_free"]["local_users"] == ["bob"]
