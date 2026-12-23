"""Keeping customers paying: renewal reminders, the expiring-soon list, the win-back list, "Renew now" (M-Pesa request
to the customer's phone) and each customer's service state (online, plan end, data this month).

Nobody gets internet from any of this without paying: reminders carry the customer's own renew link, and "Renew now"
only asks the customer to pay on their phone.
"""
from datetime import timedelta

from django.db.models import Exists, OuterRef, Q, Sum
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.audit import audit

LIVE = ("active", "grace")
CHANNELS = ("whatsapp", "sms", "telegram")
DEFAULT_TEXT = {
    "expiring": "Hi {name}, your {plan} internet ends {date}. Renew now (KES {price}) to stay connected: {link}",
    "winback": "Hi {name}, we miss you! Your {plan} internet ended {date}. Renew (KES {price}) and you're back online "
               "in a minute: {link}",
    "expired": "Hi {name}, your {plan} internet ended {date}. Renew (KES {price}) to get back online: {link}",
}


def _need(user, *codes):
    if not any(user.has_code(c) for c in codes):
        raise PermissionDenied("You don't have access to this.")


def _local(dt):
    return timezone.localtime(dt).strftime("%a %d %b, %H:%M") if dt else ""


def _last_reminders(sub_ids):
    from apps.subscriptions.models import SubscriptionEvent

    out = {}
    for e in (SubscriptionEvent.objects.filter(subscription_id__in=sub_ids, event="reminder_sent")
              .order_by("-created_at", "-pk").values("subscription_id", "created_at", "detail")):
        out.setdefault(e["subscription_id"], {"at": e["created_at"], "channel": (e["detail"] or {}).get("channel", "")})
    return out


def _telegram_users(user_ids):
    from apps.notifications.models import NotificationPreference

    return set(NotificationPreference.objects.filter(user_id__in=user_ids).exclude(telegram_chat_id="")
               .values_list("user_id", flat=True))


def _row(s, reminders, tg):
    c = s.customer
    r = reminders.get(s.pk) or {}
    return {"id": s.pk, "customer_id": c.pk, "customer": c.display_name, "account": c.account_number,
            "phone": c.user.phone, "plan": s.package.name, "price": s.package.price, "status": s.status,
            "expires_at": s.expires_at, "last_reminded_at": r.get("at"), "last_reminded_by": r.get("channel", ""),
            "telegram": c.user_id in tg}


def expiring(days=3):
    """Plans ending within the next `days` days (still running)."""
    from apps.subscriptions.models import Subscription

    days = max(1, min(int(days or 3), 30))
    now = timezone.now()
    subs = list(Subscription.objects.filter(status__in=LIVE, package__category="internet", expires_at__gte=now,
                                            expires_at__lte=now + timedelta(days=days))
                .select_related("customer__user", "package").order_by("expires_at")[:1000])
    rem, tg = _last_reminders([s.pk for s in subs]), _telegram_users([s.customer.user_id for s in subs])
    return [{**_row(s, rem, tg), "hours_left": round((s.expires_at - now).total_seconds() / 3600, 1)} for s in subs]


def winback(days=30):
    """Customers whose plan ended in the last `days` days and who haven't renewed (latest ended plan each)."""
    from apps.subscriptions.models import Subscription

    days = max(1, min(int(days or 30), 365))
    now = timezone.now()
    renewed = Subscription.objects.filter(customer=OuterRef("customer"), package__category="internet",
                                          status__in=LIVE + ("pending", "pending_installation"))
    latest = {}
    for s in (Subscription.objects.filter(status="expired", package__category="internet",
                                          expires_at__gte=now - timedelta(days=days), expires_at__lte=now)
              .filter(~Exists(renewed)).select_related("customer__user", "package").order_by("-expires_at")[:3000]):
        latest.setdefault(s.customer_id, s)  # each customer's most recently ended plan
    subs = list(latest.values())[:1000]
    rem, tg = _last_reminders([s.pk for s in subs]), _telegram_users([s.customer.user_id for s in subs])
    return [{**_row(s, rem, tg), "days_since": (now - s.expires_at).days} for s in subs]


def remind(sub_ids, channel, text, by, kind="expiring"):
    """Send each subscription's customer a reminder with their own renew link on WhatsApp, SMS or Telegram."""
    from apps.notifications.models import NotificationDelivery
    from apps.notifications.services import deliver
    from apps.notifications.telegram import chat_id_for
    from apps.subscriptions.models import Subscription
    from apps.subscriptions.services import log

    from .extras import renew_link

    if by is not None:  # None = NetPilot's own automatic renew links
        _need(by, "customers.manage", "notifications.manage", "subscriptions.manage")
    if channel not in CHANNELS:
        raise ValidationError({"channel": "Choose WhatsApp, SMS or Telegram."})
    ids = [int(i) for i in (sub_ids or []) if str(i).isdigit()][:1000]
    if not ids:
        raise ValidationError("Tick at least one customer.")
    text = (text or "").strip() or DEFAULT_TEXT.get(kind, DEFAULT_TEXT["expiring"])
    if "{link}" not in text:
        text += " {link}"
    out = {"sent": 0, "failed": 0, "skipped": 0, "problems": []}
    for s in Subscription.objects.filter(pk__in=ids).select_related("customer__user", "package"):
        c = s.customer
        dest = chat_id_for(c.user) if channel == "telegram" else c.user.phone
        if not dest:
            out["skipped"] += 1
            out["problems"].append(f"{c.display_name}: {'not connected to Telegram yet' if channel == 'telegram' else 'no phone number'}")
            continue
        body = (text.replace("{name}", c.user.first_name or c.display_name).replace("{plan}", s.package.name)
                .replace("{price}", f"{s.package.price:,.0f}").replace("{date}", _local(s.expires_at))
                .replace("{account}", c.account_number).replace("{link}", renew_link(s)))[:1000]
        d = NotificationDelivery.objects.create(user=c.user, channel=channel, code=f"renewal_{kind}", destination=dest,
                                                subject="Renew your internet", body=body, status="queued")
        d = deliver(d)
        if d.status in ("sent", "simulated", "delivered"):
            out["sent"] += 1
            log(s, "reminder_sent", actor=by, channel=channel, kind=kind)
        else:
            out["failed"] += 1
            out["problems"].append(f"{c.display_name}: {d.error or d.status}"[:160])
    audit("renewals.reminders_sent", category="customer", actor=by,
          metadata={"kind": kind, "channel": channel, "sent": out["sent"], "failed": out["failed"], "skipped": out["skipped"]})
    out["problems"] = out["problems"][:20]
    return out


def renew_now(sub_id, by):
    """Ask the customer to pay for the same plan with an M-Pesa request on their phone (they enter their PIN)."""
    from apps.subscriptions.models import Subscription

    from .extras import renew_pay, renew_token

    _need(by, "subscriptions.manage", "payments.manage", "customers.manage")
    s = Subscription.objects.select_related("customer__user", "package").filter(pk=sub_id).first()
    if not s:
        raise ValidationError("Plan not found.")
    if s.status not in ("expired",) + LIVE:
        raise ValidationError("Only running or expired plans can be renewed.")
    pay = renew_pay(renew_token(s))
    audit("renewals.renew_now", category="subscription", target=s, actor=by, metadata={"payment": getattr(pay, "pk", None)})
    return {"payment": getattr(pay, "pk", None), "status": getattr(pay, "status", ""),
            "phone": s.customer.user.phone,
            "detail": f"An M-Pesa request for KES {s.package.price:,.0f} was sent to {s.customer.user.phone}. "
                      "The plan renews as soon as they enter their PIN."}


# ------------------------------------------------------------------------------------------------ service state
PRESENCE_KEY = "presence.checked_at"


def record_presence(router, names):
    """Who is online on this router right now (from the 5-minute session check)."""
    from apps.network.models import PPPoEAccount

    if names:
        PPPoEAccount.objects.filter(username__in=list(names)).update(last_online_at=timezone.now())


def mark_presence_checked():
    from apps.core.models import SystemSetting

    SystemSetting.objects.update_or_create(key=PRESENCE_KEY, defaults={"value": timezone.now().isoformat(),
                                                                       "category": "network"})


def _presence_checked_at():
    from datetime import datetime

    from apps.core.models import SystemSetting

    v = SystemSetting.objects.filter(key=PRESENCE_KEY).values_list("value", flat=True).first()
    try:
        return datetime.fromisoformat(str(v)) if v else None
    except ValueError:
        return None


def service_states(customer_ids):
    """For each customer: connection (online / offline since / unknown), plan state and end, data used this month."""
    from apps.network.models import PPPoEAccount, UsageRecord
    from apps.subscriptions.models import Subscription

    ids = list(customer_ids)
    if not ids:
        return {}
    now = timezone.now()
    checked = _presence_checked_at()
    month = timezone.localtime(now).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    latest = {}
    for s in (Subscription.objects.filter(customer_id__in=ids, package__category="internet")
              .exclude(status__in=("cancelled",)).select_related("package").order_by("customer_id", "-created_at")):
        cur = latest.get(s.customer_id)
        rank = 0 if s.status in LIVE else 1 if s.status in ("suspended", "pending", "pending_installation", "awaiting_payment") else 2
        if cur is None or rank < cur[0]:
            latest[s.customer_id] = (rank, s)
    seen = {}
    for a in PPPoEAccount.objects.filter(subscription__customer_id__in=ids).values("subscription__customer_id", "last_online_at"):
        t = a["last_online_at"]
        if t and (seen.get(a["subscription__customer_id"]) is None or t > seen[a["subscription__customer_id"]]):
            seen[a["subscription__customer_id"]] = t
    has_login = set(PPPoEAccount.objects.filter(subscription__customer_id__in=ids).values_list("subscription__customer_id", flat=True))
    usage = {r["subscription__customer_id"]: int((r["d"] or 0) + (r["u"] or 0)) for r in
             UsageRecord.objects.filter(subscription__customer_id__in=ids, period_start__gte=month)
             .values("subscription__customer_id").annotate(d=Sum("bytes_in"), u=Sum("bytes_out"))}
    out = {}
    for cid in ids:
        sub = (latest.get(cid) or (None, None))[1]
        last = seen.get(cid)
        if cid not in has_login or not checked:
            conn = "unknown"
        elif last and last >= checked - timedelta(minutes=1):
            conn = "online"
        else:
            conn = "offline"
        days_left = None
        if sub and sub.expires_at:
            days_left = round((sub.expires_at - now).total_seconds() / 86400, 1)
        out[cid] = {"connection": conn, "last_online_at": last, "plan": sub.package.name if sub else "",
                    "plan_status": sub.status if sub else "none", "plan_ends_at": sub.expires_at if sub else None,
                    "days_left": days_left, "month_bytes": usage.get(cid, 0), "subscription_id": sub.pk if sub else None}
    return out


def map_points():
    """Customers' locations (only where they agreed to GPS) with their service state, for the coloured map."""
    from apps.customers.models import ServiceLocation

    locs = list(ServiceLocation.objects.filter(latitude__isnull=False, longitude__isnull=False)
                .select_related("customer__user")[:3000])
    states = service_states({l.customer_id for l in locs})
    pts = []
    for l in locs:
        st = states.get(l.customer_id) or {}
        ps = st.get("plan_status", "none")
        color = ("expired" if ps in ("expired", "suspended") else "noplan" if ps in ("none", "pending", "pending_installation",
                 "awaiting_payment") else st.get("connection", "unknown"))
        pts.append({"lat": float(l.latitude), "lng": float(l.longitude), "customer_id": l.customer_id,
                    "name": l.customer.display_name, "account": l.customer.account_number,
                    "address": l.address_line, "plan": st.get("plan", ""), "status": color,
                    "last_online_at": st.get("last_online_at")})
    return pts
