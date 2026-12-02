"""WhatsApp Business (Meta Cloud API) settings: the saved configuration wins, the server environment fills gaps.

Non-secret values (phone number ID, business number) live in IntegrationConfig.config; the access token and app
secret are encrypted in IntegrationConfig.secrets and never returned to the browser.
"""
import hashlib
import hmac

from django.conf import settings

from apps.core.integrations import integration_mode
from apps.core.models import IntegrationConfig

GRAPH = "https://graph.facebook.com/v20.0"
SECRET_FIELDS = ("access_token", "app_secret")
CONFIG_FIELDS = ("phone_number_id", "business_number", "verify_token")
ENV_NAMES = {"access_token": "ACCESS_TOKEN", "app_secret": "APP_SECRET", "phone_number_id": "PHONE_NUMBER_ID",
             "business_number": "BUSINESS_NUMBER", "verify_token": "VERIFY_TOKEN"}


def get_config(create=False):
    cfg = IntegrationConfig.objects.filter(kind="whatsapp").order_by("-updated_at").first()
    if cfg is None and create:
        cfg = IntegrationConfig.objects.create(kind="whatsapp", name="WhatsApp Business", mode="demo")
    return cfg


def default_verify_token():
    """Stable verify token derived from the server secret, used when none was set: survives database resets."""
    return hmac.new(settings.SECRET_KEY.encode(), b"netpilot-whatsapp-verify", hashlib.sha256).hexdigest()[:32]


def resolve():
    cfg = get_config()
    conf = (cfg.config if cfg else {}) or {}
    sec = (cfg.secrets if cfg else {}) or {}
    env = getattr(settings, "WHATSAPP", {}) or {}
    out = {"mode": integration_mode("whatsapp")}
    for f in SECRET_FIELDS:
        out[f] = sec.get(f) or env.get(ENV_NAMES[f], "")
    for f in CONFIG_FIELDS:
        out[f] = conf.get(f) or env.get(ENV_NAMES[f], "")
    out["verify_token"] = out["verify_token"] or default_verify_token()
    from apps.accounts.validators import normalize_ke_phone

    digits = "".join(ch for ch in str(out["business_number"]) if ch.isdigit())
    out["business_number"] = normalize_ke_phone(digits) if digits else ""  # wa.me needs 2547…, not 07…
    return out


def webhook_url():
    return f"{settings.PUBLIC_SITE_URL.rstrip('/')}/api/v1/notifications/whatsapp/webhook/"


def chat_link(text=""):
    """wa.me link to the business number, optionally with a pre-filled message."""
    from urllib.parse import quote

    num = resolve()["business_number"]
    if not num:
        return ""
    return f"https://wa.me/{num}" + (f"?text={quote(text)}" if text else "")


def valid_signature(raw_body: bytes, header: str) -> bool:
    secret = resolve()["app_secret"]
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.split("=", 1)[1])
