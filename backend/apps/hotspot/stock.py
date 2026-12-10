"""Automatic voucher stock: keeps enough unused printed codes for each package (at each location), following demand.

Every few minutes, for each active rule:
  1. Unused codes past their sell-by date are retired (marked expired) so old printed stock can't be used later.
  2. Demand = codes first used in the last 7 days ÷ 7. Wanted stock = demand × cover days, kept between the rule's
     minimum and maximum.
  3. If the unused stock (released, plus refills still waiting for release) is below what's wanted, new codes are
     made to fill the gap — fresh random codes, never a pattern or sequence. Used and retired codes are therefore
     replaced automatically, more when sales are high and fewer when they're slow.

New codes only work once released: straight away when the owner turned on auto-release for the rule, otherwise when
finance releases the refill (they're notified)."""
import logging
import math
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from apps.core.audit import audit

logger = logging.getLogger(__name__)
MAX_PER_RUN = 500


def _scope(rule):
    from .models import Voucher

    qs = Voucher.objects.filter(product=rule.product, batch__isnull=False, batch__agent__isnull=True)  # agents' codes are theirs
    return qs.filter(location=rule.location) if rule.location_id else qs.filter(location__isnull=True)


def forecast(rule, now=None):
    now = now or timezone.now()
    scope = _scope(rule)
    unused = scope.filter(status="available", first_used_at__isnull=True).filter(Q(valid_until__isnull=True) | Q(valid_until__gt=now))
    ready = unused.filter(batch__approved_at__isnull=False).count()
    waiting = unused.filter(batch__approved_at__isnull=True).count()
    used_7d = scope.filter(first_used_at__gte=now - timedelta(days=7)).count()
    per_day = used_7d / 7
    want = max(rule.min_stock, math.ceil(per_day * rule.cover_days)) if rule.cover_days else rule.min_stock
    want = min(want, rule.max_stock)
    stale = scope.filter(status="available", first_used_at__isnull=True, created_at__lt=now - timedelta(days=rule.sell_by_days)).count() if rule.sell_by_days else 0
    return {"ready": ready, "waiting_release": waiting, "unused": ready + waiting, "used_last_7_days": used_7d,
            "sold_per_day": round(per_day, 1), "wanted": want, "to_make": max(0, min(MAX_PER_RUN, want - (ready + waiting))),
            "to_retire": stale}


def run_rule(rule, now=None):
    from .services import generate_batch

    now = now or timezone.now()
    retired = 0
    if rule.sell_by_days:
        stale = _scope(rule).filter(status="available", first_used_at__isnull=True, created_at__lt=now - timedelta(days=rule.sell_by_days))
        retired = stale.update(status="expired")
    f = forecast(rule, now)
    made = 0
    if f["to_make"] > 0:
        days = max(rule.sell_by_days or 90, 1)
        generate_batch(rule.product, f["to_make"], None, location=rule.location, valid_days=days,
                       name=f"Auto-refill · {rule.product.name} · {timezone.localtime(now):%d %b %H:%M}",
                       prefix=rule.prefix, length=rule.length, code_format=rule.code_format,
                       release=rule.auto_release, auto_rule=rule)
        made = f["to_make"]
    result = {**f, "made": made, "retired": retired, "at": now.isoformat()}
    rule.last_run_at, rule.last_result = now, result
    rule.save(update_fields=["last_run_at", "last_result", "updated_at"])
    if made or retired:
        audit("hotspot.voucher_stock_refill", target=rule, metadata={"made": made, "retired": retired, "wanted": f["wanted"]})
    return result


def run_all():
    from .models import VoucherStockRule

    done = 0
    for rule in VoucherStockRule.objects.filter(is_active=True).select_related("product", "location"):
        try:
            run_rule(rule)
            done += 1
        except Exception as exc:  # noqa: BLE001 — one bad rule must not stop the others
            logger.warning("voucher stock rule %s failed: %s", rule.pk, exc)
    return done
