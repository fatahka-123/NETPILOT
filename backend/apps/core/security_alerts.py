"""Turns risky audit events into Security & fraud alerts and tells the owner about the serious ones.

Every sensitive action in NetPilot is already written to the audit trail. This module watches that trail: money moved
by hand, service given for free, staff access changed, payment settings changed, or signs of an attack become alerts
in Admin → Security & fraud. Warnings and critical alerts also notify everyone who manages permissions (the owner
and super administrators) in the app and by email. Repeats of the same thing within an hour are grouped.
"""
import logging
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

logger = logging.getLogger("netpilot.security")

BIG_AMOUNT = Decimal("10000")
OWNER_ROLES = ("super_admin", "isp_owner")


def _kes(v):
    try:
        return f"KES {Decimal(str(v)):,.0f}"
    except (InvalidOperation, ValueError, TypeError):
        return "an amount"


def _amount(meta):
    try:
        return Decimal(str((meta or {}).get("amount", "0")))
    except (InvalidOperation, ValueError):
        return Decimal(0)


def _who(log):
    return log.actor_label or "the system"


# Each rule: audit action -> function(log) returning (severity, kind, title, detail) or None to ignore.
def _manual_activate(log):
    m = log.metadata or {}
    days = f"{m.get('days')} days" if m.get("days") else "one full period"
    return ("critical", "money", "Service given without payment",
            f"{_who(log)} activated {log.target_repr} for {days} without a payment. Reason given: “{m.get('reason', '')}”.")


def _manual_payment(log):
    m = log.metadata or {}
    amt = _amount(m)
    return ("critical" if amt >= BIG_AMOUNT else "warning", "money", "Cash/bank payment recorded by hand",
            f"{_who(log)} recorded a {m.get('method', 'manual')} payment of {_kes(amt)} (reference “{m.get('external_reference', '')}”) "
            f"for {log.target_repr}. Service was activated from it — check the money actually arrived.")


def _wallet_credit(log):
    m = log.metadata or {}
    if m.get("source") != "adjustment":
        return None  # referral, outage and promo credits follow automatic rules
    amt = _amount(m)
    return ("critical" if amt >= BIG_AMOUNT else "warning", "money", "Account credit given by staff",
            f"{_who(log)} gave {log.target_repr} {_kes(amt)} of credit, which can pay for internet.")


def _voucher_batch(log):
    m = log.metadata or {}
    return ("warning", "money", "Wi-Fi vouchers created",
            f"{_who(log)} created {m.get('quantity', '?')} vouchers ({m.get('package', 'package')}, worth {_kes(m.get('value'))} "
            f"if all are sold). Each one is free internet until it's paid for — match sales against this batch.")


def _mpesa_settings(log):
    changed = list((log.changes or {}).keys())
    money_route = [c for c in changed if c.split(".")[-1] in ("shortcode", "consumer_key", "consumer_secret", "passkey",
                                                              "transaction_type", "callback_base_url")]
    mode = next((c for c in changed if c.startswith("mode:")), "")
    to_free = mode.endswith("->demo") or mode.endswith("->disabled")
    sev = "critical" if (money_route or to_free) else "warning"
    parts = []
    if mode:
        old, new = mode[5:].split("->")
        parts.append(f"switched M-Pesa from {old} to {new}" + (" — customers can now get service without real payment"
                                                                if new == "demo" else ""))
    if money_route:
        parts.append("changed where payments go (" + ", ".join(sorted({c.split('.')[-1].replace('_', ' ') for c in money_route})) + ")")
    if not parts:
        parts.append("changed M-Pesa settings (" + ", ".join(changed) + ")")
    return (sev, "settings", "M-Pesa settings changed", f"{_who(log)} " + " and ".join(parts) + ".")


def _staff_create(log):
    role = (log.changes or {}).get("role", "")
    return ("critical" if role in OWNER_ROLES else "warning", "access", "New staff account",
            f"{_who(log)} created a staff account for {log.target_repr} with the role “{role}”.")


def _staff_update(log):
    c = log.changes or {}
    before, after = c.get("before", {}), c.get("after", {})
    notes = []
    if before.get("role") != after.get("role"):
        notes.append(f"role {before.get('role')} → {after.get('role')}")
    if before.get("is_active") != after.get("is_active"):
        notes.append("account " + ("re-activated" if after.get("is_active") else "deactivated"))
    if c.get("password_changed"):
        notes.append("password changed by someone else")
    if c.get("email_changed"):
        notes.append("sign-in email changed")
    if c.get("extra_permissions") is not None:
        notes.append("extra permissions: " + (", ".join(c["extra_permissions"]) or "none"))
    if not notes:
        return None
    critical = after.get("role") in OWNER_ROLES or c.get("password_changed") or c.get("email_changed") or \
        "*" in (c.get("extra_permissions") or [])
    return ("critical" if critical else "warning", "access", "Staff account changed",
            f"{_who(log)} changed {log.target_repr}: " + "; ".join(notes) + ".")


def _role_permissions(log):
    return ("critical", "access", "Role permissions changed",
            f"{_who(log)} changed what the role “{log.target_repr}” is allowed to do: {', '.join((log.changes or {}).keys()) or 'permissions'}.")


SIMPLE = {
    # action: (severity, kind, title, detail template using {who} {target} {m[...]})
    "payment.amount_mismatch": ("critical", "money", "Payment amount didn't match",
                                "{target}: the customer paid {m[callback_amount]} instead of the price. Nothing was activated; "
                                "finance must decide."),
    "payment.stk_unconfirmed": ("warning", "money", "Payment not confirmed by Safaricom",
                                "{target}: a payment confirmation arrived but Safaricom's own records didn't confirm it. Nothing was activated."),
    "payment.refund_approved": ("warning", "money", "Refund approved", "{who} approved a refund on {target}."),
    "invoice.void": ("warning", "money", "Invoice cancelled", "{who} voided invoice {target}."),
    "partners.settlement_paid": ("warning", "money", "Partner payout marked as paid", "{who} marked {target} as paid."),
    "market.payout_created": ("info", "money", "Marketplace payout created", "{who} created payout {target}."),
    "rewards.special_approved": ("info", "money", "Special reward approved", "{who} approved {target}."),
    "subscription.outage_credits": ("info", "money", "Outage credits given", "{who} gave outage credit: {target}."),
    "wallet.debit_adjustment": ("info", "money", "Credit removed from an account", "{who} removed credit from {target}."),
    "payment.demo_blocked": ("critical", "attack", "Attempt to complete a payment without paying",
                             "Someone tried to mark a demo payment ({target}) as paid while M-Pesa is in {m[mode]} mode. It was refused."),
    "payment.callback_rejected": ("warning", "attack", "Fake payment confirmation rejected",
                                  "A payment confirmation arrived without NetPilot's secret callback key (from {ip}). It was ignored — "
                                  "someone may be trying to fake payments."),
    "whatsapp.link_code_locked": ("warning", "attack", "WhatsApp account-linking codes being guessed",
                                  "A WhatsApp number ({m[phone]}) sent 5 wrong linking codes in an hour and was paused for an hour."),
    "whatsapp.webhook_rejected": ("info", "attack", "Unsigned WhatsApp message rejected",
                                  "A message claiming to be from WhatsApp failed the signature check (from {ip}). It was ignored."),
    "auth.mfa_disabled": ("warning", "access", "Two-step sign-in turned off", "{who} turned off two-step sign-in for {target}."),
    "network.credentials_viewed": ("warning", "access", "Customer router password viewed",
                                   "{who} viewed the connection password for {target}."),
    "network.agent_token_created": ("warning", "access", "Network agent key created", "{who} created a network agent key ({target})."),
    "staff.deactivate": ("info", "access", "Staff account deactivated", "{who} deactivated {target}."),
    "staff.blocked": ("critical", "access", "Blocked attempt to change a protected account",
                      "{who} tried to {m[attempt]} on {target}. It was refused."),
    "whatsapp.settings_changed": ("warning", "settings", "WhatsApp settings changed", "{who} changed the WhatsApp Business settings."),
    "customer.export": ("warning", "data", "Customer list downloaded", "{who} downloaded the details of {m[count]} customers."),
    "customer.import": ("info", "data", "Customers imported", "{who} imported customers from a file."),
}

def _locked(log):
    staff = (log.metadata or {}).get("role") not in ("residential_customer", "business_customer", "institutional_customer",
                                                     "hotspot_customer", "")
    return ("warning" if staff else "info", "attack", "Account locked after wrong passwords" + (" (staff)" if staff else ""),
            f"{log.target_repr} was locked for 15 minutes after 5 wrong passwords (last from {log.ip_address or 'an unknown address'})."
            + (" If this wasn't them, someone may be guessing a staff password." if staff else ""))


RULES = {
    "auth.account_locked": _locked,
    "subscription.manual_activate": _manual_activate,
    "payment.manual_recorded": _manual_payment,
    "wallet.credit": _wallet_credit,
    "hotspot.voucher_batch": _voucher_batch,
    "payments.mpesa_settings_updated": _mpesa_settings,
    "staff.create": _staff_create,
    "staff.update": _staff_update,
    "permissions.update": _role_permissions,
}


class _Safe(dict):
    def __missing__(self, key):
        return "?"


def evaluate(log):
    fn = RULES.get(log.action)
    if fn:
        return fn(log)
    spec = SIMPLE.get(log.action)
    if not spec:
        return None
    sev, kind, title, tpl = spec
    try:
        detail = tpl.format(who=_who(log), target=log.target_repr or "an item", ip=log.ip_address or "an unknown address",
                            m=_Safe(log.metadata or {}))
    except Exception:  # noqa: BLE001
        detail = title
    return sev, kind, title, detail


def raise_from_audit(log):
    """Called for every audit entry. Never raises."""
    try:
        result = evaluate(log)
        if not result:
            return None
        sev, kind, title, detail = result
        return record(code=log.action, severity=sev, kind=kind, title=title, detail=detail, actor=log.actor,
                      actor_label=log.actor_label, target_repr=log.target_repr, audit=log, ip=log.ip_address)
    except Exception:  # noqa: BLE001 — alerting must never break the action being audited
        logger.exception("Security alert for %s failed", getattr(log, "action", "?"))
        return None


def record(*, code, severity, kind, title, detail, actor=None, actor_label="", target_repr="", audit=None, ip=None):
    from .models import SecurityAlert

    group_key = f"{code}|{actor_label}|{target_repr}|{ip or ''}"[:160]
    since = timezone.now() - timedelta(hours=1)
    open_alerts = SecurityAlert.objects.filter(group_key=group_key, acknowledged_at__isnull=True)
    if kind != "operations":  # an ongoing operations problem stays one alert however long it lasts
        open_alerts = open_alerts.filter(last_seen_at__gte=since)
    existing = open_alerts.order_by("-last_seen_at").first()
    if existing and kind in ("attack", "operations"):  # repeats: one alert with a counter
        existing.count += 1
        existing.last_seen_at = timezone.now()
        existing.detail = detail
        existing.save(update_fields=["count", "last_seen_at", "detail"])
        return existing
    alert = SecurityAlert.objects.create(code=code, severity=severity, kind=kind, title=title[:200], detail=detail,
                                         actor=actor if getattr(actor, "pk", None) else None, actor_label=actor_label[:150],
                                         target_repr=target_repr[:255], audit=audit, ip_address=ip, group_key=group_key)
    if severity in ("warning", "critical"):
        transaction.on_commit(lambda: _notify(alert))
    return alert


def _notify(alert):
    try:
        from apps.notifications.services import notify_staff

        notify_staff("permissions.manage", "fraud_alert",
                     {"severity": alert.get_severity_display(), "title": alert.title, "detail": alert.detail},
                     channels=("in_app", "email"))
    except Exception:  # noqa: BLE001
        logger.exception("Couldn't notify owners about security alert %s", alert.pk)
    # Fraud / free-internet signs also go to the owner's phone, so they're seen even away from the computer.
    if alert.severity == "critical" or alert.code in PHONE_CODES:
        try:
            from apps.core.alerts import notify_owner

            notify_owner(alert.title, alert.detail[:500], priority="high" if alert.severity == "critical" else "default",
                         tags="rotating_light" if alert.severity == "critical" else "warning")
        except Exception:  # noqa: BLE001
            logger.exception("Couldn't push security alert %s to the owner's phone", alert.pk)


PHONE_CODES = {"ops.unpaid_session", "ops.unknown_router_login", "ops.unknown_wifi_login", "ops.unknown_radius_login",
               "ops.wifi_bypassed", "ops.hotspot_side_door", "ops.hotspot_free_addresses", "ops.hotspot_free_sites",
               "ops.hotspot_off", "ops.hotspot_reset", "ops.radius_reenabled"}
