import secrets
from decimal import Decimal

from django.db import transaction
from django.db.models import Avg, Count, F
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.audit import audit

from .models import Listing, Order, OrderItem, Review


def _number():
    return f"MK{timezone.now():%y%m%d}{secrets.token_hex(2).upper()}"


@transaction.atomic
def create_order(buyer, items, delivery_address="", delivery_phone="", promo_code=""):
    """items: [{"listing": id, "quantity": n}] — all from a single vendor."""
    if not items:
        raise ValidationError("Cart is empty.")
    listings = {l.id: l for l in Listing.objects.select_for_update().filter(pk__in=[i["listing"] for i in items], status="approved")
                .select_related("vendor", "category")}
    if len(listings) != len({i["listing"] for i in items}):
        raise ValidationError("Some items are unavailable.")
    vendors = {l.vendor_id for l in listings.values()}
    if len(vendors) != 1:
        raise ValidationError("Place a separate order per vendor.")
    vendor = next(iter(listings.values())).vendor
    if vendor.status != "verified":
        raise ValidationError("This vendor is not currently verified.")
    subtotal, rows = Decimal(0), []
    for i in items:
        l = listings[i["listing"]]
        q = int(i.get("quantity", 1))
        if q < 1:
            raise ValidationError("Invalid quantity.")
        if l.price is None:
            raise ValidationError(f"{l.name} requires a quotation.")
        if l.stock is not None:
            if l.stock < q:
                raise ValidationError(f"Only {l.stock} of {l.name} left.")
            Listing.objects.filter(pk=l.pk).update(stock=F("stock") - q)
        subtotal += l.price * q
        rows.append((l, q))
    discount = Decimal(0)
    if promo_code:
        from apps.catalog.models import Promotion

        promo = Promotion.objects.filter(code__iexact=promo_code).first()
        if not promo or not promo.is_valid_now():
            raise ValidationError({"promo_code": "Invalid code."})
        discount = subtotal - promo.apply(subtotal)
    total = subtotal - discount
    rate = next(iter(listings.values())).category.commission_percent or vendor.commission_percent
    order = Order.objects.create(number=_number(), buyer=buyer, vendor=vendor, subtotal=subtotal, discount=discount, total=total,
                                 commission_amount=(total * rate / 100).quantize(Decimal("0.01")), promo_code=promo_code,
                                 delivery_address=delivery_address, delivery_phone=delivery_phone or buyer.phone)
    for l, q in rows:
        OrderItem.objects.create(order=order, listing=l, name=l.name, unit_price=l.price, quantity=q)
    return order


def mark_order_paid(order, payment):
    if order.status != "pending_payment":
        return order
    order.status, order.paid_at = "paid", timezone.now()
    order.save(update_fields=["status", "paid_at"])
    from apps.notifications.services import notify

    notify(order.vendor.user, "generic", {"title": f"New paid order {order.number}", "body": f"KES {order.total}"})
    notify(order.buyer, "generic", {"title": f"Order {order.number} confirmed", "body": "The vendor has been notified."})
    return order


def recompute_ratings(vendor, listing=None):
    pub = Review.objects.filter(vendor=vendor, status="published")
    agg = pub.aggregate(a=Avg("rating"), n=Count("id"))
    vendor.rating, vendor.review_count = round(agg["a"] or 0, 2), agg["n"]
    vendor.save(update_fields=["rating", "review_count"])
    if listing:
        a = pub.filter(listing=listing).aggregate(a=Avg("rating"), n=Count("id"))
        listing.rating, listing.review_count = round(a["a"] or 0, 2), a["n"]
        listing.save(update_fields=["rating", "review_count"])


def market_stats():
    from django.db.models import Sum

    paid = Order.objects.exclude(status__in=["pending_payment", "cancelled"])
    return {"vendors": {"verified": paid.model.vendor.field.related_model.objects.filter(status="verified").count(),
                        "pending": paid.model.vendor.field.related_model.objects.filter(status="pending").count()},
            "listings_pending": Listing.objects.filter(status="pending").count(),
            "orders": paid.count(), "gmv": paid.aggregate(s=Sum("total"))["s"] or 0,
            "commission": paid.aggregate(s=Sum("commission_amount"))["s"] or 0,
            "open_disputes": Order.objects.filter(disputes__status__in=["open", "vendor_response", "under_review"]).distinct().count(),
            "top_categories": list(paid.values("items__listing__category__name").annotate(n=Count("id")).order_by("-n")[:10])}
