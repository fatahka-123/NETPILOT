"""Telegram: a free bot the ISP creates in Telegram (@BotFather). Customers connect once by opening a personal link
(t.me/<bot>?start=<code>); after that reminders and messages can go to them on Telegram.

The bot token is encrypted in IntegrationConfig.secrets and never returned to the browser. In demo mode nothing leaves
NetPilot and deliveries are marked 'simulated'.
"""
import hashlib
import hmac
import logging

import requests
from django.conf import settings

from apps.core.exceptions import IntegrationError
from apps.core.integrations import logged_call
from apps.core.models import IntegrationConfig

logger = logging.getLogger("netpilot.notifications")
API = "https://api.telegram.org"


def get_config(create=False):
    cfg = IntegrationConfig.objects.filter(kind="telegram").order_by("-updated_at").first()
    if cfg is None and create:
        cfg = IntegrationConfig.objects.create(kind="telegram", name="Telegram bot", mode="demo")
    return cfg


def resolve():
    cfg = get_config()
    conf, sec = ((cfg.config if cfg else {}) or {}), ((cfg.secrets if cfg else {}) or {})
    return {"mode": cfg.mode if cfg else "demo", "bot_token": sec.get("bot_token", ""),
            "bot_username": conf.get("bot_username", "")}


def webhook_secret():
    return hmac.new(settings.SECRET_KEY.encode(), b"netpilot-telegram-webhook", hashlib.sha256).hexdigest()[:40]


def webhook_url():
    return f"{settings.PUBLIC_SITE_URL.rstrip('/')}/api/v1/notifications/telegram/webhook/"


# ------------------------------------------------------------------------------------------------ connecting a person
def _sig(user_pk):
    return hmac.new(settings.SECRET_KEY.encode(), f"np-telegram-{user_pk}".encode(), hashlib.sha256).hexdigest()[:20]


def start_code(user):
    """The code in the person's connect link (Telegram allows letters, digits, _ and -; at most 64)."""
    return f"{user.pk}-{_sig(user.pk)}"


def user_for_code(code):
    from apps.accounts.models import User

    pk, _, sig = str(code or "").partition("-")
    if not pk.isdigit() or not hmac.compare_digest(sig, _sig(int(pk))):
        return None
    return User.objects.filter(pk=int(pk), is_active=True).first()


def connect_link(user):
    name = resolve()["bot_username"]
    return f"https://t.me/{name}?start={start_code(user)}" if name else ""


def chat_id_for(user):
    prefs = getattr(user, "notification_prefs", None)
    return (prefs.telegram_chat_id if prefs else "") or ""


# ------------------------------------------------------------------------------------------------ sending
def _api(token, method, **payload):
    resp = requests.post(f"{API}/bot{token}/{method}", json=payload, timeout=20)
    data = resp.json() if resp.content else {}
    if not data.get("ok"):
        raise IntegrationError(f"Telegram: {data.get('description') or resp.status_code}", kind="telegram",
                               retryable=resp.status_code >= 500)
    return data.get("result")


def send_telegram(chat_id, text):
    conf = resolve()
    if conf["mode"] == "demo":
        return {"status": "simulated"}
    if conf["mode"] == "disabled":
        raise IntegrationError("Telegram disabled", kind="telegram", retryable=False)
    if not conf["bot_token"]:
        raise IntegrationError("Telegram bot token not set", kind="telegram", retryable=False)
    with logged_call("telegram", "send", mode=conf["mode"], request_summary={"to": str(chat_id)[-4:]}) as rec:
        res = _api(conf["bot_token"], "sendMessage", chat_id=chat_id, text=text[:4000], disable_web_page_preview=True)
        rec["response"] = {"ok": True}
        return {"status": "sent", "id": str((res or {}).get("message_id", ""))}


def check_bot(token):
    """Who the bot is (its @username), or an error the owner can act on."""
    me = _api(token, "getMe")
    return (me or {}).get("username", "")


def set_webhook(token):
    return _api(token, "setWebhook", url=webhook_url(), secret_token=webhook_secret(), allowed_updates=["message"])


# ------------------------------------------------------------------------------------------------ incoming
def handle_update(update):
    """A message to the bot: /start <code> connects that Telegram chat to the person; /stop disconnects it."""
    from .models import NotificationPreference

    msg = (update or {}).get("message") or {}
    chat = (msg.get("chat") or {}).get("id")
    text = (msg.get("text") or "").strip()
    if not chat or not text:
        return None
    reply = None
    if text.startswith("/start"):
        user = user_for_code(text[6:].strip())
        if user:
            NotificationPreference.objects.filter(telegram_chat_id=str(chat)).exclude(user=user).update(telegram_chat_id="")
            prefs, _ = NotificationPreference.objects.get_or_create(user=user)
            prefs.telegram_chat_id = str(chat)
            prefs.save(update_fields=["telegram_chat_id", "updated_at"])
            reply = (f"Hello {user.first_name or 'there'}! Telegram is now connected to your internet account. "
                     "Payment reminders and messages from us will come here. Send /stop to switch them off.")
        else:
            reply = "Please open the connect link your internet provider sent you, so we know which account is yours."
    elif text.startswith("/stop"):
        NotificationPreference.objects.filter(telegram_chat_id=str(chat)).update(telegram_chat_id="")
        reply = "Done: we won't send messages here any more. Open your connect link again to switch them back on."
    if reply:
        try:
            conf = resolve()
            if conf["mode"] != "demo" and conf["bot_token"]:
                _api(conf["bot_token"], "sendMessage", chat_id=chat, text=reply)
        except Exception as exc:  # noqa: BLE001
            logger.info("telegram reply failed: %s", exc)
    return reply
