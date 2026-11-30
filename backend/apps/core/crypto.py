"""Encryption at rest for integration secrets (router passwords, API keys)."""
import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


def _fernet():
    key = settings.NETPILOT_FIELD_ENCRYPTION_KEY
    if not key:
        # Derive a stable key from SECRET_KEY in development only.
        if getattr(settings, "ENVIRONMENT", "development") == "production":
            raise RuntimeError("NETPILOT_FIELD_ENCRYPTION_KEY must be set in production")
        key = base64.urlsafe_b64encode(hashlib.sha256(settings.SECRET_KEY.encode()).digest()).decode()
    raw = key.encode() if isinstance(key, str) else key
    try:
        return Fernet(raw)
    except ValueError:
        # Accept any high-entropy secret (e.g. a platform-generated value) by deriving a Fernet key from it.
        return Fernet(base64.urlsafe_b64encode(hashlib.sha256(raw).digest()))


def encrypt_value(plain: str) -> str:
    if plain is None or plain == "":
        return ""
    return _fernet().encrypt(plain.encode()).decode()


def decrypt_value(token: str) -> str:
    if not token:
        return ""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise ValueError("Unable to decrypt secret — encryption key changed?") from exc
