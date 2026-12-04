"""WhatsApp self-service: customers check their plan, renew with an M-Pesa prompt, report faults, track requests and
reach a person — all from WhatsApp.

Every inbound and outbound message is stored on a WhatsAppConversation, which staff see in the WhatsApp inbox.
Numbers are linked to an account automatically when they match the customer's registered phone (WhatsApp proves
the sender owns the number), or with a one-time code shown in the customer portal.
"""
import logging
import re
import secrets
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.core.exceptions import IntegrationError

from .models import WhatsAppConversation, WhatsAppLinkCode, WhatsAppMessage

logger = logging.getLogger("netpilot.whatsapp")

RESET_WORDS = {"menu", "hi", "hello", "hey", "start", "0", "habari", "mambo", "sasa", "niaje", "help", "msaada"}
CHOICE_WORDS = {
    "1": "plan", "plan": "plan", "balance": "plan", "salio": "plan", "status": "plan",
    "2": "renew", "renew": "renew", "pay": "renew", "lipa": "renew", "malipo": "renew",
    "3": "fault", "report": "fault", "problem": "fault", "fault": "fault", "tatizo": "fault",
    "4": "track", "track": "track", "technician": "track", "fundi": "track",
    "5": "human", "agent": "human", "person": "human", "human": "human", "mtu": "human",
}
YES_WORDS = {"yes", "y", "ndio", "ndiyo", "sawa", "ok", "okay"}
FAULTS = [("no_internet", "No internet"), ("slow", "Slow internet"), ("intermittent", "Keeps disconnecting"),
          ("router", "Router / Wi-Fi problem"), ("billing", "Billing or payment"), ("other", "Something else")]
STATUS_WORDS = {"open": "received", "assigned": "assigned to an agent", "in_progress": "being worked on",
                "awaiting_customer": "waiting for your reply", "escalated": "escalated to a senior engineer",
                "scheduled": "scheduled", "en_route": "on the way to you", "on_site": "at your location",
                "awaiting_parts": "waiting for parts", "submitted": "received", "coverage_check": "checking coverage",
                "survey_scheduled": "site survey scheduled", "approved": "approved",
                "active": "Active ✅", "grace": "In grace period ⚠️", "suspended": "Suspended ⛔", "expired": "Expired",
                "pending": "Being activated", "pending_installation": "Waiting for installation",
                "awaiting_payment": "Waiting for payment"}


def _site():
    from django.conf import settings

    return settings.PUBLIC_SITE_URL.rstrip("/")


def _when(dt):
    return timezone.localtime(dt).strftime("%d %b %Y, %H:%M") if dt else "—"


def _money(v):
    return f"KES {v:,.0f}"


def _name(customer):
    if not customer:
        return ""
    u = customer.user
    return (u.first_name or customer.business_name or u.get_full_name() or "").split(" ")[0]


def normalize(phone):
    from apps.accounts.validators import normalize_ke_phone

    return normalize_ke_phone(str(phone or "")) or str(phone or "")


# --------------------------------------------------------------------------- sending
def send(conv, text, *, author=None, is_bot=True, simulate=False):
    msg = WhatsAppMessage.objects.create(conversation=conv, direction="out", body=text, author=author, is_bot=is_bot,
                                         status="queued")
    from .providers import send_whatsapp

    try:
        r = send_whatsapp(conv.phone, text, simulate=simulate or conv.context.get("simulated", False))
        msg.status, msg.wa_id = r.get("status", "sent"), r.get("id", "")
    except IntegrationError as exc:
        msg.status, msg.error = "failed", str(exc)[:255]
        logger.warning("WhatsApp reply to %s failed: %s", conv.phone[-4:], exc)
    except Exception as exc:  # noqa: BLE001 — a reply failing must never break the webhook
        msg.status, msg.error = "failed", str(exc)[:255]
        logger.exception("WhatsApp reply to %s failed", conv.phone[-4:])
    msg.save(update_fields=["status", "wa_id", "error"])
    conv.last_message_at = timezone.now()
    conv.save(update_fields=["last_message_at", "updated_at"])
    return msg


# --------------------------------------------------------------------------- linking
def find_customer(phone):
    from apps.customers.models import Customer

    matches = list(Customer.objects.filter(user__phone=phone, user__is_active=True).select_related("user")[:2])
    return matches[0] if len(matches) == 1 else None


def new_link_code(customer):
    WhatsAppLinkCode.objects.filter(customer=customer).delete()
    WhatsAppLinkCode.objects.filter(expires_at__lt=timezone.now()).delete()
    while True:
        code = f"{secrets.randbelow(900000) + 100000}"
        if not WhatsAppLinkCode.objects.filter(code=code).exists():
            break
    return WhatsAppLinkCode.objects.create(customer=customer, code=code, expires_at=timezone.now() + timedelta(minutes=30))


def _try_link_code(conv, text):
    m = re.fullmatch(r"(?:link\s*)?(\d{6})", text.strip(), re.I)
    if not m:
        return False
    # Guessing six-digit codes from one chat: after 5 wrong tries this number must wait an hour.
    tries = [t for t in conv.context.get("link_fails", []) if t > timezone.now().timestamp() - 3600]
    if len(tries) >= 5:
        send(conv, "Too many wrong codes. Please wait an hour, or ask us for help by sending *5*.")
        return True
    lc = WhatsAppLinkCode.objects.filter(code=m.group(1), expires_at__gte=timezone.now()).select_related("customer__user").first()
    if not lc:
        conv.context = {**conv.context, "link_fails": tries + [timezone.now().timestamp()]}
        conv.save(update_fields=["context"])
        if len(tries) + 1 >= 5:
            from apps.core.audit import audit

            audit("whatsapp.link_code_locked", category="security", metadata={"phone": conv.phone[-4:].rjust(len(conv.phone), "•")})
        send(conv, "That code isn't valid or has expired. Open the customer portal → Account → WhatsApp to get a new one.")
        return True
    conv.customer = lc.customer
    conv.state, conv.context = "menu", {k: v for k, v in conv.context.items() if k == "simulated"}
    conv.save()
    lc.delete()
    send(conv, f"✅ This number is now linked to account *{lc.customer.account_number}*.")
    send(conv, menu_text(conv))
    return True


# --------------------------------------------------------------------------- replies
def menu_text(conv):
    hello = f"Hi {_name(conv.customer)} 👋" if conv.customer else "Hi 👋"
    return (f"{hello} This is NetPilot. Reply with a number:\n\n"
            "1 · My plan & balance\n2 · Renew / pay with M-Pesa\n3 · Report a problem\n"
            "4 · Track my request or technician\n5 · Talk to a person\n\nSend *menu* anytime to come back here.")


def unlinked_text():
    return ("Hi 👋 This WhatsApp number isn't linked to a NetPilot account yet.\n\n"
            "To link it, sign in at " + _site() + "/portal, open *Account → WhatsApp* and send the code shown there.\n"
            "New to NetPilot? Sign up at " + _site() + "/join\n\nReply *5* to talk to a person.")


def plan_text(customer):
    from apps.subscriptions.services import home_subscription

    sub = home_subscription(customer)
    lines = [f"*Account:* {customer.account_number}"]
    if sub:
        lines += [f"*Plan:* {sub.package.name}", f"*Status:* {STATUS_WORDS.get(sub.status, sub.status)}"]
        if sub.expires_at:
            lines.append(f"*{'Expires' if sub.expires_at > timezone.now() else 'Expired'}:* {_when(sub.expires_at)}")
        lines.append(f"*Auto-renew:* {'on' if sub.auto_renew else 'off'}")
    else:
        lines.append("You don't have an internet plan yet. Choose one at " + _site() + "/portal/subscribe")
    lines.append(f"*Account balance:* {_money(customer.account_balance or 0)}")
    lines.append("\nReply *2* to renew, or *menu* for more options.")
    return "\n".join(lines)


def track_text(customer):
    from apps.support.models import InstallationRequest, Ticket, WorkOrder

    out = []
    for wo in (WorkOrder.objects.filter(customer=customer).exclude(status__in=["completed", "cancelled"])
               .select_related("technician").order_by("scheduled_start", "-created_at")[:3]):
        tech = wo.technician.get_full_name() if wo.technician else "not yet assigned"
        line = f"🔧 *{wo.number}* {wo.title}: {STATUS_WORDS.get(wo.status, wo.status)}. Technician: {tech}"
        if wo.scheduled_start:
            line += f". Visit: {_when(wo.scheduled_start)}"
        out.append(line)
    for t in Ticket.objects.filter(customer=customer).exclude(status__in=["resolved", "closed"]).order_by("-created_at")[:3]:
        out.append(f"🎫 *{t.number}* {t.subject}: {STATUS_WORDS.get(t.status, t.status)}")
    for i in (InstallationRequest.objects.filter(customer=customer)
              .exclude(status__in=["completed", "cancelled", "not_feasible"]).order_by("-created_at")[:2]):
        out.append(f"📡 Installation *{i.number}*: {STATUS_WORDS.get(i.status, i.get_status_display().lower())}")
    if not out:
        return "You have no open requests or technician visits right now. Reply *3* to report a problem."
    return "\n\n".join(out) + "\n\nReply *menu* for more options."


def _renew_target(customer):
    from apps.subscriptions.services import home_subscription

    pending = customer.subscriptions.filter(status="awaiting_payment").select_related("package").order_by("-created_at").first()
    return pending or home_subscription(customer)


def start_renew(conv):
    from apps.catalog.services import price_quote

    sub = _renew_target(conv.customer)
    if not sub:
        return send(conv, "You don't have a plan to renew yet. Choose one at " + _site() + "/portal/subscribe")
    amount = price_quote(sub.package, conv.customer)["total"]
    conv.state = "renew_confirm"
    conv.context.update({"renew_sub": sub.pk, "renew_amount": str(amount)})
    conv.save()
    what = "Pay for" if sub.status == "awaiting_payment" else "Renew"
    send(conv, f"{what} *{sub.package.name}* for *{_money(amount)}*?\n\n"
               f"Reply *YES* to get an M-Pesa prompt on {conv.phone}, or reply with another Safaricom number to pay from "
               "it. Reply *0* to cancel.")


def confirm_renew(conv, text):
    from apps.accounts.validators import validate_ke_phone
    from apps.payments.services import initiate_payment
    from apps.subscriptions.models import Subscription

    t = text.strip().lower()
    phone = None
    if t not in YES_WORDS:
        try:
            validate_ke_phone(text.strip())
            phone = normalize(text.strip())
        except Exception:  # noqa: BLE001
            return send(conv, "Reply *YES* to get the M-Pesa prompt, a Safaricom number to pay from, or *0* to cancel.")
    sub = Subscription.objects.filter(pk=conv.context.get("renew_sub"), customer=conv.customer).select_related("package").first()
    conv.state = "menu"
    conv.context.pop("renew_sub", None)
    conv.context.pop("renew_amount", None)
    conv.save()
    if not sub or sub.status == "cancelled":
        return send(conv, "That plan can't be renewed any more. Reply *2* to start again.")
    purpose = "subscription" if sub.status == "awaiting_payment" else "renewal"
    pay = initiate_payment(customer=conv.customer, purpose=purpose, subscription=sub, product=sub.package,
                           phone=phone or conv.phone, initiated_by=conv.customer.user,
                           idempotency_key=None, description="NetPilot renewal")
    if pay.status == "failed":
        return send(conv, f"Sorry, the M-Pesa prompt couldn't be sent: {pay.result_description or 'unknown error'}.\n"
                          "Please try again in a moment, or reply *5* to talk to a person.")
    conv.context["pending_payment"] = pay.reference
    conv.save(update_fields=["context", "updated_at"])
    if getattr(pay, "reused", False):
        return send(conv, "An M-Pesa prompt for this is already waiting on your phone — enter your PIN there. "
                          "I'll confirm here as soon as Safaricom does.")
    send(conv, f"📲 Check your phone and enter your M-Pesa PIN to pay {_money(pay.amount)}.\n"
               "I'll confirm here as soon as Safaricom does.")


def start_fault(conv):
    conv.state = "fault_category"
    conv.save()
    opts = "\n".join(f"{i} · {label}" for i, (_, label) in enumerate(FAULTS, 1))
    send(conv, f"Sorry you're having trouble. What's the problem?\n\n{opts}\n\nReply *0* to cancel.")


def pick_fault(conv, text):
    t = text.strip()
    if not t.isdigit() or not 1 <= int(t) <= len(FAULTS):
        return send(conv, f"Reply with a number from 1 to {len(FAULTS)}, or *0* to cancel.")
    conv.state = "fault_details"
    conv.context["fault"] = FAULTS[int(t) - 1][0]
    conv.save()
    send(conv, "Got it. In one message, tell us what's happening — for example since when, and which lights are on "
               "the router. Reply *0* to cancel.")


def file_fault(conv, text):
    from apps.subscriptions.services import home_subscription
    from apps.support.services import open_ticket

    category = conv.context.pop("fault", "other")
    label = dict(FAULTS).get(category, "Problem")
    t = open_ticket(customer=conv.customer, subject=f"{label} (reported on WhatsApp)", description=text.strip()[:4000],
                    category=category, channel="whatsapp", author=conv.customer.user,
                    subscription=home_subscription(conv.customer))
    conv.state, conv.ticket = "menu", t
    conv.save()
    msg = f"✅ Ticket *{t.number}* is open. Our team will get back to you"
    msg += f" by {_when(t.response_due_at)}." if t.response_due_at else " shortly."
    if t.network_incident_id:
        msg += ("\n\n⚠️ There's a known network issue in your area that our engineers are already fixing. "
                "We'll update you here.")
    send(conv, msg + "\n\nReply *4* anytime to check progress.")


def handover(conv):
    from .services import notify_staff

    conv.state = "handover"
    conv.save()
    send(conv, "Connecting you to our team 🙋 A person will reply here shortly. Send *menu* to go back to the "
               "automatic options at any time.")
    name = (conv.customer.user.get_full_name() if conv.customer else "") or conv.profile_name or "A customer"
    transaction.on_commit(lambda: notify_staff("support.manage", "whatsapp_handover", {"name": name, "phone": conv.phone}))


# --------------------------------------------------------------------------- the conversation engine
def handle_text(conv, text):
    t = (text or "").strip()
    low = t.lower()
    if conv.state == "handover":
        if low in ("menu", "0"):
            conv.state, conv.assigned_to = "menu", None
            conv.save()
            return send(conv, menu_text(conv) if conv.customer else unlinked_text())
        return None  # a staff member answers from the inbox
    if not conv.customer:
        if _try_link_code(conv, t):
            return None
        if CHOICE_WORDS.get(low) == "human":
            return handover(conv)
        return send(conv, unlinked_text())
    if low in RESET_WORDS:
        conv.state = "menu"
        for k in ("renew_sub", "renew_amount", "fault"):
            conv.context.pop(k, None)
        conv.save()
        return send(conv, menu_text(conv))
    if conv.state == "renew_confirm":
        return confirm_renew(conv, t)
    if conv.state == "fault_category":
        return pick_fault(conv, t)
    if conv.state == "fault_details":
        if len(t) < 3:
            return send(conv, "Please describe the problem in a few words, or reply *0* to cancel.")
        return file_fault(conv, t)
    if _try_link_code(conv, t):
        return None
    choice = CHOICE_WORDS.get(low)
    if choice == "plan":
        return send(conv, plan_text(conv.customer))
    if choice == "renew":
        return start_renew(conv)
    if choice == "fault":
        return start_fault(conv)
    if choice == "track":
        return send(conv, track_text(conv.customer))
    if choice == "human":
        return handover(conv)
    send(conv, "Sorry, I didn't get that. " + menu_text(conv))


@transaction.atomic
def receive(phone, text, *, wa_id="", profile_name="", simulate=False):
    """Record an inbound message and answer it. Returns the conversation."""
    phone = normalize(phone)
    conv, created = WhatsAppConversation.objects.select_for_update().get_or_create(phone=phone)
    if wa_id and WhatsAppMessage.objects.filter(conversation=conv, direction="in", wa_id=wa_id).exists():
        return conv  # WhatsApp retries deliveries: answer each message once
    now = timezone.now()
    if simulate:
        conv.context["simulated"] = True  # replies are recorded but never sent to the real number
    else:
        conv.context.pop("simulated", None)
    if profile_name:
        conv.profile_name = profile_name[:120]
    if conv.customer_id is None:
        conv.customer = find_customer(phone)
    conv.last_inbound_at = conv.last_message_at = now
    if conv.state in ("handover", "closed"):
        conv.unread += 1
    if conv.state == "closed":
        conv.state = "menu"
    conv.save()
    WhatsAppMessage.objects.create(conversation=conv, direction="in", body=text or "", wa_id=wa_id, status="received")
    try:
        handle_text(conv, text)
    except Exception:  # noqa: BLE001
        logger.exception("WhatsApp bot failed for %s", phone[-4:])
        send(conv, "Sorry, something went wrong on our side. Reply *5* to talk to a person.")
    return conv


def payment_update(pay):
    """Tell the customer on WhatsApp how a payment they started there ended."""
    conv = WhatsAppConversation.objects.filter(context__pending_payment=pay.reference).first()
    if not conv:
        return
    conv.context.pop("pending_payment", None)
    conv.save(update_fields=["context", "updated_at"])
    if pay.status == "completed":
        sub = pay.subscription
        extra = f" Your *{sub.package.name}* plan runs until {_when(sub.expires_at)}." if sub and sub.expires_at else ""
        send(conv, f"✅ Payment received: {_money(pay.amount)}, M-Pesa receipt *{pay.mpesa_receipt or pay.reference}*.{extra}")
    else:
        send(conv, f"❌ The M-Pesa payment didn't go through ({pay.result_description or 'cancelled'}). "
                   "Nothing was charged. Reply *2* to try again.")
