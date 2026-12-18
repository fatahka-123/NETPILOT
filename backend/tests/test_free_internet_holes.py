"""Holes found in the whole-system check: an ended or cancelled TV/device pass must never stay on the router."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.core import operations
from apps.hotspot.models import HotspotLocation
from apps.network import mikrotik
from apps.ops import services
from apps.ops.models import DeviceBinding

pytestmark = pytest.mark.django_db


def _pass(**kw):
    loc = HotspotLocation.objects.exclude(router=None).first()
    if loc is None:
        pytest.skip("no venue router in demo data")
    return DeviceBinding.objects.create(location=loc, mac_address="AA:BB:CC:00:00:01", product=loc.packages.first(),
                                        status="active", starts_at=timezone.now(), expires_at=timezone.now() + timedelta(days=1),
                                        on_router=True, **kw)


def test_cancelled_pass_is_removed_later_when_router_was_unreachable(seeded, monkeypatch):
    b = _pass()
    real = mikrotik.call
    monkeypatch.setattr(mikrotik, "call", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("router offline")))
    services.remove_binding(b, None)
    b.refresh_from_db()
    assert b.status == "removed" and b.on_router  # not confirmed off the router yet
    removed = []
    monkeypatch.setattr(mikrotik, "call", lambda r, m, *a, **k: removed.append((m, a)) or real(r, m, *a, **k))
    services.sync_bindings()
    b.refresh_from_db()
    assert not b.on_router and ("remove_ip_binding", ("AA:BB:CC:00:00:01",)) in removed


def test_leftover_netpilot_pass_on_router_is_taken_off(seeded, monkeypatch):
    b = _pass()
    b.status, b.on_router = "expired", False
    b.save()
    calls = []
    real = mikrotik.call

    def fake(router, method, *a, **k):
        if method == "hotspot_free_access":
            return {"bypassed": [{"mac": "AA:BB:CC:00:00:01", "comment": f"NetPilot device pass {b.pk}"},
                                 {"mac": "AA:BB:CC:00:00:99", "comment": "venue till"}], "local_users": []}
        if method == "active_hotspot":
            return []
        calls.append((method, a))
        return real(router, method, *a, **k)

    monkeypatch.setattr(mikrotik, "call", fake)
    out = operations.audit_hotspot_routers()
    assert ("remove_ip_binding", ("AA:BB:CC:00:00:01",)) in calls
    assert ("remove_ip_binding", ("AA:BB:CC:00:00:99",)) not in calls  # someone else's device: flagged, not removed
    assert out["bypassed"] >= 1
