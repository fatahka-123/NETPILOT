"""Prices: happy hour, price history, bulk changes, sales ranking and the speed (capacity) check.

Rule for everything here: nothing changes by itself. Happy hour only applies when the owner has set it, and only to
new Wi-Fi purchases made inside its window; a bulk change or an undo happens only when someone presses it after a
preview. Plans that customers are already using keep running exactly as bought."""
import contextvars
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Count, Q, Sum
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.utils import timezone

from .models import PriceChange, Product

REASON = contextvars.ContextVar("price_reason", default="")


# ------------------------------------------------------------------------------------------------ happy hour
def happy_on(p, when=None):
    if not p.happy_price or not (p.happy_from and p.happy_until):
        return False
    now = timezone.localtime(when or timezone.now())
    if p.happy_days and str(now.weekday()) not in p.happy_days:
        return False
    a, b, t = p.happy_from, p.happy_until, now.time()
    return a <= t < b if a <= b else (t >= a or t < b)


def price_now(p, when=None):
    """What a new buyer pays right now (the happy-hour price inside its window, otherwise the normal price)."""
    return p.happy_price if p.category == "hotspot" and happy_on(p, when) else p.price


# ------------------------------------------------------------------------------------------------ history
@receiver(pre_save, sender=Product)
def _remember(sender, instance, **kwargs):
    if instance.pk:
        old = Product.objects.filter(pk=instance.pk).values("price", "happy_price").first()
        instance._old_prices = old or {}


@receiver(post_save, sender=Product)
def _record(sender, instance, created, **kwargs):
    old = getattr(instance, "_old_prices", None)
    if created or not old:
        return
    by = None
    try:
        from apps.core.middleware import get_request

        r = get_request()
        by = r.user if r is not None and getattr(r.user, "is_authenticated", False) else None
    except Exception:  # noqa: BLE001
        pass
    for f in ("price", "happy_price"):
        a, b = old.get(f), getattr(instance, f)
        if (a is None) != (b is None) or (a is not None and Decimal(a) != Decimal(b)):
            PriceChange.objects.create(product=instance, field=f, old=a, new=b, by=by, reason=REASON.get()[:120])
    instance._old_prices = {"price": instance.price, "happy_price": instance.happy_price}


def undo(change, by):
    from rest_framework.exceptions import ValidationError

    from apps.core.audit import audit

    if change.undone_at:
        raise ValidationError("That change was already undone.")
    p = change.product
    if (getattr(p, change.field) or None) != (change.new or None):
        raise ValidationError("The price was changed again since then. Undo the newer change first, or edit the plan.")
    if change.field == "price" and (change.old is None or change.old <= 0):
        raise ValidationError("There's no earlier price to go back to.")
    token = REASON.set(f"Undo of the change on {timezone.localtime(change.created_at):%d %b %H:%M}")
    try:
        setattr(p, change.field, change.old)
        p.save(update_fields=[change.field, "updated_at"])
    finally:
        REASON.reset(token)
    change.undone_at = timezone.now()
    change.save(update_fields=["undone_at", "updated_at"])
    audit("catalog.price_undone", category="catalog", target=p, actor=by,
          metadata={"field": change.field, "back_to": str(change.old), "from": str(change.new)})
    return p


# ------------------------------------------------------------------------------------------------ bulk change
def _rounded(v, step):
    step = Decimal(step or 1)
    return (Decimal(v) / step).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * step


def bulk_preview(products, mode, value, round_to=1):
    from rest_framework.exceptions import ValidationError

    try:
        value = Decimal(str(value))
    except Exception:  # noqa: BLE001
        raise ValidationError({"value": "Enter a number, e.g. 10 or -5."})
    if mode not in ("amount", "percent"):
        raise ValidationError({"mode": "Choose KES or %."})
    if mode == "percent" and not (Decimal("-90") <= value <= Decimal("200")):
        raise ValidationError({"value": "Use a percentage between -90 and 200."})
    rows = []
    for p in products:
        new = p.price + value if mode == "amount" else p.price * (1 + value / 100)
        new = max(Decimal("1"), _rounded(new, round_to))
        rows.append({"id": p.id, "name": p.name, "old": str(p.price), "new": str(new), "changes": new != p.price})
    return rows


def bulk_apply(products, mode, value, round_to, by):
    from apps.core.audit import audit

    rows = bulk_preview(products, mode, value, round_to)
    token = REASON.set(f"Bulk change {'+' if Decimal(str(value)) >= 0 else ''}{value}{'%' if mode == 'percent' else ' KES'}")
    try:
        by_id = {p.id: p for p in products}
        for r in rows:
            if r["changes"]:
                p = by_id[r["id"]]
                p.price = Decimal(r["new"])
                p.save(update_fields=["price", "updated_at"])
    finally:
        REASON.reset(token)
    audit("catalog.bulk_price_change", category="catalog", actor=by,
          metadata={"mode": mode, "value": str(value), "round_to": round_to, "plans": [r["name"] for r in rows if r["changes"]]})
    return rows


# ------------------------------------------------------------------------------------------------ sales ranking
def sales(days=30, show_money=True):
    """Per plan: how many were sold and the money taken in the last `days` (less refunds), plus printed/agent
    Wi-Fi codes first used in that time."""
    from apps.hotspot.models import Voucher
    from apps.payments.income import money_in

    since = timezone.now() - timedelta(days=days)
    out = {}
    for p in Product.objects.filter(category__in=("hotspot", "internet"), internet__isnull=False):
        out[p.id] = {"id": p.id, "name": p.name, "kind": "hotspot" if p.category == "hotspot" else p.internet.service_type,
                     "price": str(p.price), "sold": 0, "money": Decimal("0"), "codes_used": 0, "is_active": p.is_active}
    pays = (money_in().filter(got_at__gte=since).exclude(status="refunded")
            .filter(Q(product__isnull=False) | Q(subscription__isnull=False))
            .values("product_id", "subscription__package_id").annotate(n=Count("id"), total=Sum("net")))
    for r in pays:
        pid = r["product_id"] or r["subscription__package_id"]
        if pid in out:
            out[pid]["sold"] += r["n"]
            out[pid]["money"] += r["total"] or 0
    for r in (Voucher.objects.filter(batch__isnull=False, first_used_at__gte=since).values("product_id").annotate(n=Count("id"))):
        if r["product_id"] in out:
            out[r["product_id"]]["codes_used"] += r["n"]
    if not show_money:  # ranked by number sold, so the order doesn't give the income away
        rows = sorted(out.values(), key=lambda x: (-x["sold"], -x["codes_used"], x["name"]))
        return {"days": days, "money_visible": False, "results": [{k: v for k, v in x.items() if k != "money"} for x in rows]}
    rows = sorted(out.values(), key=lambda x: (-x["money"], -x["sold"], x["name"]))
    total = sum((x["money"] for x in rows), Decimal("0"))
    for x in rows:
        x["share"] = round(float(x["money"] / total * 100), 1) if total else 0
        x["money"] = str(x["money"])
    return {"days": days, "money_visible": True, "total": str(total), "results": rows}


# ------------------------------------------------------------------------------------------------ capacity
def capacity():
    """How much speed is sold compared with the internet you have. A warning only: nothing is changed or blocked."""
    from apps.core.models import SystemSetting
    from apps.hotspot.models import HotspotSession
    from apps.network.models import StarlinkTerminal
    from apps.subscriptions.models import Subscription

    cfg = SystemSetting.get("catalog.capacity", {}) or {}
    terminals = StarlinkTerminal.objects.count()
    cap = float(cfg.get("capacity_mbps") or 0)
    estimated = not cap
    if not cap and terminals:
        cap = terminals * 100.0  # a Starlink kit carries roughly 100 Mbps at busy times
    contention = float(cfg.get("contention") or 10)
    subs = Subscription.objects.filter(status__in=("active", "grace"), package__category="internet", package__internet__isnull=False)
    home = float(subs.aggregate(s=Sum("package__internet__download_mbps"))["s"] or 0)
    wifi = float(HotspotSession.objects.filter(status="active", expires_at__gt=timezone.now(), voucher__product__internet__isnull=False)
                 .aggregate(s=Sum("voucher__product__internet__download_mbps"))["s"] or 0)
    sold = home + wifi
    ratio = round(sold / cap, 1) if cap else None
    state = "unknown" if not cap else "ok" if ratio <= contention * 0.8 else "busy" if ratio <= contention else "oversold"
    return {"capacity_mbps": cap, "estimated": estimated, "terminals": terminals, "contention": contention,
            "home_mbps": round(home, 1), "wifi_now_mbps": round(wifi, 1), "sold_mbps": round(sold, 1), "ratio": ratio,
            "state": state, "customers": subs.count()}


def capacity_warning(download_mbps):
    """Message shown before saving a plan whose speed is more than the whole connection, or when already oversold."""
    c = capacity()
    if not c["capacity_mbps"]:
        return ""
    if download_mbps and float(download_mbps) > c["capacity_mbps"]:
        return (f"{float(download_mbps):g} Mbps is more than your whole internet ({c['capacity_mbps']:g} Mbps). "
                "Customers on this plan can never get that speed.")
    if c["state"] == "oversold":
        return (f"You've already sold {c['sold_mbps']:g} Mbps on {c['capacity_mbps']:g} Mbps of internet "
                f"({c['ratio']:g} to 1, more than your {c['contention']:g} to 1 limit). Busy hours will be slow; "
                "consider adding a Starlink kit before selling more.")
    return ""
