"""Fair usage (FUP) per customer: follow the plan's rule, use a FUP profile, or a custom limit for one customer.

A daily limit starts afresh at midnight; a 7- or 30-day limit counts from the recharge date. Once the limit is used
up the customer runs at a slower plan's speed until the period starts afresh (then full speed returns by itself)."""
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

UNIT_BYTES = {"MB": 10 ** 6, "GB": 10 ** 9, "TB": 10 ** 12}
PERIOD_DAYS = {"7d": 7, "30d": 30}


def _custom(cf):
    if cf.mode == "profile" and cf.profile_id:
        p = cf.profile
        return {"limit": int(Decimal(p.limit_value) * UNIT_BYTES[p.unit]), "period": p.period, "switch_plan": p.switch_plan,
                "source": f"FUP profile: {p.name}", "label": f"{p.limit_value:g} {p.unit} {dict(PERIOD_LABEL)[p.period]}"}
    if cf.mode == "custom" and cf.limit_value:
        return {"limit": int(Decimal(cf.limit_value) * UNIT_BYTES[cf.unit]), "period": cf.period, "switch_plan": cf.switch_plan,
                "source": "Custom limit for this customer", "label": f"{cf.limit_value:g} {cf.unit} {dict(PERIOD_LABEL)[cf.period]}"}
    return None


PERIOD_LABEL = [("day", "per day"), ("7d", "per 7 days"), ("30d", "per 30 days"), ("billing", "per billing period")]


def policy(sub):
    """The fair-usage rule for this subscription, or None when none applies."""
    from .models import CustomerFup

    cf = CustomerFup.objects.filter(customer_id=sub.customer_id).select_related("profile__switch_plan", "switch_plan").first()
    if cf and cf.mode != "follow":
        p = _custom(cf)
        if p:
            return p
    pkg = getattr(sub.package, "internet", None)
    if pkg and pkg.fup_profile_id and pkg.fup_profile.is_active and pkg.fup_profile.service_type != "hotspot":
        # Plans under FUP: the plan carries a FUP profile, so everyone on it follows that rule.
        p = pkg.fup_profile
        return {"limit": int(Decimal(p.limit_value) * UNIT_BYTES[p.unit]), "period": p.period, "switch_plan": p.switch_plan,
                "source": f"Plan FUP profile: {p.name}", "label": f"{p.limit_value:g} {p.unit} {dict(PERIOD_LABEL)[p.period]}"}
    if pkg and pkg.fup_threshold_gb:
        return {"limit": int(pkg.fup_threshold_gb) * 10 ** 9, "period": "billing", "switch_plan": None,
                "source": "Plan FUP", "label": f"{pkg.fup_threshold_gb} GB per billing period"}
    return None


def period_start(sub, period):
    now = timezone.now()
    if period == "day":
        return timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    if period in PERIOD_DAYS and sub.starts_at:
        n = PERIOD_DAYS[period]
        k = max(0, int((now - sub.starts_at).total_seconds() // (n * 86400)))
        return sub.starts_at + timedelta(days=n * k)
    # billing period: this paid period only (a renewal starts the allowance again)
    if sub.expires_at and sub.starts_at:
        return max(sub.starts_at, sub.expires_at - timedelta(minutes=sub.package.service_minutes))
    return sub.starts_at or now


def used_bytes(sub, start):
    from django.db.models import Sum

    return int(sub.usage.filter(period_start__gte=start).aggregate(b=Sum("bytes_in"))["b"] or 0)


def speed_package(sub, fup=None):
    """(InternetPackage, fup_flag) the router should apply now. A customer slowed by their own FUP rule gets the speed
    of the rule's slower plan; otherwise the plan's own (fair-usage) speed."""
    fup = bool(sub.fup_applied) if fup is None else fup
    pkg = sub.package.internet
    if fup:
        p = policy(sub)
        slow = getattr(p.get("switch_plan"), "internet", None) if p else None
        if slow is not None:
            return slow, False
    return pkg, fup


def status(sub):
    p = policy(sub)
    if not p:
        return {"applies": False, "label": "No FUP applies to this customer", "slowed": bool(sub.fup_applied)}
    start = period_start(sub, p["period"])
    used = used_bytes(sub, start)
    return {"applies": True, "source": p["source"], "label": p["label"], "limit_bytes": p["limit"], "used_bytes": used,
            "percent": round(100 * used / p["limit"], 1) if p["limit"] else 0, "period_start": start,
            "slowed": bool(sub.fup_applied), "switch_plan": getattr(p.get("switch_plan"), "name", "") or "Plan's fair-usage speed"}
