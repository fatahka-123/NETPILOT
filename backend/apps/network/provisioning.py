"""
Subscriber provisioning: the only place that changes subscriber access on the network.

Every operation runs as a ProvisioningJob with recorded steps. Multi-step operations
roll back completed steps if a later step fails, so RADIUS and the router never
disagree silently.
"""
import logging

from django.db import transaction
from django.utils import timezone

from apps.core.audit import audit
from apps.core.exceptions import IntegrationError
from apps.core.integrations import integration_mode

from . import mikrotik, radius
from .models import PPPoEAccount, ProvisioningJob, Router

logger = logging.getLogger("netpilot.provisioning")


def _pick_router(subscription):
    if subscription.router_id:
        return subscription.router
    loc = subscription.customer.primary_location
    if loc and loc.access_point and loc.access_point.router:
        return loc.access_point.router
    plan_router = getattr(getattr(subscription.package, "internet", None), "router", None)
    if plan_router is not None and plan_router.is_managed:
        return plan_router  # the plan was set up on this router (Packages/Plans → Router Name)
    return Router.objects.filter(role="core", is_managed=True).first() or Router.objects.filter(is_managed=True).first()


def _ensure_account(subscription, router):
    acct = getattr(subscription, "pppoe", None)
    if acct is None:
        acct = PPPoEAccount(subscription=subscription, router=router,
                            username=f"{subscription.customer.account_number.lower()}-{subscription.pk}",
                            profile=subscription.package.internet.profile_name)
        acct.password = PPPoEAccount.generate_password()
        acct.save()
    return acct


class _Job:
    def __init__(self, subscription, action):
        self.job = ProvisioningJob.objects.create(subscription=subscription, action=action, status="running", attempts=1)
        self.undo = []
        self.simulated = False

    def step(self, name, fn, undo=None):
        result = fn()
        if isinstance(result, dict) and result.get("simulated"):
            self.simulated = True
        self.job.steps.append({"step": name, "ok": True, "result": _short(result), "at": timezone.now().isoformat()})
        if undo:
            self.undo.append((name, undo))
        return result

    def fail(self, exc):
        self.job.steps.append({"step": "error", "ok": False, "error": str(exc)})
        rolled = False
        for name, undo in reversed(self.undo):
            try:
                undo()
                self.job.steps.append({"step": f"rollback:{name}", "ok": True})
                rolled = True
            except Exception as rb_exc:  # noqa: BLE001
                self.job.steps.append({"step": f"rollback:{name}", "ok": False, "error": str(rb_exc)})
        self.job.status = "rolled_back" if rolled else "failed"
        self.job.error = str(exc)
        self.job.finished_at = timezone.now()
        self.job.save()

    def done(self):
        demo = self.simulated or integration_mode("mikrotik") == "demo"
        self.job.status = "simulated" if demo else "succeeded"
        self.job.finished_at = timezone.now()
        self.job.save()
        return self.job


def _short(r):
    if isinstance(r, dict):
        return {k: str(v)[:80] for k, v in r.items()}
    return str(r)[:120]


def _profile_name(pkg, fup):
    """Router-managed speed profiles are shared by everyone on a package, so a fair-usage slowdown uses its own
    profile ("<package>-fup") instead of rewriting the shared one (which would slow down every customer)."""
    return f"{pkg.profile_name}-fup" if fup else pkg.profile_name


def access_until(subscription):
    """The last moment this plan may be online: the paid time plus any grace hours. RADIUS enforces it on its own."""
    if not subscription.expires_at:
        return None
    if subscription.status == "grace" and subscription.grace_until:
        return subscription.grace_until
    from apps.subscriptions.services import grace_hours

    from datetime import timedelta

    return subscription.expires_at + timedelta(hours=grace_hours(subscription) or 0)


def _pool(subscription, pkg):
    """The router address pool this customer's connection draws from: the plan's Active IP Pool (a static customer
    with a fixed address doesn't need one)."""
    plan = getattr(subscription.package, "internet", None)
    return (getattr(plan, "active_pool", "") or getattr(pkg, "active_pool", "") or "") or None


def _radius_write(subscription, acct, pkg, fup, enabled):
    return radius.upsert_user(acct.username, acct.password, pkg.profile_name, pkg.rate_limit(fup=fup), enabled=enabled,
                              static_ip=acct.remote_address, access_until=access_until(subscription),
                              pool=None if acct.remote_address else _pool(subscription, pkg))


def _admin_off(subscription):
    """An admin switched this customer's router off: keep the login blocked whatever payments/renewals say."""
    from .cpe import switched_off

    return switched_off(subscription)


def provision(subscription):
    """Create/refresh the subscriber on RADIUS and/or router and enable access (unless an admin switched it off)."""
    pkg = subscription.package.internet
    allow = not _admin_off(subscription)
    router = _pick_router(subscription)
    if router is None:
        raise IntegrationError("No managed router available to provision this subscriber", kind="mikrotik", retryable=False)
    acct = _ensure_account(subscription, router)
    job = _Job(subscription, "provision")
    from apps.ops.fup import speed_package

    pkg, fup = speed_package(subscription)  # the customer's own fair-usage rule can switch them to a slower plan
    try:
        if router.provisioning_method == "radius":
            existed = radius.RadiusAccount.objects.filter(username=acct.username).exists()
            job.step("radius.upsert", lambda: {"status": _radius_write(subscription, acct, pkg, fup, allow).sync_status,
                                               "simulated": integration_mode("freeradius") == "demo"},
                undo=None if existed else (lambda: radius.delete_user(acct.username)))
        else:
            job.step("router.ensure_profile", lambda: mikrotik.call(router, "ensure_ppp_profile", _profile_name(pkg, fup), pkg.rate_limit(fup=fup),
                                                                     None, _pool(subscription, pkg)))
            job.step("router.upsert_secret", lambda: mikrotik.call(router, "upsert_ppp_secret", acct.username, acct.password,
                                                                    _profile_name(pkg, fup), acct.remote_address, not allow,
                                                                    f"NetPilot {subscription.customer.account_number}"),
                     undo=lambda: mikrotik.call(router, "remove_ppp_secret", acct.username))

            def verify():
                # Read back what the router now holds: the subscriber exists, is enabled and has the paid profile.
                row = mikrotik.call(router, "get_ppp_secret", acct.username)
                if not row or bool(row.get("disabled")) == allow or row.get("profile") != _profile_name(pkg, fup):
                    raise IntegrationError(f"Router did not confirm the change for {acct.username}: {row}", kind="mikrotik")
                return {"verified": True, **({"simulated": True} if row.get("simulated") else {})}

            job.step("router.verify", verify)
    except Exception as exc:
        job.fail(exc)
        acct.sync_status, acct.last_sync_error = "failed", str(exc)[:255]
        acct.save(update_fields=["sync_status", "last_sync_error"])
        raise
    finished = job.done()
    acct.router = router
    acct.is_enabled = allow
    acct.profile = pkg.profile_name if router.provisioning_method == "radius" else _profile_name(pkg, fup)
    acct.sync_status = "demo" if finished.status == "simulated" else "synced"
    acct.applied_rate = pkg.rate_limit(fup=fup)
    acct.last_synced_at = timezone.now()
    acct.last_sync_error = ""
    acct.save()
    audit("network.provision", category="network", target=subscription, metadata={"job": finished.pk, "status": finished.status})
    return finished


def set_access(subscription, enabled: bool, action):
    if enabled and _admin_off(subscription):
        enabled = False  # the admin switch wins over payments and renewals
    acct = getattr(subscription, "pppoe", None)
    if acct is None:
        if enabled:
            return provision(subscription)
        return None
    router = acct.router or _pick_router(subscription)
    job = _Job(subscription, action)
    try:
        # Blocking access is never rolled back: if the live session can't be kicked yet, the login stays blocked and
        # the account stays marked enabled here, so subscriptions.enforce_cutoffs retries the whole suspension.
        if router.provisioning_method == "radius" and enabled:
            # Write the whole login (password, speed, paid-until), not just "allowed": after a router moved to
            # RADIUS, or a RADIUS database rebuild, a bare switch-on would leave a paying customer unable to log in.
            from apps.ops.fup import speed_package

            pkg, sfup = speed_package(subscription)
            job.step("radius.upsert", lambda: {"status": _radius_write(subscription, acct, pkg, sfup, True).sync_status,
                                               "simulated": integration_mode("freeradius") == "demo"},
                     undo=lambda: radius.set_enabled(acct.username, False))
        elif router.provisioning_method == "radius":
            job.step("radius.set_enabled", lambda: (radius.set_enabled(acct.username, enabled) or
                                                    {"enabled": enabled, "simulated": integration_mode("freeradius") == "demo"}))
        else:
            job.step("router.set_disabled", lambda: mikrotik.call(router, "set_ppp_secret_disabled", acct.username, not enabled),
                     undo=(lambda: mikrotik.call(router, "set_ppp_secret_disabled", acct.username, enabled)) if enabled else None)
        if not enabled:
            # Disconnect the live session so the suspension takes effect immediately.
            job.step("router.kick_session", lambda: mikrotik.call(router, "kick_active_session", acct.username))
    except Exception as exc:
        job.fail(exc)
        raise
    finished = job.done()
    acct.is_enabled = enabled
    acct.last_synced_at = timezone.now()
    acct.save(update_fields=["is_enabled", "last_synced_at"])
    audit(f"network.{action}", category="network", target=subscription, metadata={"job": finished.pk, "status": finished.status})
    return finished


def refresh_paid_time(subscription):
    """After a renewal of a running plan: tell RADIUS the new paid-until time (no reconnect needed).

    Routers managed directly (API) don't hold an end time, so there is nothing to send."""
    acct = getattr(subscription, "pppoe", None)
    if acct is None:
        return provision(subscription)
    router = acct.router or _pick_router(subscription)
    if router is None or router.provisioning_method != "radius":
        return None
    from apps.ops.fup import speed_package

    pkg, sfup = speed_package(subscription)
    _radius_write(subscription, acct, pkg, sfup, acct.is_enabled)
    return {"paid_until": str(access_until(subscription))}


def radius_paid_time_stale(subscription):
    """True when RADIUS holds a different paid-until time than the plan (renewal while RADIUS was unreachable)."""
    acct = getattr(subscription, "pppoe", None)
    want = access_until(subscription)
    if acct is None or want is None:
        return False
    ra = radius.RadiusAccount.objects.filter(username=acct.username).only("attributes").first()
    have = (ra.attributes or {}).get("check:Expiration") if ra else None
    return str(have) != str(int(want.timestamp()))


def suspend(subscription):
    return set_access(subscription, False, "suspend")


def restore(subscription):
    return set_access(subscription, True, "restore")


def change_profile(subscription, fup=None):
    """Apply the subscription's (new) package or FUP speed, then reconnect the session to take effect.

    fup=None uses the plan's own state (slowed for fair usage or not)."""
    if fup is None:
        fup = bool(subscription.fup_applied)
    acct = getattr(subscription, "pppoe", None)
    if acct is None:
        return provision(subscription)
    from apps.ops.fup import speed_package

    pkg, fup = speed_package(subscription, fup)
    router = acct.router or _pick_router(subscription)
    job = _Job(subscription, "fup" if fup else "change_profile")
    try:
        if router.provisioning_method == "radius":
            job.step("radius.upsert", lambda: {"status": _radius_write(subscription, acct, pkg, fup, acct.is_enabled).sync_status,
                                               "simulated": integration_mode("freeradius") == "demo"})
        else:
            job.step("router.ensure_profile", lambda: mikrotik.call(router, "ensure_ppp_profile", _profile_name(pkg, fup), pkg.rate_limit(fup=fup)))
            job.step("router.upsert_secret", lambda: mikrotik.call(router, "upsert_ppp_secret", acct.username, acct.password,
                                                                    _profile_name(pkg, fup), acct.remote_address, not acct.is_enabled))
        job.step("router.kick_session", lambda: mikrotik.call(router, "kick_active_session", acct.username))
    except Exception as exc:
        job.fail(exc)
        raise
    acct.profile = _profile_name(pkg, fup) if router.provisioning_method != "radius" else pkg.profile_name
    acct.applied_rate = pkg.rate_limit(fup=fup)
    acct.save(update_fields=["profile", "applied_rate"])
    return job.done()


@transaction.atomic
def deprovision(subscription):
    acct = getattr(subscription, "pppoe", None)
    if not acct:
        return None
    router = acct.router or _pick_router(subscription)
    job = _Job(subscription, "deprovision")
    try:
        if router.provisioning_method == "radius":
            job.step("radius.delete", lambda: radius.delete_user(acct.username) or {"deleted": True})
        else:
            job.step("router.remove_secret", lambda: mikrotik.call(router, "remove_ppp_secret", acct.username))
        job.step("router.kick_session", lambda: mikrotik.call(router, "kick_active_session", acct.username))
    except Exception as exc:
        job.fail(exc)
        raise
    acct.is_enabled = False
    acct.save(update_fields=["is_enabled"])
    return job.done()
