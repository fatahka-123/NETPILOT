"""Deleting a router: owner / super admin only, the name must be typed, never while customers, hotspot venues or
OLTs depend on it, and it's recorded in the audit log."""
import pytest

from apps.core.models import AuditLog
from apps.network.models import Router
from apps.subscriptions.models import Subscription

from .conftest import login

pytestmark = pytest.mark.django_db


def _spare(name="Spare hAP"):
    return Router.objects.create(name=name, host="192.168.88.9", role="access")


def test_network_admin_and_ops_cannot_delete(seeded):
    r = _spare()
    for who in ("noc", "ops"):
        c = login(f"{who}@demo.netpilot.co.ke")
        assert c.get(f"/api/v1/network/routers/{r.pk}/delete-check/").status_code == 403
        assert c.delete(f"/api/v1/network/routers/{r.pk}/", {"confirm_name": r.name}, format="json").status_code == 403
    assert Router.objects.filter(pk=r.pk).exists()


def test_owner_must_type_the_name(seeded):
    r = _spare()
    c = login("owner@demo.netpilot.co.ke")
    res = c.delete(f"/api/v1/network/routers/{r.pk}/", {"confirm_name": "spare"}, format="json")
    assert res.status_code == 400 and Router.objects.filter(pk=r.pk).exists()


def test_owner_deletes_an_unused_router_and_it_is_audited(seeded):
    r = _spare()
    c = login("owner@demo.netpilot.co.ke")
    check = c.get(f"/api/v1/network/routers/{r.pk}/delete-check/").json()
    assert check["can_delete"] and check["blockers"] == []
    assert c.delete(f"/api/v1/network/routers/{r.pk}/", {"confirm_name": r.name}, format="json").status_code == 204
    assert not Router.objects.filter(pk=r.pk).exists()
    assert AuditLog.objects.filter(action="router.deleted").exists()


def test_router_with_customers_is_refused(seeded):
    r = _spare("Busy router")
    sub = Subscription.objects.exclude(status="cancelled").first()
    sub.router = r
    sub.save(update_fields=["router"])
    c = login("owner@demo.netpilot.co.ke")
    check = c.get(f"/api/v1/network/routers/{r.pk}/delete-check/").json()
    assert not check["can_delete"] and check["blockers"][0]["kind"] == "customers"
    res = c.delete(f"/api/v1/network/routers/{r.pk}/", {"confirm_name": r.name}, format="json")
    assert res.status_code == 409 and "Move them to another router" in res.json()["detail"]
    assert Router.objects.filter(pk=r.pk).exists()
    sub.refresh_from_db()
    assert sub.router_id == r.pk
