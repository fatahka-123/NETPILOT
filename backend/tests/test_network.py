"""Spec §26.B — network integration tests (demo driver + simulated RouterOS failures)."""
from unittest import mock

import pytest

from apps.core.exceptions import IntegrationError
from apps.network import provisioning
from apps.network.models import ProvisioningJob, RadiusAccount, Router


@pytest.fixture
def sub(seeded):
    from apps.subscriptions.models import Subscription

    return Subscription.objects.filter(status="active").select_related("package__internet").first()


@pytest.mark.django_db
def test_router_connectivity_and_poll(seeded, as_user):
    noc = as_user("noc")
    r = Router.objects.first()
    assert noc.post(f"/api/v1/network/routers/{r.id}/test_connection/").json()["ok"] is True
    res = noc.post(f"/api/v1/network/routers/{r.id}/poll/").json()
    assert res["status"] == "online" and res["simulated"] is True


@pytest.mark.django_db
def test_provision_profile_suspend_reactivate(sub):
    job = provisioning.provision(sub)
    assert job.status == "simulated"
    acct = RadiusAccount.objects.get(username=sub.pppoe.username)
    assert acct.attributes["Mikrotik-Rate-Limit"] == sub.package.internet.rate_limit()
    provisioning.suspend(sub)
    acct.refresh_from_db()
    assert acct.is_enabled is False
    provisioning.restore(sub)
    acct.refresh_from_db()
    assert acct.is_enabled is True


@pytest.mark.django_db
def test_bandwidth_enforcement_fup_profile(sub):
    provisioning.provision(sub)
    provisioning.change_profile(sub, fup=True)
    acct = RadiusAccount.objects.get(username=sub.pppoe.username)
    assert acct.attributes["Mikrotik-Rate-Limit"] == sub.package.internet.rate_limit(fup=True) or not sub.package.internet.fup_download_mbps


@pytest.mark.django_db
def test_failed_router_communication_rolls_back(sub):
    Router.objects.update(provisioning_method="api")
    sub.pppoe.delete() if hasattr(sub, "pppoe") else None
    sub.refresh_from_db()
    calls = []

    def flaky(router, method, *a, **kw):
        calls.append(method)
        if method == "upsert_ppp_secret":
            raise IntegrationError("router unreachable", kind="mikrotik")
        return {"ok": True}

    with mock.patch("apps.network.mikrotik.call", side_effect=flaky):
        with pytest.raises(IntegrationError):
            provisioning.provision(sub)
    job = ProvisioningJob.objects.filter(subscription=sub).latest("created_at")
    assert job.status in ("failed", "rolled_back")
    assert "upsert_ppp_secret" in calls


@pytest.mark.django_db
def test_suspend_keeps_login_blocked_when_kick_fails(sub):
    """Cutting a customer off is never undone: if the live session can't be kicked, the login stays blocked and the
    suspension is retried (subscriptions.enforce_cutoffs)."""
    Router.objects.update(provisioning_method="api")
    calls = []

    def flaky(router, method, *a, **kw):
        calls.append((method, a))
        if method == "kick_active_session":
            raise IntegrationError("lost connection", kind="mikrotik")
        return {"ok": True}

    provisioning.provision(sub) if not hasattr(sub, "pppoe") else None
    with mock.patch("apps.network.mikrotik.call", side_effect=flaky):
        with pytest.raises(IntegrationError):
            provisioning.suspend(sub)
    disables = [a for m, a in calls if m == "set_ppp_secret_disabled"]
    assert len(disables) == 1 and disables[0][1] is True  # blocked once, not re-enabled
    assert ProvisioningJob.objects.filter(subscription=sub, action="suspend").latest("created_at").status == "failed"
    sub.pppoe.refresh_from_db()
    assert sub.pppoe.is_enabled  # still marked connected so the cut-off is retried


@pytest.mark.django_db
def test_rollback_executes_undo_on_later_failure(sub):
    """Other jobs still roll back: a provisioning that fails part-way removes what it created."""
    Router.objects.update(provisioning_method="api")
    if hasattr(sub, "pppoe"):
        sub.pppoe.delete()
        sub.refresh_from_db()
    calls = []

    def flaky(router, method, *a, **kw):
        calls.append(method)
        if method not in ("upsert_ppp_secret", "remove_ppp_secret", "ensure_ppp_profile"):
            raise IntegrationError("lost connection", kind="mikrotik")
        return {"ok": True}

    with mock.patch("apps.network.mikrotik.call", side_effect=flaky):
        with pytest.raises(IntegrationError):
            provisioning.provision(sub)
    assert "remove_ppp_secret" in calls  # created, then undone
    assert ProvisioningJob.objects.filter(subscription=sub, action="provision").latest("created_at").status == "rolled_back"


@pytest.mark.django_db
def test_router_disconnection_raises_alert_and_incident(seeded):
    from apps.network.models import NetworkAlert, NetworkIncident
    from apps.network.monitoring import poll_router

    r = Router.objects.get(name="SYK-DIST-RB5009")
    Router.objects.filter(pk=r.pk).update(status="online")
    r.refresh_from_db()
    with mock.patch("apps.network.mikrotik.client_for", side_effect=IntegrationError("timeout", kind="mikrotik")):
        poll_router(r)
    assert NetworkAlert.objects.filter(router=r, kind="router_offline", resolved_at__isnull=True).exists()
    assert NetworkIncident.objects.filter(affected_routers=r).exists()


@pytest.mark.django_db
def test_disruptive_config_change_needs_second_approver(seeded, as_user):
    noc = as_user("noc")
    r = Router.objects.first()
    res = noc.post("/api/v1/network/config-changes/", {"router": r.id, "change_type": "ensure_ppp_profile", "description": "new profile",
                                                       "payload": {"name": "np-test", "rate_limit": "5M/10M"}, "is_disruptive": True}, format="json")
    assert res.status_code == 201, res.content
    cid = res.json()["id"]
    assert noc.post(f"/api/v1/network/config-changes/{cid}/approve/").status_code == 400
    owner = as_user("owner")
    assert owner.post(f"/api/v1/network/config-changes/{cid}/approve/").status_code == 200
    assert noc.post(f"/api/v1/network/config-changes/{cid}/apply/").json()["status"] == "applied"


@pytest.mark.django_db
def test_diagnostics_and_topology(sub, as_user):
    c = as_user("customer")
    s = sub.customer.user.email == "customer@demo.netpilot.co.ke" and sub or sub
    r = c.post(f"/api/v1/subscriptions/subscriptions/{c.get('/api/v1/subscriptions/subscriptions/').json()['results'][0]['id']}/diagnose/")
    assert r.status_code == 200 and r.json()["checks"]
    assert as_user("noc").get("/api/v1/network/topology/").json()["nodes"]
