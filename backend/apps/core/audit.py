from .middleware import client_ip, get_request
from .models import AuditLog


SECRET_WORDS = ("password", "secret", "token", "community", "api_key", "apikey", "passphrase", "private_key")
SECRET_EXACT = {"pin", "mpin", "otp", "code_hash"}


def redact(data):
    """Hide secret values (passwords, tokens, SNMP communities…) before they are written to the audit log."""
    if isinstance(data, dict):
        return {k: ("***" if (any(w in str(k).lower() for w in SECRET_WORDS) or str(k).lower() in SECRET_EXACT) and v not in ("", None) and not isinstance(v, bool) else redact(v)) for k, v in data.items()}
    if isinstance(data, list):
        return [redact(x) for x in data]
    return data


def audit(action, *, category="general", target=None, actor=None, changes=None, metadata=None, request=None):
    """Write an immutable audit entry. Safe to call from views, services and tasks."""
    request = request or get_request()
    if actor is None and request is not None and getattr(request, "user", None) and request.user.is_authenticated:
        actor = request.user
    log = AuditLog.objects.create(
        actor=actor if (actor and getattr(actor, "pk", None)) else None,
        actor_label=(getattr(actor, "email", "") or str(actor or "system"))[:150],
        category=category,
        action=action,
        target_type=target._meta.label if target is not None else "",
        target_id=str(getattr(target, "pk", "")) if target is not None else "",
        target_repr=str(target)[:255] if target is not None else "",
        changes=redact(changes or {}),
        metadata=redact(metadata or {}),
        ip_address=client_ip(request),
        user_agent=(request.META.get("HTTP_USER_AGENT", "")[:255] if request else ""),
    )
    from .security_alerts import raise_from_audit

    raise_from_audit(log)
    return log
