"""Phone/desktop notifications for the installable NetPilot app (web push, free — no SMS cost).

Keys: WEBPUSH_VAPID_PRIVATE_KEY / WEBPUSH_VAPID_PUBLIC_KEY in the server settings if given; otherwise NetPilot makes a
key pair once and keeps the private half encrypted in its own settings, so push works with no setup."""
import base64
import json
import logging

from django.conf import settings
from django.db import transaction

logger = logging.getLogger("netpilot.push")


def _b64url(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


@transaction.atomic
def keys():
    """(public key for the browser, private key PEM for sending)."""
    pub, priv = getattr(settings, "WEBPUSH_VAPID_PUBLIC_KEY", ""), getattr(settings, "WEBPUSH_VAPID_PRIVATE_KEY", "")
    if pub and priv:
        return pub, priv
    from apps.core.crypto import decrypt_value, encrypt_value
    from apps.core.models import SystemSetting

    row = SystemSetting.objects.select_for_update().filter(key="push.vapid").first()
    if row and isinstance(row.value, dict) and row.value.get("public"):
        try:
            return row.value["public"], decrypt_value(row.value["private"])
        except ValueError:
            logger.warning("Stored push key can't be read (encryption key changed); making a new one")
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    priv = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()
    pub = _b64url(key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
    SystemSetting.objects.update_or_create(key="push.vapid", defaults={
        "category": "notifications", "value": {"public": pub, "private": encrypt_value(priv)},
        "description": "Key pair for app notifications (private half encrypted)"})
    return pub, priv


def send(user, title, body, url="/"):
    """Send to every device the user turned notifications on for. Dead subscriptions are removed."""
    try:
        from pywebpush import WebPushException, webpush
    except ImportError:
        return {"status": "skipped", "error": "pywebpush not installed"}
    subs = list(user.push_subscriptions.all())
    if not subs:
        return {"status": "skipped", "error": "No device has notifications turned on"}
    _, priv = keys()
    payload = json.dumps({"title": title[:120], "body": body[:400], "url": url})
    sent = 0
    errors = []
    for sub in subs:
        try:
            webpush(subscription_info={"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
                    data=payload, vapid_private_key=priv, ttl=86400,
                    vapid_claims={"sub": f"mailto:{settings.DEFAULT_FROM_EMAIL}"}, timeout=10)
            sent += 1
        except WebPushException as exc:
            code = getattr(getattr(exc, "response", None), "status_code", None)
            if code in (404, 410):
                sub.delete()  # the phone uninstalled the app or turned notifications off
            else:
                errors.append(str(exc)[:120])
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc)[:120])
    if sent:
        return {"status": "sent"}
    return {"status": "failed" if errors else "skipped", "error": "; ".join(errors)[:255]}
