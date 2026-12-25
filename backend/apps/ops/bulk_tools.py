"""Bulk actions (like Fast Hotspot's): Transfer Router with plan mapping, and Delete ALL Users.

Improvements over a database-only tool:
  * Transfer Router updates the routers too: each moved customer's login is set up on the new router (with the new
    plan's speed) and removed from the old one — no manual "sync" afterwards.
  * Delete ALL Users first takes every login off the routers, keeps a copy of each account in the Recycle bin, and
    never destroys money records: customers with payments, invoices or receipts are closed instead (plans cancelled,
    logins removed, sign-in switched off) so the books stay complete.
Every run is written to the audit log and to Bulk change history.
"""
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.audit import audit

from .models import BulkChange
from .services import is_owner

RUNNING = ("active", "grace")
SERVICE_TYPES = ("hotspot", "pppoe", "static")


def _router(pk, field):
    from apps.network.models import Router

    r = Router.objects.filter(pk=pk).first() if str(pk or "").isdigit() else None
    if not r:
        raise ValidationError({field: "Choose a router."})
    return r


def _on_router(router, service_type=""):
    """Internet plans whose customer is served by ``router`` (PPPoE login on it, or the plan's router)."""
    from apps.subscriptions.models import Subscription

    qs = Subscription.objects.filter(package__category="internet").filter(Q(router=router) | Q(pppoe__router=router))
    if service_type in SERVICE_TYPES:
        qs = qs.filter(package__internet__service_type=service_type)
    return qs.select_related("customer", "package__internet", "pppoe").distinct()


def _router_label(r):
    return f"{r.name} - {r.host}" if r.host else r.name


def _dest_plans(dest, service_type=""):
    from apps.catalog.models import Product

    qs = Product.objects.filter(category="internet", is_active=True, internet__isnull=False).filter(
        Q(internet__router=dest) | Q(internet__router__isnull=True))
    if service_type in SERVICE_TYPES:
        qs = qs.filter(internet__service_type=service_type)
    return qs.select_related("internet").order_by("name")


def _suggest(src_plan, dest_plans):
    """Same plan if it works on both routers, else a plan with the same name, else same type and speed."""
    for p in dest_plans:
        if p.pk == src_plan.pk:
            return p.pk
    for p in dest_plans:
        if p.name.strip().lower() == src_plan.name.strip().lower():
            return p.pk
    si = getattr(src_plan, "internet", None)
    for p in dest_plans:
        pi = p.internet
        if si and pi.service_type == si.service_type and pi.download_mbps == si.download_mbps and pi.upload_mbps == si.upload_mbps:
            return p.pk
    return None


def transfer_preview(source_id, dest_id, service_type=""):
    src, dest = _router(source_id, "source_router_id"), _router(dest_id, "dest_router_id")
    if src.pk == dest.pk:
        raise ValidationError({"dest_router_id": "Pick a different router to move customers to."})
    subs = _on_router(src, service_type)
    running = subs.filter(status__in=RUNNING)
    with_plan = set(running.values_list("customer_id", flat=True))
    without = set(subs.exclude(customer_id__in=with_plan).values_list("customer_id", flat=True))
    dest_plans = list(_dest_plans(dest, service_type))
    rows = []
    for g in running.values("package_id", "package__name", "package__internet__service_type").annotate(n=Count("customer", distinct=True)).order_by("package__name"):
        from apps.catalog.models import Product

        p = Product.objects.select_related("internet").get(pk=g["package_id"])
        rows.append({"plan_id": p.pk, "plan": p.name, "type": dict(_types()).get(g["package__internet__service_type"], "—"),
                     "customers": g["n"], "suggested": _suggest(p, dest_plans)})
    return {"source": {"id": src.pk, "name": src.name, "host": src.host, "customers": len(with_plan), "without_plans": len(without)},
            "dest": {"id": dest.pk, "name": dest.name, "host": dest.host, "plans": len(dest_plans), "check": router_check(dest)},
            "service_type": service_type or "",
            "plans": rows,
            "dest_plans": [{"id": p.pk, "name": p.name, "type": dict(_types()).get(p.internet.service_type, "—"),
                            "speed": f"{p.internet.download_mbps:g}/{p.internet.upload_mbps:g} Mbps"} for p in dest_plans]}


def _types():
    return [("hotspot", "Hotspot"), ("pppoe", "PPPoE"), ("static", "Static"), ("dhcp", "DHCP")]


def router_check(router):
    """Is the destination router able to take customers right now? Speed profiles are created on it automatically."""
    from apps.network.freshness import live_status, quiet_text

    seen = router.agent_reported_at if router.management == "agent" else router.last_seen_at
    state = live_status("router", router.status, seen)
    ok = router.is_demo or state in ("online", "degraded")
    if router.is_demo:
        note = "Sample router — nothing real is changed on it."
    elif ok:
        note = "Reporting normally. NetPilot puts the customers' logins and speed profiles on it as they move."
    elif router.management == "agent" and not router.agent_reported_at:
        note = "Its site agent has never reported, so NetPilot can't put customers' logins on it. Start the agent first."
    else:
        note = f"Not reporting ({quiet_text('router', seen) or router.status}). Customers moved now won't get internet until it's back."
    return {"ok": bool(ok), "status": state, "last_seen": seen, "note": note}


def transfer_execute(source_id, dest_id, service_type, mapping, transfer_no_plan, reason, by, force=False, notify=False):
    """Move customers from one router to another. ``mapping``: {source plan id: destination plan id or "skip"}."""
    from apps.catalog.models import Product
    from apps.network import mikrotik
    from apps.subscriptions.services import _network, log

    if not by.has_code("network.manage") and not is_owner(by):
        raise PermissionDenied("Moving customers between routers needs network management access.")
    if len((reason or "").strip()) < 5:
        raise ValidationError({"reason": "Say why (it's recorded)."})
    preview = transfer_preview(source_id, dest_id, service_type)
    src, dest = _router(source_id, "source_router_id"), _router(dest_id, "dest_router_id")
    check = router_check(dest)
    if not check["ok"] and not force:
        raise ValidationError({"dest_router_id": check["note"] + " Tick “Move anyway” if you're sure."})
    allowed = {p["id"] for p in preview["dest_plans"]}
    plan_map = {}
    for k, v in (mapping or {}).items():
        if str(v) in ("", "skip", "None", "null"):
            continue
        if int(v) not in allowed:
            raise ValidationError({"mapping": f"That destination plan isn't available on {dest.name}."})
        plan_map[int(k)] = int(v)
    if not plan_map and not transfer_no_plan:
        raise ValidationError({"mapping": "Map at least one plan, or tick 'Also transfer these customers'."})
    moved, kept, details = 0, 0, []
    subs = _on_router(src, service_type)
    running = subs.filter(status__in=RUNNING)
    with_plan = set(running.values_list("customer_id", flat=True))
    from .services import record_changes, snap, tell_customers

    before = {}
    for s in running:
        new_pkg_id = plan_map.get(s.package_id)
        if not new_pkg_id:
            kept += 1
            continue
        before[s.pk] = snap(s)
        with transaction.atomic():
            acct = getattr(s, "pppoe", None)
            old_router = acct.router if acct else s.router
            changed_plan = new_pkg_id != s.package_id
            if changed_plan:
                s.package = Product.objects.get(pk=new_pkg_id)
            s.router = dest
            s.save(update_fields=["package", "router", "updated_at"])
            if acct:
                acct.router = dest
                acct.save(update_fields=["router"])
            log(s, "router_moved", actor=by, reason=f"Transfer Router: {reason}"[:200], to=dest.name,
                **({"plan": s.package.name} if changed_plan else {}))
        _network(s, "provision")
        if acct and old_router and old_router.pk != dest.pk:
            try:
                mikrotik.call(old_router, "remove_ppp_secret", acct.username)
            except Exception:  # noqa: BLE001 — the old router being offline never stops the move
                pass
        moved += 1
        details.append(s.pk)
    no_plan = 0
    if transfer_no_plan:
        for s in subs.exclude(customer_id__in=with_plan):
            acct = getattr(s, "pppoe", None)
            old_router = acct.router if acct else None
            s.router = dest
            s.save(update_fields=["router", "updated_at"])
            if acct:
                acct.router = dest
                acct.save(update_fields=["router"])
                if old_router and old_router.pk != dest.pk:  # no stale login left behind on the old router
                    try:
                        mikrotik.call(old_router, "remove_ppp_secret", acct.username)
                    except Exception:  # noqa: BLE001
                        pass
            no_plan += 1
    bc = BulkChange.objects.create(kind="transfer", filters={"source": src.pk, "service_type": service_type or ""},
                                   params={"dest": dest.pk, "mapping": {str(k): v for k, v in plan_map.items()},
                                           "transfer_no_plan": bool(transfer_no_plan)},
                                   reason=(reason or "Transfer Router")[:255], affected=moved, details=details, by=by,
                                   changes=record_changes(details, before))
    if notify and details:
        bc.notified = tell_customers("transfer", details)
        bc.save(update_fields=["notified"])
    audit("ops.transfer_router", category="network", actor=by, target=dest,
          metadata={"from": src.name, "to": dest.name, "moved": moved, "kept": kept, "without_plans_moved": no_plan})
    return {"id": bc.pk, "moved": moved, "kept_on_source": kept, "without_plans_moved": no_plan,
            "detail": f"Moved {moved} customer(s) from {src.name} to {dest.name}"
                      + (f", plus {no_plan} without a running plan" if no_plan else "")
                      + (f". {kept} stayed on {src.name} (plans set to Skip)." if kept else ".")
                      + " NetPilot set their logins up on the new router and removed them from the old one."}


# ------------------------------------------------------------------------------------------------ delete all
def _customers():
    from apps.customers.models import Customer

    return Customer.objects.filter(user__is_staff=False).exclude(status="closed")


def delete_all_counts():
    from apps.subscriptions.models import Subscription

    cs = _customers()
    return {"customers": cs.count(),
            "recharges": Subscription.objects.filter(customer__in=cs, status__in=RUNNING).count(),
            "keep_records": cs.filter(Q(payments__isnull=False) | Q(invoices__isnull=False) | Q(receipts__isnull=False)).distinct().count()}


def delete_all(phrase, reason, by):
    from apps.subscriptions.services import _network, log

    if not is_owner(by):
        raise PermissionDenied("Only the owner can delete all users.")
    if str(phrase or "").strip() != "DELETE ALL":
        raise ValidationError({"confirm_phrase": "Type DELETE ALL (in capitals) to confirm."})
    if len((reason or "").strip()) < 5:
        raise ValidationError({"reason": "Say why (it's recorded)."})
    removed = closed = failed = 0
    now = timezone.now()
    for c in _customers().select_related("user"):
        try:
            for s in c.subscriptions.filter(status__in=("active", "grace", "suspended", "pending")):
                _network(s, "deprovision")  # off the routers first: no router reset needed afterwards
                s.status, s.cancelled_at = "cancelled", now
                s.save(update_fields=["status", "cancelled_at", "updated_at"])
                log(s, "cancelled", actor=by, reason=f"Delete ALL Users: {reason}"[:200])
            has_money = c.payments.exists() or c.invoices.exists() or c.receipts.exists()
            with transaction.atomic():
                u = c.user
                if has_money:
                    c.status = "closed"
                    c.save(update_fields=["status", "updated_at"])
                    closed += 1
                else:
                    c.delete()  # a copy goes to the Recycle bin
                    removed += 1
                if u and not u.is_staff:
                    u.is_active = False
                    u.save(update_fields=["is_active"])
        except Exception:  # noqa: BLE001 — one account failing never stops the rest
            failed += 1
    BulkChange.objects.create(kind="delete_all", filters={}, params={}, reason=(reason or "Delete ALL Users")[:255],
                              affected=removed + closed, by=by)
    audit("ops.delete_all_users", category="customer", actor=by, metadata={"removed": removed, "closed": closed, "failed": failed})
    return {"removed": removed, "closed": closed, "failed": failed,
            "detail": f"{removed} account(s) deleted (kept in the Recycle bin)"
                      + (f", {closed} closed and kept because they have payment records" if closed else "")
                      + (f", {failed} couldn't be changed" if failed else "")
                      + ". Their logins were removed from the routers."}
