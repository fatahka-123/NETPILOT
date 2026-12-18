from decimal import Decimal

from django.db import transaction
from django.db.models import F
from rest_framework.exceptions import ValidationError

from .models import Product, Promotion, PromotionRedemption


def price_quote(product: Product, customer=None, promo_code: str = "", include_setup=False):
    """Single source of truth for what a customer pays. Returns a breakdown dict."""
    base = Decimal(product.price)
    total = base + (Decimal(product.setup_fee) if include_setup else 0)
    discount = Decimal(0)
    promo = None
    extra_days = 0
    if promo_code:
        promo = Promotion.objects.filter(code__iexact=promo_code.strip()).first()
        if not promo or not promo.is_valid_now():
            raise ValidationError({"promo_code": "This promotion code is invalid or expired."})
        if promo.products.exists() and not promo.products.filter(pk=product.pk).exists():
            raise ValidationError({"promo_code": "This code does not apply to the selected product."})
        if customer is not None:
            used = PromotionRedemption.objects.filter(promotion=promo, customer=customer).count()
            if used >= promo.per_customer_limit:
                raise ValidationError({"promo_code": "You have already used this promotion."})
            if promo.new_customers_only and customer.payments.filter(status="completed").exists():
                raise ValidationError({"promo_code": "This promotion is for new customers only."})
        new_base = promo.apply(base)
        discount = base - new_base
        total -= discount
        if promo.discount_type == "extra_days":
            extra_days = int(promo.value)
    return {"product": product.code, "base_price": base, "setup_fee": product.setup_fee if include_setup else 0,
            "discount": discount, "total": max(total, Decimal(0)), "currency": product.currency,
            "promo": promo.code if promo else None, "extra_days": extra_days}


@transaction.atomic
def redeem_promotion(code, customer, reference, discount):
    promo = Promotion.objects.select_for_update().get(code__iexact=code)
    Promotion.objects.filter(pk=promo.pk).update(redemptions=F("redemptions") + 1)
    PromotionRedemption.objects.create(promotion=promo, customer=customer, order_reference=reference, discount_amount=discount)


def recommend_packages(*, household_members=1, devices=2, gaming=False, streaming="none", remote_work=False,
                       business=False, budget=None):
    """Smart subscription recommendation engine with transparent explanations.

    Estimates required bandwidth from declared needs, then ranks packages by fit.
    """
    need = Decimal("2") * max(devices, 1) * Decimal("0.5")  # background usage per device
    reasons = [f"{devices} connected device(s) ≈ {need} Mbps baseline"]
    stream_mbps = {"none": 0, "sd": 3, "hd": 5, "4k": 25}.get(streaming, 5)
    if stream_mbps:
        concurrent = max(1, min(household_members, 3))
        need += stream_mbps * concurrent
        reasons.append(f"{streaming.upper()} streaming on up to {concurrent} screen(s) ≈ {stream_mbps * concurrent} Mbps")
    if remote_work:
        need += 5
        reasons.append("Video calls for remote work ≈ 5 Mbps (and upload matters)")
    if gaming:
        need += 5
        reasons.append("Online gaming needs low latency more than raw speed ≈ 5 Mbps")
    if business:
        need *= Decimal("1.5")
        reasons.append("Business usage: 50% headroom added")
    need = need.quantize(Decimal("0.1"))
    audiences = ["all", "business"] if business else ["all", "residential", "gaming" if gaming else "residential"]
    candidates = Product.objects.filter(category="internet", is_active=True, is_public=True, self_purchase=True,
                                        audience__in=audiences).select_related("internet")
    ranked = []
    for p in candidates:
        pkg = getattr(p, "internet", None)
        if not pkg:
            continue
        speed = Decimal(pkg.download_mbps)
        fit = "good" if speed >= need else "insufficient"
        if speed >= need * 3:
            fit = "more_than_needed"
        if budget is not None and p.price > Decimal(budget):
            fit = "over_budget" if fit != "insufficient" else fit
        score = -abs(float(speed - need * Decimal("1.3"))) - (1000 if fit == "insufficient" else 0)
        ranked.append({"product_id": p.id, "code": p.code, "name": p.name, "price": p.price,
                       "period": p.billing_period, "download_mbps": pkg.download_mbps, "fit": fit, "score": score})
    ranked.sort(key=lambda r: r["score"], reverse=True)
    return {"estimated_need_mbps": need, "explanation": reasons, "recommendations": ranked[:3]}
