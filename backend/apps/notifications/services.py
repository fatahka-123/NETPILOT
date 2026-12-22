import logging
import string

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .defaults import CATEGORY, DEFAULTS
from .models import Notification, NotificationDelivery, NotificationPreference, NotificationTemplate

logger = logging.getLogger("netpilot.notifications")


class _SafeDict(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def render(code, channel, language, context):
    tpl = (NotificationTemplate.objects.filter(code=code, channel=channel, language=language, is_active=True).first()
           or NotificationTemplate.objects.filter(code=code, channel=channel, language="en", is_active=True).first())
    if tpl:
        subject, body, wa = tpl.subject, tpl.body, tpl.whatsapp_template_name
    else:
        d = DEFAULTS.get(code) or DEFAULTS["generic"]
        subject, body = d.get(language) or d["en"]
        wa = ""
    ctx = _SafeDict({"renew_link": "", "login_link": "", **{k: ("" if v is None else v) for k, v in (context or {}).items()}})
    fmt = string.Formatter()
    return fmt.vformat(subject, (), ctx), fmt.vformat(body, (), ctx), wa


def notify(user, code, context=None, channels=None):
    """Queue a notification on the requested channels, respecting user preferences."""
    if user is None or not getattr(user, "pk", None):
        return []
    channels = list(channels or ["in_app", "sms", "email", "push"])
    try:
        from apps.ops.extras import apply_channel_policy, code_disabled

        if code_disabled(code):
            channels = [c for c in channels if c in ("in_app",)]  # switched off in Auto notifications: no SMS/WhatsApp/email
        channels = apply_channel_policy(channels)
    except Exception:  # noqa: BLE001 — settings unreadable: send as asked
        pass
    prefs, _ = NotificationPreference.objects.get_or_create(user=user)
    category = CATEGORY.get(code, "account")
    lang = getattr(user, "language", "en") or "en"
    created = []
    for ch in channels:
        subject, body, wa_tpl = render(code, ch, lang, context)
        if ch == "in_app":
            created.append(Notification.objects.create(user=user, code=code, category=category, title=subject, body=body))
            from apps.core.consumers import broadcast

            broadcast(f"user-{user.pk}", {"type": "notification", "title": subject, "body": body})
            continue
        enabled = {"email": prefs.email_enabled, "sms": prefs.sms_enabled, "whatsapp": prefs.whatsapp_enabled,
                   "push": prefs.push_enabled, "telegram": bool(prefs.telegram_chat_id)}.get(ch, True)
        if category == "marketing" and not (prefs.marketing_enabled and user.marketing_consent):
            enabled = False
        if category in prefs.muted_categories and category not in ("security", "billing"):
            enabled = False
        if ch == "push":
            # Only for phones/computers where the app is installed and notifications were allowed.
            dest = f"{user.push_subscriptions.count()} device(s)" if user.push_subscriptions.exists() else ""
            if not dest:
                continue  # nothing to record: this person hasn't installed the app / allowed notifications
        else:
            dest = (user.email if ch == "email" else user.phone if ch in ("sms", "whatsapp")
                    else prefs.telegram_chat_id if ch == "telegram" else str(user.pk))
        d = NotificationDelivery.objects.create(user=user, channel=ch, code=code, destination=dest or "", subject=subject,
                                                body=body, status="queued" if (enabled and dest) else "skipped",
                                                error="" if enabled else "Disabled by user preferences")
        if d.status == "queued":
            d.__wa_template = wa_tpl
            if ch in ("sms", "email", "whatsapp", "push", "telegram") and getattr(settings, "NETPILOT_ASYNC_DELIVERY", False):
                # Sent in the background right after the change is saved: nothing (an M-Pesa confirmation, a sign-up)
                # waits for an SMS or email provider. dispatch_pending retries anything that fails.
                transaction.on_commit(lambda pk=d.pk, tpl=wa_tpl: _send_in_background(pk, tpl))
            else:
                deliver(d)
        created.append(d)
    return created


_executor = None


def _send_in_background(pk, wa_tpl=""):
    global _executor
    if _executor is None:
        from concurrent.futures import ThreadPoolExecutor

        _executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="np-send")

    def run():
        from django.db import close_old_connections

        try:
            d = NotificationDelivery.objects.filter(pk=pk, status="queued").first()
            if d:
                d.__wa_template = wa_tpl
                deliver(d)
        except Exception:  # noqa: BLE001 — retried by dispatch_pending
            logger.exception("background delivery %s failed", pk)
        finally:
            close_old_connections()

    _executor.submit(run)


def deliver(d):
    from . import providers

    d.attempts += 1
    try:
        if d.channel == "sms":
            r = providers.send_sms(d.destination, d.body)
        elif d.channel == "whatsapp":
            r = providers.send_whatsapp(d.destination, d.body, getattr(d, "__wa_template", ""))
        elif d.channel == "email":
            # Email uses Django's EMAIL_BACKEND (console backend in development = nothing leaves the server).
            r = providers.send_email(d.destination, d.subject, d.body)
        elif d.channel == "push":
            r = providers.send_push(d.user, d.subject, d.body)
        elif d.channel == "telegram":
            from .telegram import send_telegram

            r = send_telegram(d.destination, d.body)
        else:
            r = {"status": "skipped"}
        d.status = r.get("status", "sent")
        d.provider_message_id = r.get("id", "")[:120]
        d.error = r.get("error", "")[:255]
        d.sent_at = timezone.now()
    except Exception as exc:  # noqa: BLE001
        d.status = "failed" if d.attempts >= 3 else "queued"
        d.error = str(exc)[:255]
        logger.warning("delivery %s failed: %s", d.pk, exc)
    d.save()
    return d


def notify_staff(permission_code, code, context=None, channels=("in_app",)):
    from apps.accounts.models import User
    from apps.accounts.rbac import STAFF_ROLES

    for u in User.objects.filter(is_active=True, role__in=STAFF_ROLES):
        if u.has_code(permission_code):
            notify(u, code, context, list(channels))


def segment_users(broadcast):
    from apps.accounts.models import User

    qs = User.objects.filter(is_active=True, customer__isnull=False)
    seg = broadcast.segment
    if seg == "active":
        qs = qs.filter(customer__subscriptions__status="active")
    elif seg == "expired":
        qs = qs.filter(customer__status="expired")
    elif seg in ("residential", "business"):
        qs = qs.filter(customer__customer_type=seg)
    elif seg == "zone" and broadcast.zone_id:
        qs = qs.filter(customer__coverage_zone=broadcast.zone_id)
    elif seg == "expiring_soon":
        from datetime import timedelta

        qs = qs.filter(customer__subscriptions__status="active",
                       customer__subscriptions__expires_at__lte=timezone.now() + timedelta(days=3))
    if broadcast.is_marketing:
        qs = qs.filter(marketing_consent=True)
    return qs.distinct()


def send_broadcast(broadcast):
    if broadcast.is_marketing and broadcast.status != "approved":
        from rest_framework.exceptions import ValidationError

        raise ValidationError("Marketing broadcasts must be approved before sending.")
    broadcast.status = "sending"
    broadcast.save(update_fields=["status"])
    n = 0
    for u in segment_users(broadcast):
        notify(u, "new_offer" if broadcast.is_marketing else "generic", {"title": broadcast.title, "body": broadcast.body},
               channels=broadcast.channels or ["in_app"])
        n += 1
    broadcast.recipients, broadcast.status, broadcast.sent_at = n, "sent", timezone.now()
    broadcast.save()
    return n
