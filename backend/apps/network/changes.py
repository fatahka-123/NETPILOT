"""Approval-gated configuration changes with rollback."""
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.audit import audit

from . import mikrotik

SUPPORTED = {
    # change_type: (client method, payload keys, rollback builder)
    "ensure_ppp_profile": ("ensure_ppp_profile", ["name", "rate_limit"]),
    "ensure_hotspot_profile": ("ensure_hotspot_profile", ["name", "rate_limit", "shared_users"]),
    "disable_ppp_secret": ("set_ppp_secret_disabled", ["username", "disabled"]),
}


def validate_change(change_type, payload):
    if change_type not in SUPPORTED:
        raise ValidationError({"change_type": f"Unsupported change type. Supported: {', '.join(SUPPORTED)}"})
    missing = [k for k in SUPPORTED[change_type][1] if k not in payload]
    if missing:
        raise ValidationError({"payload": f"Missing keys: {missing}"})


def approve(change, approver):
    if change.status != "pending_approval":
        raise ValidationError("Only pending changes can be approved.")
    if change.requested_by_id == approver.pk and change.is_disruptive:
        raise ValidationError("Disruptive changes need approval from a different person.")
    change.status = "approved"
    change.approved_by = approver
    change.save()
    audit("network.change_approved", category="network", target=change)


def apply(change, actor):
    if change.status != "approved":
        raise ValidationError("Change must be approved before it is applied.")
    if change.change_type not in SUPPORTED:
        raise ValidationError(f"'{change.change_type}' changes are applied manually by a network administrator "
                              "(see docs/NETWORK_INTEGRATION.md); mark the change as applied once done.")
    method, keys = SUPPORTED[change.change_type]
    args = [change.payload[k] for k in keys]
    try:
        result = mikrotik.call(change.router, method, *args)
        change.status = "applied"
        change.result = result if isinstance(result, dict) else {"result": str(result)}
        change.applied_at = timezone.now()
    except Exception as exc:  # noqa: BLE001
        change.status = "failed"
        change.result = {"error": str(exc)}
        if change.rollback_payload:
            rollback(change, actor, auto=True)
    change.save()
    audit("network.change_applied", category="network", target=change, metadata={"status": change.status})
    return change


def rollback(change, actor, auto=False):
    rb = change.rollback_payload or {}
    if not rb:
        raise ValidationError("No rollback plan recorded for this change.")
    method, keys = SUPPORTED[rb.get("change_type", change.change_type)]
    mikrotik.call(change.router, method, *[rb["payload"][k] for k in keys])
    change.status = "rolled_back"
    change.save()
    audit("network.change_rolled_back", category="network", target=change, metadata={"auto": auto})
