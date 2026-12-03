"""Home/business plans: customers are taken off the network when their plan ends — and stay off, with retries."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.network import mikrotik, radius
from apps.subscriptions import services
from apps.subscriptions.models import Subscription

pytestmark = pytest.mark.django_db


@pytest.fixture
def net(monkeypatch):
    state = {"kick_fails": False, "enabled": {}, "kicked": []}

    def set_enabled(username, enabled):
        state["enabled"][username] = enabled

    def call(router, method, *args, **kwargs):
        if method == "kick_active_session":
            if state["kick_fails"]:
                raise ConnectionError("router API unreachable")
            state["kicked"].append(args[0])
            return {"kicked": True}
        if method == "set_ppp_secret_disabled":
            state["enabled"][args[0]] = not args[1]
        return {}

    monkeypatch.setattr(radius, "set_enabled", set_enabled)
    monkeypatch.setattr(mikrotik, "call", call)
    return state


def _ending_sub(method):
    sub = Subscription.objects.filter(status="active", pppoe__isnull=False).select_related("pppoe__router").first()
    assert sub, "demo data needs an active connection"
    acct = sub.pppoe
    acct.is_enabled = True
    acct.save(update_fields=["is_enabled"])
    acct.router.provisioning_method = method
    acct.router.save(update_fields=["provisioning_method"])
    Subscription.objects.filter(pk=sub.pk).update(expires_at=timezone.now() - timedelta(minutes=1), auto_renew=False)
    return Subscription.objects.get(pk=sub.pk), acct.username


@pytest.mark.parametrize("method", ["radius", "api"])
def test_plan_end_blocks_login_and_disconnects(seeded, net, monkeypatch, method):
    sub, user = _ending_sub(method)
    monkeypatch.setattr(services, "grace_hours", lambda sub: 0)
    services.process_expirations()
    sub.refresh_from_db()
    assert sub.status == "expired"
    assert net["enabled"][user] is False and user in net["kicked"]
    assert sub.pppoe.is_enabled is False


def test_failed_disconnect_keeps_login_blocked_and_is_retried(seeded, net, monkeypatch):
    sub, user = _ending_sub("radius")
    monkeypatch.setattr(services, "grace_hours", lambda sub: 0)
    net["kick_fails"] = True
    services.process_expirations()
    sub.refresh_from_db()
    assert sub.status == "expired"
    assert net["enabled"][user] is False  # not rolled back: they can't log in again
    assert sub.pppoe.is_enabled is True  # still marked as connected, so it's retried
    net["kick_fails"] = False
    services.enforce_cutoffs()
    sub.pppoe.refresh_from_db()
    assert user in net["kicked"] and sub.pppoe.is_enabled is False
    assert services.enforce_cutoffs() == 0  # nothing left to do


def test_only_ended_plans_are_cut_off(seeded, net):
    active = set(Subscription.objects.filter(status__in=["active", "grace"], pppoe__is_enabled=True)
                 .values_list("pppoe__username", flat=True))
    ended = set(Subscription.objects.filter(status__in=["expired", "suspended", "cancelled"], pppoe__is_enabled=True)
                .values_list("pppoe__username", flat=True))
    services.enforce_cutoffs()
    assert set(net["kicked"]) == ended  # ended plans still online are taken off…
    assert not active & set(net["kicked"])  # …paying customers are untouched
    assert Subscription.objects.filter(status__in=["active", "grace"], pppoe__is_enabled=True).count() == len(active)
