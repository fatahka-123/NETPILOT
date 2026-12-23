"""Activation lists (all prepaid users, active, expired, online, offline, FUP, grace) with the details an ISP needs
at a glance — how they paid, last seen, today's data, whether they ever connected, why they're disconnected and
their fair-usage state — plus Sync all, Disconnect now, reconnection SMS and the safe hotspot pause.

Nothing here turns internet on for someone who hasn't paid: Sync only re-adds paid customers (and switches the
unpaid off), Disconnect drops a session (paid users simply reconnect), and the hotspot pause is owner-only with a
reason and a timer that always ends."""
from datetime import timedelta

from django.db.models import Max, Sum
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.audit import audit

from .services import is_owner, online_logins

METHOD = {"mpesa": "M-Pesa", "cash": "Cash", "bank": "Bank", "card": "Card", "wallet": "Credit", "paybill": "M-Pesa Paybill"}
EVENT_METHOD = {"installation_day": "Installation day", "renewed_from_account_balance": "Account balance",
                "auto_renewed_from_credit": "Credit", "outage_credit": "Outage compensation", "manual_activate": "Manual (owner)"}


def _need(user, *codes):
    if not (is_owner(user) or any(user.has_code(c) for c in codes)):
        raise PermissionDenied("This isn't part of your role.")


def _today():
    return timezone.localtime(timezone.now()).replace(hour=0, minute=0, second=0, microsecond=0)


def _paid_by(sub, last_pay):
    if last_pay:
        return METHOD.get(last_pay.method, last_pay.get_method_display())
    ev = sub.events.filter(event__in=list(EVENT_METHOD) + ["activated", "extended"]).order_by("-created_at").first()
    if not ev:
        return "—"
    if ev.event in EVENT_METHOD:
        return EVENT_METHOD[ev.event]
    return "By staff" if ev.actor_id else "—"


def _reason_home(sub, acct, is_on, router):
    if is_on:
        return ""
    if sub.status == "expired":
        return f"Plan ended {timezone.localtime(sub.expires_at):%d %b %H:%M}" if sub.expires_at else "Plan ended"
    if sub.status == "suspended":
        ev = sub.events.filter(event__in=("suspended", "suspend")).order_by("-created_at").first()
        why = (ev.detail or {}).get("reason") if ev else ""
        return f"Suspended{': ' + why if why else ''}"
    if sub.status in ("pending", "awaiting_payment"):
        return "Waiting for payment"
    if router is not None and router.status != "online":
        return f"Router {router.name} is {router.status}"
    if acct is not None and not acct.is_enabled:
        return "Not switched on at the router yet — press Sync"
    if acct is not None and acct.sync_status == "failed":
        return f"Router update failed: {acct.last_sync_error[:60]}" if acct.last_sync_error else "Router update failed"
    return "Not connected — customer's router may be off"


END_EXTRA = {"moved": "Moved to another device", "kicked": "Signed off for a newer device", "limit": "Device limit reached"}


def _reason_hotspot(h):
    if h.status == "active":
        return ""
    return ({**dict(h.END_REASONS), **END_EXTRA}.get(h.end_reason, "") or ("Time used up" if h.status == "expired" else "Disconnected"))


def _wifi_rows(view, router, q, now, today):
    """Wi-Fi customers, one row per code (a code used on two devices, reconnected or moved is still one customer).
    Its status follows the code's own time, not the last sign-in: a code moved to another device is still active."""
    from django.db.models import Q

    from apps.accounts.validators import phone_search_part
    from apps.hotspot.models import HotspotSession

    hs = HotspotSession.objects.select_related("voucher__product", "voucher__batch", "location__router")
    if router:
        hs = hs.filter(location__router=router)
    if q:
        hs = hs.filter(Q(phone__icontains=phone_search_part(q) or q) | Q(voucher__phone__icontains=phone_search_part(q) or q)
                       | Q(voucher__code__icontains=q) | Q(mac_address__icontains=q))
    running = Q(voucher__expires_at__gt=now, voucher__status__in=("active", "sold"))
    if view == "online":
        hs = hs.filter(status="active", expires_at__gt=now)
    elif view == "active":
        hs = hs.filter(running | Q(voucher__isnull=True, status="active", expires_at__gt=now))
    elif view == "expired":
        hs = hs.filter(voucher__expires_at__lte=now, voucher__expires_at__gte=now - timedelta(days=7)) | \
            hs.filter(voucher__isnull=True, status__in=("expired", "terminated"), ended_at__gte=now - timedelta(days=7))
    elif view == "all":
        hs = hs.filter(started_at__gte=now - timedelta(days=7)) | hs.filter(running)
    elif view == "vouchers":  # people who signed in with a printed or agent code (last 30 days)
        hs = hs.filter(voucher__batch__isnull=False, started_at__gte=now - timedelta(days=30))
    else:
        return []
    groups = {}
    for h in hs.order_by("-started_at")[:4000]:
        groups.setdefault(h.voucher_id or f"s{h.id}", []).append(h)
    out = []
    for key, sessions in groups.items():
        h = sessions[0]  # latest sign-in
        v = h.voucher
        on = [x for x in sessions if x.status == "active" and x.expires_at and x.expires_at > now]
        ends = (v.expires_at if v else None) or h.expires_at
        running_now = bool(ends and ends > now and (not v or v.status in ("active", "sold")))
        status = "active" if running_now else ("expired" if not v or v.status in ("active", "sold", "expired") else v.status)
        if on:
            reason = ""
        elif running_now:
            left = int((ends - now).total_seconds() // 60)
            reason = f"Not connected now · {left // 60} h {left % 60} min left on the code" if left >= 60 else f"Not connected now · {left} min left on the code"
        else:
            reason = _reason_hotspot(h) or "Time used up"
        phone = h.phone or (v.phone if v else "")
        devices = sorted({x.mac_address for x in sessions if x.mac_address})
        out.append({
            "id": f"h{(on[0] if on else h).id}", "kind": "wifi", "customer_id": None, "username": v.code if v else "free time",
            "customer": phone or h.mac_address, "phone": phone, "plan": v.product.name if v else "Free access", "type": "hotspot",
            "created_at": (v.first_used_at if v and v.first_used_at else sessions[-1].started_at), "expires_at": ends, "status": status,
            "method": "Free time" if h.is_free_access else (("Agent voucher" if v.batch.agent_id else "Printed voucher") if v and v.batch_id else "M-Pesa" if v else "—"),
            "router": str(getattr(h.location, "router", "") or h.location.name), "router_id": getattr(h.location, "router_id", None),
            "online": bool(on), "last_seen": now if on else max((x.ended_at or x.usage_synced_at or x.started_at) for x in sessions),
            "ip": (on[0] if on else h).ip_address, "mac": (on[0] if on else h).mac_address, "devices": len(devices),
            "data_today": sum(int(x.bytes_in + x.bytes_out) for x in sessions if x.started_at >= today),
            "was_connected": True, "reason": reason, "fup": False, "fup_source": "", "original_profile": "", "fup_label": "",
        })
    if view == "online":
        out = [r for r in out if r["online"]]
    return out


def lists(view, *, stype="", router=None, q="", fup_source="", status=""):
    from apps.hotspot.models import HotspotSession
    from apps.network.models import UsageRecord
    from apps.payments.models import Payment
    from apps.subscriptions.models import Subscription

    from . import fup as fupmod
    from .models import CustomerFup

    now = timezone.now()
    today = _today()
    online = online_logins() if view in ("online", "offline", "all", "active", "expired", "fup", "never") else {}
    subs = (Subscription.objects.filter(package__category="internet")
            .select_related("customer__user", "package__internet", "pppoe__router", "router"))
    if stype in ("pppoe", "static"):
        subs = subs.filter(package__internet__service_type=stype)
    elif stype == "hotspot":
        subs = subs.none()  # Hotspot = Wi-Fi codes only (home plans were showing under the Hotspot filter)
    if router:
        subs = subs.filter(pppoe__router=router)
    if view in ("online", "offline", "active"):
        subs = subs.filter(status__in=("active", "grace"))
    elif view == "expired":
        subs = subs.filter(status__in=("expired", "suspended"))
    elif view == "grace":
        subs = subs.filter(status="grace")
    elif view == "never":  # paid, but hasn't come online since the plan started (2 h grace for the install)
        from .watchers import never_connected

        subs = subs.filter(pk__in=[x.pk for x in never_connected()])
    elif view == "fup":
        subs = subs.filter(fup_applied=True)
        if status == "active":
            subs = subs.filter(status__in=("active", "grace"))
        elif status == "expired":
            subs = subs.exclude(status__in=("active", "grace"))
    elif view == "all":
        subs = subs.exclude(status="cancelled")
    elif view == "vouchers":
        subs = subs.none()  # voucher customers are Wi-Fi code users
    if q:
        from django.db.models import Q

        from apps.accounts.validators import phone_search_part

        subs = subs.filter(Q(pppoe__username__icontains=q) | Q(customer__user__first_name__icontains=q) | Q(customer__user__last_name__icontains=q)
                           | Q(customer__user__phone__icontains=phone_search_part(q) or q) | Q(customer__account_number__icontains=q))
    subs = list(subs.order_by("-created_at")[:2000])
    ids = [s.id for s in subs]
    usage_today = {r["subscription"]: int(r["d"] or 0) + int(r["u"] or 0)
                   for r in UsageRecord.objects.filter(subscription__in=ids, period_start__gte=today).values("subscription").annotate(d=Sum("bytes_in"), u=Sum("bytes_out"))}
    last_seen = {r["subscription"]: r["t"] for r in UsageRecord.objects.filter(subscription__in=ids).values("subscription").annotate(t=Max("period_end"))}
    last_pay = {}
    for p in Payment.objects.filter(subscription__in=ids, status="completed").order_by("subscription", "-created_at"):
        last_pay.setdefault(p.subscription_id, p)
    custom_fup = {c.customer_id: c.mode for c in CustomerFup.objects.filter(customer__in=[s.customer_id for s in subs]).exclude(mode="follow")}
    rows = []
    for s in subs:
        acct = getattr(s, "pppoe", None)
        is_on = bool(acct and acct.username in online)
        if view == "online" and not is_on or view in ("offline", "never") and is_on:
            continue
        src = ("Per user" if s.customer_id in custom_fup else "Plan") if s.fup_applied else ""
        if fup_source == "user" and src != "Per user" or fup_source == "plan" and src != "Plan":
            continue
        router_obj = getattr(acct, "router", None) or s.router
        seen = now if is_on else last_seen.get(s.id)
        rows.append({
            "id": s.id, "kind": "plan", "customer_id": s.customer_id, "username": acct.username if acct else "",
            "customer": s.customer.user.get_full_name() or str(s.customer), "phone": s.customer.user.phone,
            "plan": s.package.name, "type": getattr(getattr(s.package, "internet", None), "service_type", "pppoe"),
            "created_at": s.created_at, "expires_at": s.expires_at, "status": s.status, "method": _paid_by(s, last_pay.get(s.id)),
            "router": (online.get(acct.username, {}).get("router") if is_on else str(router_obj or "")) or "—",
            "router_id": getattr(router_obj, "id", None), "online": is_on, "last_seen": seen,
            "ip": online.get(acct.username, {}).get("address") if is_on else None,
            "data_today": usage_today.get(s.id, 0),
            "was_connected": bool(is_on or (s.starts_at and last_seen.get(s.id) and last_seen[s.id] >= s.starts_at)),
            "reason": (f"Paid {timezone.localtime(s.starts_at):%d %b %H:%M}, not online since" if view == "never" and s.starts_at
                       else _reason_home(s, acct, is_on, router_obj)),
            "fup": s.fup_applied, "fup_source": src,
            "original_profile": s.package.internet.profile_name if s.fup_applied and getattr(s.package, "internet", None) else "",
            "fup_label": (fupmod.policy(s) or {}).get("label", "") if s.fup_applied else "",
            "grace_until": s.grace_until,
        })
    if stype in ("", "hotspot") and view in ("online", "active", "expired", "offline", "all", "vouchers"):
        rows += _wifi_rows(view, router, q, now, today)
    counts = {"total": len(rows)}
    for t in ("hotspot", "pppoe", "static"):
        counts[t] = sum(1 for r in rows if r["type"] == t)
    return {"count": len(rows), "counts": counts, "results": rows}


# ------------------------------------------------------------------------------------------------ actions
def sync_all(by, router=None):
    """Re-add every paid customer's login, speed and access to the routers, and switch the unpaid off.
    Useful after a router was reset or replaced, or changes were made directly on a router."""
    from apps.network import provisioning
    from apps.subscriptions.models import Subscription

    _need(by, "network.manage", "customers.manage")
    qs = Subscription.objects.filter(package__category="internet").exclude(pppoe=None).select_related("pppoe__router", "package__internet")
    if router:
        qs = qs.filter(pppoe__router=router)
    added = off = failed = 0
    errors = []
    for s in qs.exclude(status="cancelled")[:3000]:
        try:
            if s.status in ("active", "grace"):
                provisioning.provision(s)
                added += 1
            elif s.pppoe.is_enabled or s.status in ("expired", "suspended"):
                provisioning.set_access(s, False, "suspend")
                off += 1
        except Exception as exc:  # noqa: BLE001 — one router down must not stop the rest
            failed += 1
            if len(errors) < 10:
                errors.append(f"{s.pppoe.username}: {str(exc)[:80]}")
    audit("ops.sync_all", category="network", actor=by, metadata={"router": getattr(router, "id", None), "added": added, "off": off, "failed": failed})
    return {"added": added, "switched_off": off, "failed": failed, "errors": errors}


def disconnect(row_id, by):
    """Drop the live session now (a paid customer reconnects straight away; an unpaid one stays off)."""
    from apps.hotspot.models import HotspotSession
    from apps.network import mikrotik
    from apps.subscriptions.models import Subscription

    _need(by, "network.change", "network.manage", "customers.manage")
    rid = str(row_id)
    if rid.startswith("h"):
        h = HotspotSession.objects.select_related("location__router").filter(pk=rid[1:]).first()
        if not h or not h.location.router:
            raise ValidationError("That Wi-Fi session isn't on a router.")
        mikrotik.call(h.location.router, "kick_hotspot_device", h.mac_address)
        audit("ops.session_disconnected", category="network", actor=by, metadata={"session": h.id, "mac": h.mac_address})
        return {"message": "Device disconnected. If their code still has time it can sign in again."}
    s = Subscription.objects.select_related("pppoe__router").filter(pk=rid).first()
    acct = getattr(s, "pppoe", None) if s else None
    if not acct or not acct.router:
        raise ValidationError("This customer has no login on a router.")
    mikrotik.call(acct.router, "kick_active_session", acct.username)
    audit("ops.session_disconnected", category="network", target=s, actor=by, metadata={"login": acct.username})
    return {"message": "Disconnected. A paid customer reconnects by itself within a minute; an unpaid one stays off."}


def reconnection_sms(row_ids, by, channel=""):
    """Send expired customers a one-tap renew link (no login needed), by WhatsApp, SMS or Telegram."""
    if channel:
        from apps.subscriptions.models import Subscription

        from .renewals import remind

        _need(by, "customers.manage", "notifications.manage")
        ids = [i for i in row_ids if str(i).isdigit()]
        ended = list(Subscription.objects.filter(pk__in=ids).exclude(status__in=("active", "grace")).values_list("pk", flat=True))
        if not ended:
            return {"sent": 0, "skipped": len(row_ids), "failed": 0, "problems": ["Everyone ticked still has a running plan."]}
        r = remind(ended, channel, "", by, kind="expired")
        r["skipped"] += len(row_ids) - len(ended)
        return r
    from apps.notifications.providers import send_sms
    from apps.subscriptions.models import Subscription

    from .extras import renew_link

    _need(by, "customers.manage", "notifications.manage")
    sent, skipped = 0, 0
    for s in Subscription.objects.filter(pk__in=[i for i in row_ids if str(i).isdigit()]).select_related("customer__user", "package"):
        phone = s.customer.user.phone
        if not phone or s.status in ("active", "grace"):
            skipped += 1
            continue
        name = s.customer.user.first_name or "there"
        try:
            send_sms(phone, f"Hi {name}, your {s.package.name} internet has ended. Reconnect in one tap: {renew_link(s)}")
            sent += 1
        except Exception:  # noqa: BLE001
            skipped += 1
    audit("ops.reconnection_sms", category="notification", actor=by, metadata={"sent": sent})
    return {"sent": sent, "skipped": skipped}


# ------------------------------------------------------------------------------------------------ hotspot pause
MAX_PAUSE_MINUTES = 180


def pause_hotspot(router, minutes, reason, by):
    """Owner only: switch the Wi-Fi login page off on a router for a set time (everyone there gets internet
    without paying — for example while M-Pesa is down). It always comes back on by itself."""
    from apps.network import mikrotik

    from .models import HotspotPause

    if not is_owner(by):
        raise PermissionDenied("Only the owner can switch the Wi-Fi login page off — everyone on that router gets free internet while it's off.")
    try:
        minutes = int(minutes)
    except (TypeError, ValueError):
        raise ValidationError({"minutes": "Choose how long."})
    if not 5 <= minutes <= MAX_PAUSE_MINUTES:
        raise ValidationError({"minutes": f"Between 5 minutes and {MAX_PAUSE_MINUTES // 60} hours."})
    if len((reason or "").strip()) < 5:
        raise ValidationError({"reason": "Say why (it's recorded), e.g. 'M-Pesa STK down'."})
    mikrotik.call(router, "set_hotspot_enabled", False)
    until = timezone.now() + timedelta(minutes=minutes)
    HotspotPause.objects.update_or_create(router=router, defaults={"until": until, "reason": reason.strip()[:255], "paused_by": by})
    audit("network.hotspot_server_off", category="network", target=router, actor=by, metadata={"minutes": minutes, "reason": reason})
    return {"paused_until": until}


def resume_hotspot(router, by=None, auto=False):
    from apps.network import mikrotik

    from .models import HotspotPause

    if by is not None:
        _need(by, "network.change", "network.manage")  # anyone allowed on routers may turn the login page back ON
    mikrotik.call(router, "set_hotspot_enabled", True)
    HotspotPause.objects.filter(router=router).delete()
    audit("network.hotspot_server_on", category="network", target=router, actor=by, metadata={"automatic": auto})
    return {"hotspot_enabled": True}


def restore_expired_pauses():
    """Every minute: the login page comes back on when a pause's time is over (retried until the router answers)."""
    from .models import HotspotPause

    n = 0
    for p in HotspotPause.objects.filter(until__lte=timezone.now()).select_related("router"):
        try:
            resume_hotspot(p.router, auto=True)
            n += 1
        except Exception:  # noqa: BLE001 — router unreachable: try again next minute
            pass
    return n


def paused_list():
    from .models import HotspotPause

    now = timezone.now()
    return [{"router_id": p.router_id, "router": p.router.name, "until": p.until, "minutes_left": max(0, int((p.until - now).total_seconds() // 60)),
             "reason": p.reason, "by": (p.paused_by.get_full_name() or p.paused_by.email) if p.paused_by else ""}
            for p in HotspotPause.objects.select_related("router", "paused_by")]


def wifi_code_history(code):
    """Everything about one Wi-Fi code: how it was bought, every sign-in (device, place, data, why it ended), extra
    devices refused or signed off, moves and compensation — to settle "I paid but it cut me off"."""
    from apps.core.models import AuditLog
    from apps.hotspot.models import HotspotPurchase, HotspotSession, Voucher

    from .models import CompensationRun

    v = Voucher.objects.select_related("product", "location", "batch__agent").filter(code__iexact=str(code).strip()).first()
    if not v:
        raise ValidationError("No Wi-Fi code like that.")
    now = timezone.now()
    p = HotspotPurchase.objects.filter(voucher=v).order_by("-created_at").first()
    pay = p.payments.filter(status="completed").order_by("-created_at").first() if p else None
    how = ("M-Pesa" if p else ("Agent voucher" if v.batch and v.batch.agent_id else "Printed voucher" if v.batch_id else "Issued by staff/reward"))
    sessions = list(HotspotSession.objects.filter(voucher=v).select_related("location").order_by("started_at"))
    used = sum(int(x.bytes_in + x.bytes_out) for x in sessions)
    events = []
    if p:
        events.append({"at": p.created_at, "what": f"Bought by M-Pesa from {p.phone}" + (f" · receipt {pay.mpesa_receipt}" if pay and pay.mpesa_receipt else ""),
                       "tone": "green"})
    elif v.batch_id:
        events.append({"at": v.created_at, "what": f"Code made in batch {v.batch}" + (f" for agent {v.batch.agent}" if v.batch.agent_id else ""), "tone": "slate"})
    if v.first_used_at:
        events.append({"at": v.first_used_at, "what": f"First used — the clock started ({v.product.name})", "tone": "green"})
    for x in sessions:
        dev = x.mac_address or "unknown device"
        events.append({"at": x.started_at, "what": f"Signed in on {dev} at {x.location.name}" + (" (free time)" if x.is_free_access else ""), "tone": "blue"})
        if x.ended_at:
            why = {**dict(HotspotSession.END_REASONS), **END_EXTRA}.get(x.end_reason, "") or x.get_status_display()
            mb = (int(x.bytes_in + x.bytes_out)) / 1e6
            events.append({"at": x.ended_at, "what": f"Signed off {dev}: {why} · {mb:,.1f} MB used", "tone": "slate" if x.end_reason != "time_up" else "amber"})
    label = {"hotspot.device_limit_refused": "Extra device refused (code already in use)", "hotspot.device_limit_kick": "Older device signed off for a new one",
             "hotspot.plan_moved": "Plan moved to another device", "hotspot.code_cut_off": "Cut off by staff (shared code)",
             "hotspot.provision_failed": "Router update failed (retried at sign-in)"}
    for a in AuditLog.objects.filter(target_type=Voucher._meta.label, target_id=str(v.pk)).order_by("created_at")[:200]:
        if a.action in label or a.action.startswith("hotspot.device_limit"):
            mac = (a.metadata or {}).get("mac") or ""
            events.append({"at": a.created_at, "what": label.get(a.action, a.action) + (f" · {mac}" if mac else ""), "tone": "red" if "refused" in a.action or "cut" in a.action else "amber"})
    for run in CompensationRun.objects.filter(status="applied", applied_at__isnull=False).order_by("-applied_at")[:200]:
        if any(r.get("type") == "code" and r.get("id") == v.pk for r in (run.affected or [])):
            events.append({"at": run.applied_at, "what": f"+{run.minutes} min outage compensation ({run.reason})", "tone": "green"})
    if v.expires_at:
        events.append({"at": v.expires_at, "what": "Time ends" if v.expires_at > now else "Time ended", "tone": "slate" if v.expires_at > now else "amber"})
    events.sort(key=lambda e: e["at"])
    left = int((v.expires_at - now).total_seconds() // 60) if v.expires_at and v.expires_at > now else 0
    return {"code": v.code, "package": v.product.name, "status": "active" if left else v.status, "phone": v.phone or (p.phone if p else ""),
            "bought": how, "price": str(p.amount) if p else None, "first_used_at": v.first_used_at, "expires_at": v.expires_at,
            "minutes_left": left, "devices": sorted({x.mac_address for x in sessions if x.mac_address}), "sign_ins": len(sessions),
            "data_used_bytes": used, "location": v.location.name if v.location else "Any hotspot", "events": events}
