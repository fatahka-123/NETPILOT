"""Packages/Plans review: FUP must fall back to a slower plan of the same kind."""
import pytest

from apps.catalog.models import Product
from apps.ops.models import FupProfile

from .conftest import login

pytestmark = pytest.mark.django_db


def _plan(name, kind):
    qs = Product.objects.filter(internet__isnull=False)
    qs = qs.filter(category="hotspot") if kind == "hotspot" else qs.filter(category="internet", internet__service_type=kind)
    return qs.get(name=name) if name else qs


def test_fup_switch_must_be_slower_and_same_kind(seeded):
    owner = login("owner@demo.netpilot.co.ke")
    pppoe = list(_plan(None, "pppoe").order_by("-internet__download_mbps"))
    fast, slow = pppoe[0], pppoe[-1]
    hotspot = _plan(None, "hotspot").first()
    p = owner.post("/api/v1/ops/fup-profiles/", {"name": "Test FUP", "limit_value": 5, "unit": "GB", "period": "day",
                                                  "service_type": "pppoe", "switch_plan": fast.id, "is_active": True}, format="json")
    assert p.status_code == 201
    pid = p.json()["id"]
    r = owner.post("/api/v1/catalog/plans/fup/", {"profile": pid, "plans": [slow.id]}, format="json")
    assert r.status_code == 400 and "must be slower" in str(r.json())
    r = owner.post("/api/v1/catalog/plans/fup/", {"profile": pid, "plans": [hotspot.id]}, format="json")
    assert r.status_code == 400 and "hotspot plan" in str(r.json())
    owner.patch(f"/api/v1/ops/fup-profiles/{pid}/", {"switch_plan": slow.id}, format="json")
    assert owner.post("/api/v1/catalog/plans/fup/", {"profile": pid, "plans": [fast.id]}, format="json").status_code == 200
    # now it has a plan under it: switching to something faster is refused
    r = owner.patch(f"/api/v1/ops/fup-profiles/{pid}/", {"switch_plan": fast.id}, format="json")
    assert r.status_code == 400
    # switch plan of another kind than the profile's service type is refused
    r = owner.post("/api/v1/ops/fup-profiles/", {"name": "Bad", "limit_value": 1, "unit": "GB", "period": "day",
                                                  "service_type": "hotspot", "switch_plan": slow.id}, format="json")
    assert r.status_code == 400 and not FupProfile.objects.filter(name="Bad").exists()
