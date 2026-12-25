"""Bulk actions, part 2: Undo a bulk change, schedule one for later, and outage make-good days.

Safety rules:
- Undo is owner-only, within 24 hours, once. A customer whose plan was changed again after the bulk change is left
  alone (their newer change wins) and counted as "changed since".
- A scheduled change runs only because someone scheduled it; the person's permission is checked again when it runs,
  and it can be cancelled until then.
- Make-good days are owner-only, at most 7 days, once per incident, and never on top of the automatic outage credit.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.audit import audit

from .models import BulkChange, ScheduledBulkChange

logger = logging.getLogger(__name__)
UNDO_HOURS = 24
MAX_MAKEGOOD_DAYS = 7


def _owner(user):
    from .services import is_owner

    return is_owner(user)


def _dt(v):
    if not v:
        return None
    d = datetime.fromisoformat(v)
    return timezone.make_aware(d) if timezone.is_naive(d) else d


# ------------------------------------------------------------------------------------------------ undo
def can_undo(bc, now=None):
    now = now or timezone.now()
    if bc.kind not in BulkChange.UNDOABLE:
        return False, "This kind of change can't be undone here."
    if bc.undone_at:
        return False, "Already undone."
    if not bc.changes:
        return False, "This change was made before Undo existed, so there's nothing saved to put back."
    if now - bc.created_at > timedelta(hours=UNDO_HOURS):
        return False, f"Undo is only possible for {UNDO_HOURS} hours after a change."
    return True, ""


def undo(bc, by, reason=""):
    from apps.catalog.models import Product
    from apps.network import mikrotik, provisioning
    from apps.subscriptions.models import Subscription
    from apps.subscriptions.services import _network, log

    if not _owner(by):
        raise PermissionDenied("Only the owner can undo a bulk change.")
    ok, why = can_undo(bc)
    if not ok:
        raise ValidationError({"detail": why})
    restored, changed_since, gone = [], 0, 0
    with transaction.atomic():
        locked = BulkChange.objects.select_for_update().get(pk=bc.pk)  # two clicks can't undo twice
        if locked.undone_at:
            raise ValidationError({"detail": "Already undone."})
        locked.undone_at, locked.undone_by = timezone.now(), by
        locked.save(update_fields=["undone_at", "undone_by", "updated_at"])
    subs = {s.pk: s for s in Subscription.objects.filter(pk__in=[int(k) for k in bc.changes]).select_related("pppoe", "package")}
    from .services import snap

    for key, ch in bc.changes.items():
        s = subs.get(int(key))
        if not s:
            gone += 1
            continue
        now_state, before, after = snap(s), ch["before"], ch["after"]
        fields = [f for f in ("package", "router", "pppoe_router", "expires_at") if before.get(f) != after.get(f)]
        if any(now_state.get(f) != after.get(f) for f in fields):
            changed_since += 1  # changed again after the bulk change: leave the newer change alone
            continue
        acct = getattr(s, "pppoe", None)
        upd = {}
        if "package" in fields and before["package"] and Product.objects.filter(pk=before["package"]).exists():
            upd["package_id"] = before["package"]
        if "router" in fields:
            upd["router_id"] = before["router"]
        if "expires_at" in fields:
            upd["expires_at"] = _dt(before["expires_at"])
        if upd:
            Subscription.objects.filter(pk=s.pk).update(**upd)
        moved_from = None
        if "pppoe_router" in fields and acct:
            moved_from = acct.router
            acct.router_id = before["pppoe_router"]
            acct.save(update_fields=["router"])
        s.refresh_from_db()
        log(s, "bulk_undone", actor=by, reason=f"Undo of bulk change #{bc.pk}: {reason}"[:200])
        if s.status in ("active", "grace"):
            try:
                if "pppoe_router" in fields or "router" in fields:
                    _network(s, "provision")
                elif "package" in fields:
                    _network(s, "change_profile")
                if "expires_at" in fields:
                    provisioning.refresh_paid_time(s)
            except Exception:  # noqa: BLE001 — the router being offline doesn't stop the undo
                logger.exception("undo network step for %s", s.pk)
        if moved_from and acct and acct.router_id and moved_from.pk != acct.router_id:
            try:
                mikrotik.call(moved_from, "remove_ppp_secret", acct.username)
            except Exception:  # noqa: BLE001
                pass
        restored.append(s.pk)
    if bc.kind == "makegood" and bc.filters.get("incident"):  # can be given again (e.g. with a different number of days)
        from apps.network.models import NetworkIncident

        NetworkIncident.objects.filter(pk=bc.filters["incident"]).update(service_credit_applied=False)
    out = BulkChange.objects.create(kind="undo", undo_of=bc, filters={}, params={"of": bc.pk},
                                    reason=(reason or f"Undo of #{bc.pk}")[:255], affected=len(restored), details=restored, by=by)
    audit("ops.bulk_undo", category="subscription", target=bc, actor=by,
          metadata={"restored": len(restored), "changed_since": changed_since, "gone": gone})
    return {"restored": len(restored), "changed_since": changed_since, "gone": gone, "id": out.pk}


# ------------------------------------------------------------------------------------------------ schedule
def schedule(kind, filters, params, reason, run_at, by):
    from .services import _bulk_ctx, _bulk_scope, is_owner

    if kind not in ("plan", "router", "expiry"):
        raise ValidationError({"detail": "Only plan, router and expiry changes can be scheduled."})
    if len((reason or "").strip()) < 5:
        raise ValidationError({"reason": "Say why (it's recorded)."})
    if kind == "expiry" and not is_owner(by):
        raise PermissionDenied("Only the owner can change expiry dates in bulk.")
    if kind == "plan" and not is_owner(by):  # a faster plan is extra speed nobody paid for yet: the owner decides
        raise PermissionDenied("Only the owner can move customers to another plan in bulk.")
    if kind == "router" and not by.has_code("network.manage"):
        raise PermissionDenied()
    when = run_at if isinstance(run_at, datetime) else _dt(str(run_at or "")) if run_at else None
    now = timezone.now()
    if not when or when < now + timedelta(minutes=5):
        raise ValidationError({"run_at": "Pick a time at least 5 minutes from now."})
    if when > now + timedelta(days=30):
        raise ValidationError({"run_at": "At most 30 days ahead."})
    ctx = _bulk_ctx(kind, params, strict=kind != "expiry")
    if kind == "expiry" and ctx.get("expires_at") and ctx["expires_at"] < when + timedelta(minutes=5):
        raise ValidationError({"expires_at": "The new end date must be after the time the change runs."})
    _bulk_scope(kind, filters)  # same checks as running it now (e.g. router to move FROM)
    sc = ScheduledBulkChange.objects.create(kind=kind, filters=filters, params={k: v for k, v in params.items()},
                                            reason=reason[:255], run_at=when, by=by)
    audit("ops.bulk_scheduled", category="subscription", actor=by, target=sc, metadata={"kind": kind, "run_at": when.isoformat()})
    return sc


def cancel(sc, by):
    if sc.status != "waiting":
        raise ValidationError({"detail": "Only a waiting change can be cancelled."})
    if not (_owner(by) or sc.by_id == by.pk):
        raise PermissionDenied("Only the owner or the person who scheduled it can cancel it.")
    n = ScheduledBulkChange.objects.filter(pk=sc.pk, status="waiting").update(status="cancelled", cancelled_by=by, result="Cancelled")
    if n:
        audit("ops.bulk_schedule_cancelled", category="subscription", actor=by, target=sc)
    return n


def run_due(now=None):
    """Every minute: run scheduled changes whose time has come (each claimed once, so it can never run twice)."""
    from apps.core.alerts import notify_owner

    from .services import bulk_apply

    now, done = now or timezone.now(), 0
    for sc in ScheduledBulkChange.objects.filter(status="waiting", run_at__lte=now).select_related("by")[:10]:
        if not ScheduledBulkChange.objects.filter(pk=sc.pk, status="waiting").update(status="running"):
            continue  # someone else took it
        label = dict(BulkChange.KIND_CHOICES).get(sc.kind, sc.kind)
        try:
            if not sc.by or not sc.by.is_active:
                raise PermissionDenied("The person who scheduled it no longer has an active account.")
            bc = bulk_apply(sc.kind, sc.filters, sc.params, sc.reason, sc.by)
            sc.status, sc.bulk = "done", bc
            sc.result = f"Changed {bc.affected}" + (f", skipped {getattr(bc, 'skipped', 0)}" if getattr(bc, "skipped", 0) else "")
            notify_owner(f"Scheduled change done: {label}", f"{sc.result} — {sc.reason}", tags="white_check_mark")
        except Exception as exc:  # noqa: BLE001 — a failed run is reported, never retried silently
            detail = getattr(exc, "detail", None) or str(exc)
            sc.status, sc.result = "failed", (str(detail) if not isinstance(detail, (list, dict)) else str(detail))[:300]
            notify_owner(f"Scheduled change failed: {label}", sc.result, priority="high", tags="warning")
        sc.save(update_fields=["status", "result", "bulk", "updated_at"])
        done += 1
    return done


# ------------------------------------------------------------------------------------------------ make-good days
def incident_subs(incident):
    from apps.network.monitoring import affected_subscriptions

    subs = affected_subscriptions(routers=list(incident.affected_routers.all()), nodes=list(incident.affected_nodes.all()),
                                  zones=list(incident.affected_zones.all()))
    return [s for s in subs if s.status in ("active", "grace")]


def makegood_preview(incident, days):
    days = _days(days)
    rows = []
    for s in incident_subs(incident):
        new = (s.expires_at or timezone.now()) + timedelta(days=days)
        rows.append({"id": s.pk, "who": str(s.customer), "plan": s.package.name, "expires_at": s.expires_at, "new_expires_at": new})
    from .services import outage_already_paid

    blocked = ""
    paid = outage_already_paid(incident.started_at, incident.resolved_at, list(incident.affected_routers.values_list("id", flat=True)),
                               skip_incident=incident.pk)
    if paid:
        blocked = f"This outage was already paid back: {paid}. Customers are never given time twice."
    elif incident.service_credit_applied:
        blocked = "These customers were already given time for this outage (automatic credit or an earlier make-good)."
    elif incident.is_planned:
        blocked = "This was planned maintenance."
    elif not rows:
        blocked = "No customers with a running plan are linked to this incident — add its routers, sites or areas first."
    return {"incident": incident.reference, "title": incident.title, "days": days, "rows": rows, "blocked": blocked}


def _days(v):
    try:
        d = int(v)
    except (TypeError, ValueError):
        raise ValidationError({"days": "Whole days, 1 to 7."}) from None
    if not 1 <= d <= MAX_MAKEGOOD_DAYS:
        raise ValidationError({"days": "Whole days, 1 to 7."})
    return d


def makegood_apply(incident, days, reason, by, notify=False):
    from apps.network import provisioning
    from apps.network.models import NetworkIncident
    from apps.subscriptions.models import Subscription
    from apps.subscriptions.services import log

    from .services import record_changes, snap, tell_customers

    if not _owner(by):
        raise PermissionDenied("Only the owner can give make-good days (it's free internet time).")
    if len((reason or "").strip()) < 5:
        raise ValidationError({"reason": "Say why (it's recorded)."})
    days = _days(days)
    with transaction.atomic():
        inc = NetworkIncident.objects.select_for_update().get(pk=incident.pk)
        prev = makegood_preview(inc, days)
        if prev["blocked"]:
            raise ValidationError({"detail": prev["blocked"]})
        inc.service_credit_applied = True  # the automatic outage credit won't add time on top later
        inc.save(update_fields=["service_credit_applied"])
    subs = incident_subs(inc)
    before = {s.pk: snap(s) for s in subs}
    now, ids = timezone.now(), []
    for s in subs:
        new = (s.expires_at or now) + timedelta(days=days)
        fields = {"expires_at": new}
        if s.status == "grace" and new > now:
            fields.update(status="active", grace_until=None)
        Subscription.objects.filter(pk=s.pk).update(**fields)
        log(s, "outage_credit", actor=by, incident=inc.reference, days=days, reason=reason[:200])
        try:
            s.refresh_from_db()
            provisioning.refresh_paid_time(s)
        except Exception:  # noqa: BLE001
            pass
        ids.append(s.pk)
    bc = BulkChange.objects.create(kind="makegood", filters={"incident": inc.pk}, params={"days": days, "incident": inc.reference},
                                   reason=reason[:255], affected=len(ids), details=ids, by=by, changes=record_changes(ids, before))
    if notify:
        bc.notified = tell_customers("makegood", ids, {"days": days, "reference": inc.reference})
        bc.save(update_fields=["notified"])
    audit("ops.makegood", category="subscription", actor=by, target=inc, metadata={"days": days, "customers": len(ids)})
    return bc
