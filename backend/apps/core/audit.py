from .middleware import client_ip, get_request
from .models import AuditLog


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
        changes=changes or {},
        metadata=metadata or {},
        ip_address=client_ip(request),
        user_agent=(request.META.get("HTTP_USER_AGENT", "")[:255] if request else ""),
    )
    from .security_alerts import raise_from_audit

    raise_from_audit(log)
    return log
