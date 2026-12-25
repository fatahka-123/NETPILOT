"""Support desk, part 2: the customer at a glance inside each ticket, one-tap fixes, ready-made replies (English and
Swahili), tickets that follow outages, deadline alerts with automatic escalation, a 1-5 rating link after each ticket,
and proof that a technician visit really happened.

Nothing here gives internet, time, speed or credit. The fixes only re-check, reconnect (an unpaid customer stays off),
or send the customer an M-Pesa prompt for their own plan's price. Messages go by WhatsApp, the app and push, never SMS.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.audit import audit

logger = logging.getLogger(__name__)
WA = ["in_app", "whatsapp", "push"]


def _sub_for(ticket):
    from apps.ops.customer360 import current_sub

    if ticket.subscription_id:
        return ticket.subscription
    return current_sub(ticket.customer) if ticket.customer_id else None


# ------------------------------------------------------------------------------------------------ 1. customer summary
def summary(ticket, by=None):
    """What an agent needs to answer without switching screens."""
    from apps.payments.models import Payment

    from .models import Ticket

    c = ticket.customer
    if not c:
        return {"customer": None}
    sub = _sub_for(ticket)
    acct = getattr(sub, "pppoe", None) if sub else None
    router = (acct.router if acct and acct.router_id else getattr(sub, "router", None)) if sub else None
    online = {}
    if acct:
        try:
            from apps.ops.services import online_logins

            online = online_logins().get(acct.username, {}) or {}
        except Exception:  # noqa: BLE001 — the router being unreachable just means "unknown"
            online = {}
    last_pay = Payment.objects.filter(customer=c).exclude(status__in=("pending", "initiated")).order_by("-created_at").first()
    signal = None
    try:
        from apps.ops.models import ManagedDevice, OpticalUnit

        onu = OpticalUnit.objects.filter(customer=c).exclude(rx_power__isnull=True).first()
        if onu:
            signal = {"source": "Fibre box", "rx_power": onu.rx_power}
        else:
            dev = ManagedDevice.objects.filter(customer=c).exclude(rx_power__isnull=True).first()
            if dev:
                signal = {"source": "Home router (TR-069)", "rx_power": dev.rx_power}
    except Exception:  # noqa: BLE001
        signal = None
    router_state = None
    if router:
        from apps.network.freshness import live_status

        seen = router.agent_reported_at if router.management == "agent" else router.last_seen_at
        router_state = {"name": router.name, "status": live_status("router", router.status, seen), "sample": router.is_demo}
    other_open = Ticket.objects.filter(customer=c).exclude(pk=ticket.pk).exclude(status__in=("resolved", "closed")).count()
    inc = ticket.network_incident
    if by is not None and not by.has_code("payments.view"):
        last_pay = None  # money details only for people allowed to see payments
    return {
        "customer": {"id": c.pk, "name": c.user.get_full_name() or str(c), "account": c.account_number, "phone": c.user.phone},
        "plan": {"name": sub.package.name, "status": sub.status, "expires_at": sub.expires_at,
                 "running": sub.status in ("active", "grace") and bool(sub.expires_at and sub.expires_at > timezone.now())} if sub else None,
        "online": bool(online) if acct else None, "ip": online.get("address") if online else None, "uptime": online.get("uptime") if online else None,
        "last_payment": {"amount": last_pay.amount, "status": last_pay.status, "when": last_pay.created_at, "method": last_pay.get_method_display()}
        if last_pay else None,
        "router": router_state, "signal": signal, "other_open_tickets": other_open,
        "outage": {"reference": inc.reference, "title": inc.title, "status": inc.status} if inc else None,
        "balance": c.account_balance if (by is None or by.has_code("payments.view")) else None,
    }


# ------------------------------------------------------------------------------------------------ 2. one-tap fixes
FIX_LABEL = {"diagnose": "Line check", "reconnect": "Reconnect", "pay_prompt": "M-Pesa prompt"}


def fix(ticket, action, by, phone=""):
    """Safe fixes from a ticket. Each is recorded on the ticket as an internal note."""
    from apps.payments.services import initiate_payment

    from .services import add_message

    if not by.has_code("support.manage"):
        raise PermissionDenied("You can see this ticket but not run fixes on it.")
    sub = _sub_for(ticket)
    if action not in FIX_LABEL:
        raise ValidationError("Unknown fix.")
    if not sub:
        raise ValidationError("This customer has no internet plan to work on.")
    if action == "diagnose":
        from apps.network.diagnostics import run_diagnostics

        res = run_diagnostics(sub)
        checks = res.get("checks") or res.get("results") or []
        bad = [str(c.get("name") or c.get("check") or "")[:40] for c in checks if isinstance(c, dict) and not c.get("ok", True)]
        note = "Line check: " + (f"problems found — {', '.join(bad)}" if bad else "no problems found")
        add_message(ticket, by, note, internal=True)
        return {"detail": note, "result": res}
    if action == "reconnect":
        acct = getattr(sub, "pppoe", None)
        if not acct or not acct.router_id:
            raise ValidationError("Only home (PPPoE) customers can be reconnected from here.")
        from apps.network import mikrotik

        try:
            mikrotik.call(acct.router, "kick_active_session", acct.username)
        except Exception as exc:  # noqa: BLE001
            raise ValidationError(f"The router couldn't be reached: {str(exc)[:120]}") from None
        paid = sub.status in ("active", "grace") and bool(sub.expires_at and sub.expires_at > timezone.now())
        note = ("Signed the customer out so their router reconnects (plan is paid — they come straight back)." if paid
                else "Signed the customer out. Their plan isn't paid, so they stay off until they pay.")
        add_message(ticket, by, note, internal=True)
        audit("support.fix_reconnect", category="support", target=ticket, actor=by)
        return {"detail": note}
    # pay_prompt: an M-Pesa prompt for the customer's own plan at its normal price — nothing is given, they pay to renew
    recent = ticket.customer.payments.filter(created_at__gte=timezone.now() - timedelta(minutes=2), status__in=("pending", "initiated"))
    if recent.exists():
        raise ValidationError("A prompt was sent less than 2 minutes ago — wait for the customer to enter their PIN.")
    from apps.ops.customer360 import _phone

    to = _phone(phone or ticket.customer.user.phone)
    if not to:
        raise ValidationError({"phone": "This customer has no phone number — type the M-Pesa number."})
    pay = initiate_payment(customer=ticket.customer, purpose="renewal", amount=sub.package.price, subscription=sub, phone=to,
                           initiated_by=by, description=sub.package.name[:13])
    note = f"Sent an M-Pesa prompt for KES {sub.package.price:,.0f} ({sub.package.name}) to {to}."
    add_message(ticket, by, note, internal=True)
    return {"detail": note + " Service starts when they enter their PIN.", "payment": pay.pk}


# ------------------------------------------------------------------------------------------------ 3. ready-made replies
CANNED_KEY = "support.canned"
DEFAULT_CANNED = [
    {"title": "Restart your router", "en": "Hello {name}, please switch your router off at the wall, wait 30 seconds and switch it on again. "
     "Give it 3 minutes to reconnect, then tell us if the internet is back.",
     "sw": "Habari {name}, tafadhali zima router yako kwenye soketi, subiri sekunde 30 kisha uiwashe tena. "
     "Ipe dakika 3 iunganishe, kisha utuambie kama intaneti imerudi."},
    {"title": "Outage in your area", "en": "Hello {name}, there's a network problem in your area and our team is already fixing it. "
     "You don't need to do anything — we'll tell you as soon as it's back.",
     "sw": "Habari {name}, kuna tatizo la mtandao eneo lako na timu yetu tayari inalirekebisha. "
     "Huhitaji kufanya chochote — tutakujulisha mara tu likirudi."},
    {"title": "Plan has ended — how to pay", "en": "Hello {name}, your plan has ended, which is why the internet stopped. Pay with M-Pesa "
     "Paybill using your account number {account}, or tap Renew in the NetPilot app. It comes back within a minute of paying.",
     "sw": "Habari {name}, kifurushi chako kimeisha, ndiyo maana intaneti imesimama. Lipa kwa M-Pesa Paybill ukitumia namba ya "
     "akaunti {account}, au bonyeza Renew kwenye programu ya NetPilot. Inarudi ndani ya dakika moja baada ya kulipa."},
    {"title": "Technician is coming", "en": "Hello {name}, we've booked a technician to visit you. They'll call before they arrive. "
     "When the job is done you'll get a code on WhatsApp — please read it to the technician.",
     "sw": "Habari {name}, tumepanga fundi akutembelee. Atapiga simu kabla ya kufika. Kazi ikikamilika utapokea namba ya siri "
     "kwenye WhatsApp — tafadhali msomee fundi."},
    {"title": "Slow at night", "en": "Hello {name}, evenings are our busiest time. Please test the speed close to the router, with other "
     "devices off. If it's still slow, send us the result and we'll check your line.",
     "sw": "Habari {name}, jioni ni wakati wenye watumiaji wengi zaidi. Tafadhali pima kasi karibu na router, vifaa vingine vikiwa "
     "vimezimwa. Ikiwa bado ni ndogo, tutumie matokeo nasi tutaangalia laini yako."},
    {"title": "Fixed — please confirm", "en": "Hello {name}, we've fixed the problem. Please check your internet and reply here if "
     "anything is still wrong. Thank you for your patience!",
     "sw": "Habari {name}, tumerekebisha tatizo. Tafadhali angalia intaneti yako na ujibu hapa kama bado kuna shida. "
     "Asante kwa uvumilivu wako!"},
]


def canned_get():
    from apps.core.models import SystemSetting

    rows = SystemSetting.get(CANNED_KEY, None)
    return rows if isinstance(rows, list) and rows else DEFAULT_CANNED


def canned_save(rows, by):
    from apps.core.models import SystemSetting

    if not by.has_code("support.manage"):
        raise PermissionDenied()
    clean = []
    for r in (rows or [])[:40]:
        title, en, sw = (str(r.get(k) or "").strip() for k in ("title", "en", "sw"))
        if title and (en or sw):
            clean.append({"title": title[:60], "en": en[:1000], "sw": sw[:1000]})
    if not clean:
        raise ValidationError("Keep at least one reply.")
    SystemSetting.objects.update_or_create(key=CANNED_KEY, defaults={"value": clean, "category": "general"})
    audit("support.canned_saved", category="support", actor=by, metadata={"count": len(clean)})
    return clean


# ------------------------------------------------------------------------------------------------ 4. tickets follow outages
def link_open_tickets(incident):
    """An outage was opened: tie open connection tickets from its customers (last 24 h) to it and tell them once."""
    from apps.network.monitoring import affected_subscriptions

    from .models import Ticket
    from .services import add_message

    if incident.is_planned:
        return 0
    try:
        subs = affected_subscriptions(routers=list(incident.affected_routers.all()), nodes=list(incident.affected_nodes.all()),
                                      zones=list(incident.affected_zones.all()))
    except Exception:  # noqa: BLE001
        return 0
    cids = {s.customer_id for s in subs}
    n = 0
    for t in Ticket.objects.filter(customer_id__in=cids, network_incident__isnull=True, category__in=("no_internet", "slow", "intermittent"),
                                   created_at__gte=timezone.now() - timedelta(hours=24)).exclude(status__in=("resolved", "closed")):
        t.network_incident = incident
        t.save(update_fields=["network_incident"])
        msg = (f"There's a network problem in your area ({incident.reference}). Our team is fixing it — "
               "we'll update you here as soon as it's back.")
        add_message(t, None, msg)
        if t.customer_id:
            from apps.notifications.services import notify

            notify(t.customer.user, "ticket_update", {"number": t.number, "status": t.get_status_display(), "message": msg}, channels=WA)
        n += 1
    return n


def tickets_after_outage(incident):
    """The outage ended: tell each linked open ticket and mark it resolved (the customer can reopen if it's not fixed)."""
    from .models import Ticket
    from .services import resolve_ticket

    n = 0
    for t in Ticket.objects.filter(network_incident=incident).exclude(status__in=("resolved", "closed")):
        from .services import add_message

        add_message(t, None, f"Good news — the network problem in your area ({incident.reference}) is fixed. If your internet "
                             "still isn't working, restart your router; if that doesn't help, reply here and we'll reopen this.")
        resolve_ticket(t, None, f"Area outage {incident.reference} resolved")
        n += 1
    return n


def on_outage(incident, opened):
    """Called by the network side when an outage opens or ends. Never lets a ticket problem break outage handling."""
    try:
        return link_open_tickets(incident) if opened else tickets_after_outage(incident)
    except Exception:
        logger.exception("support outage hook failed for %s", incident.pk)
        return 0


def ticket_outage_on_open(ticket):
    """A new connection ticket: link it to an open outage on the customer's router (not only by area)."""
    from apps.network.models import NetworkIncident

    if ticket.network_incident_id or ticket.category not in ("no_internet", "slow", "intermittent") or not ticket.customer_id:
        return None
    sub = _sub_for(ticket)
    acct = getattr(sub, "pppoe", None) if sub else None
    router_id = (acct.router_id if acct else None) or (sub.router_id if sub else None)
    if not router_id:
        return None
    inc = (NetworkIncident.objects.exclude(status__in=("resolved", "closed")).filter(is_planned=False, affected_routers=router_id)
           .order_by("-started_at").first())
    if inc:
        ticket.network_incident = inc
        ticket.save(update_fields=["network_incident"])
    return inc


# ------------------------------------------------------------------------------------------------ 5. deadlines
def sla_watch(now=None):
    """Every 5 minutes: escalate tickets 30 minutes before their resolution deadline (once), and tell the owner's phone
    and the agent when one goes overdue (once each)."""
    from apps.core.alerts import notify_owner
    from apps.notifications.services import notify
    from apps.ops.extras import once

    from .models import Ticket
    from .services import escalate

    now = now or timezone.now()
    out = {"escalated": 0, "overdue": 0}
    open_qs = Ticket.objects.exclude(status__in=("resolved", "closed", "awaiting_customer")).filter(resolution_due_at__isnull=False)
    for t in open_qs.filter(resolution_due_at__gt=now, resolution_due_at__lte=now + timedelta(minutes=30)).select_related("customer__user"):
        if once(f"sla-soon:{t.pk}"):
            escalate(t, None, "Resolution deadline in 30 minutes")
            out["escalated"] += 1
    for t in open_qs.filter(resolution_due_at__lte=now).select_related("assigned_to", "customer__user"):
        if once(f"sla-over:{t.pk}"):
            who = str(t.customer) if t.customer else "a customer"
            notify_owner(f"Ticket overdue: {t.number}", f"{t.subject} — {who}. Assigned to {t.assigned_to or 'nobody'}.",
                         priority="default", tags="hourglass")
            if t.assigned_to_id:
                notify(t.assigned_to, "generic", {"title": f"Ticket {t.number} is overdue", "body": t.subject[:120]}, channels=["in_app", "push"])
            out["overdue"] += 1
    return out


# ------------------------------------------------------------------------------------------------ 6. rating link
RATE_SALT = "np-rate"


def rate_token(ticket):
    return signing.dumps({"t": ticket.pk}, salt=RATE_SALT)


def rate_url(ticket):
    return f"{settings.PUBLIC_SITE_URL}/rate/{rate_token(ticket)}"


def ticket_from_token(token):
    from .models import Ticket

    try:
        data = signing.loads(token, salt=RATE_SALT, max_age=30 * 86400)
    except signing.SignatureExpired:
        raise ValidationError("This rating link has expired.") from None
    except signing.BadSignature:
        raise PermissionDenied("This rating link isn't valid.") from None
    t = Ticket.objects.filter(pk=data.get("t")).first()
    if not t:
        raise PermissionDenied("This rating link isn't valid.")
    return t


def rate(token, rating, comment=""):
    t = ticket_from_token(token)
    try:
        rating = int(rating)
    except (TypeError, ValueError):
        rating = 0
    if not 1 <= rating <= 5:
        raise ValidationError({"rating": "Choose 1 to 5 stars."})
    with transaction.atomic():
        t = type(t).objects.select_for_update().get(pk=t.pk)
        if t.satisfaction_rating:
            raise ValidationError("Thanks — you've already rated this ticket.")
        if t.status not in ("resolved", "closed"):
            raise ValidationError("This ticket is still being worked on — you can rate it once it's resolved.")
        t.satisfaction_rating, t.satisfaction_comment = rating, str(comment or "")[:500]
        if t.status == "resolved":
            t.status = "closed"
        t.save(update_fields=["satisfaction_rating", "satisfaction_comment", "status"])
    if rating <= 2:
        from apps.core.alerts import notify_owner

        notify_owner(f"Unhappy customer: {t.number} ({rating}/5)", (comment or t.subject)[:300], priority="default", tags="disappointed")
    return t


# ------------------------------------------------------------------------------------------------ 7. proof of a visit
def _code_hash(wo, code):
    return hmac.new(settings.SECRET_KEY.encode(), f"wo:{wo.pk}:{code}".encode(), hashlib.sha256).hexdigest()


def needs_customer_code(wo):
    return bool(wo.customer_id) and wo.work_type in ("installation", "repair", "relocation")


def send_code(wo, by):
    from apps.notifications.services import notify

    if wo.status in ("completed", "cancelled"):
        raise ValidationError("This job is already finished.")
    if not (wo.technician_id == by.pk or by.has_code("fieldops.manage")):
        raise PermissionDenied("Only the technician on this job (or a field manager) can send the code.")
    if not wo.customer_id:
        raise ValidationError("This job has no customer to send a code to.")
    if wo.confirm_code_sent_at and timezone.now() - wo.confirm_code_sent_at < timedelta(seconds=60):
        raise ValidationError("A code was just sent — wait a minute before sending another.")
    if wo.confirm_code_sends >= 5:
        raise ValidationError("Five codes were already sent for this job. Ask a field manager to close it.")
    code = f"{secrets.randbelow(1000000):06d}"
    wo.confirm_code_hash, wo.confirm_code_sent_at = _code_hash(wo, code), timezone.now()
    wo.confirm_code_sends += 1
    wo.confirm_attempts = 0
    wo.save(update_fields=["confirm_code_hash", "confirm_code_sent_at", "confirm_code_sends", "confirm_attempts"])
    tech = wo.technician.get_full_name() if wo.technician_id else "our technician"
    notify(wo.customer.user, "generic", {"title": "Your NetPilot job code",
                                         "body": f"Your code is {code}. Give it to {tech} only when the work is finished and your "
                                                 "internet works. Never share it with anyone else."}, channels=WA)
    audit("fieldops.job_code_sent", target=wo, actor=by)
    return {"detail": "Code sent to the customer on WhatsApp and in their app. Ask them to read it to you."}


def check_proof(wo, by, data):
    """Before a job is completed: a photo, and the customer's code (or a field manager's recorded reason)."""
    override = str(data.get("override_reason") or "").strip()
    manager = by.has_code("fieldops.manage")
    if wo.work_type in ("installation", "repair", "relocation", "maintenance") and not wo.photos.exists() and not (manager and override):
        raise ValidationError({"photo": "Add at least one photo of the finished work first."})
    if not needs_customer_code(wo) or wo.customer_confirmed_at:
        return None
    code = str(data.get("confirm_code") or "").strip()
    if code:
        if not wo.confirm_code_hash:
            raise ValidationError({"confirm_code": "Send the customer a code first."})
        if wo.confirm_attempts >= 5:
            raise ValidationError({"confirm_code": "Too many wrong codes — send a new one."})
        if wo.confirm_code_sent_at and timezone.now() - wo.confirm_code_sent_at > timedelta(hours=24):
            raise ValidationError({"confirm_code": "That code has expired — send a new one."})
        if not hmac.compare_digest(_code_hash(wo, code), wo.confirm_code_hash):
            wo.confirm_attempts += 1
            wo.save(update_fields=["confirm_attempts"])
            raise ValidationError({"confirm_code": "That code isn't right. Ask the customer to read it again."})
        wo.customer_confirmed_at = timezone.now()
        wo.save(update_fields=["customer_confirmed_at"])
        return "code"
    if manager and len(override) >= 5:
        wo.proof_override_reason = f"Closed without the customer's code by {by}: {override}"[:255]
        wo.save(update_fields=["proof_override_reason"])
        audit("fieldops.job_closed_without_code", target=wo, actor=by, metadata={"reason": override})
        return "override"
    raise ValidationError({"confirm_code": "Enter the code the customer received (or, for a field manager, a reason to close without it)."})
