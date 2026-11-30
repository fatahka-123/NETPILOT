import secrets

from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.text import slugify
from rest_framework import decorators, permissions, response, views
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.api import NetPilotViewSet
from apps.core.audit import audit
from apps.core.numbers import to_int

from . import services
from .models import (
    Advertisement,
    Dispute,
    Favorite,
    Inquiry,
    InquiryMessage,
    Listing,
    MarketCategory,
    Order,
    QuoteRequest,
    Review,
    Vendor,
    VendorPayout,
)
from .serializers import (
    AdvertisementSerializer,
    DisputeSerializer,
    FavoriteSerializer,
    InquiryMessageSerializer,
    InquirySerializer,
    ListingSerializer,
    MarketCategorySerializer,
    OrderSerializer,
    PublicVendorSerializer,
    QuoteRequestSerializer,
    ReviewSerializer,
    VendorPayoutSerializer,
    VendorSerializer,
)

VENDOR_TERMS = ("Vendors must list only genuine goods/services they are authorised to sell, honour published prices, "
                "deliver within stated times, accept returns for faulty or misdescribed items within 7 days, respond to "
                "disputes within 48 hours and comply with Kenyan consumer protection law. NetPilot holds buyer payments until "
                "delivery is confirmed (or 7 days after dispatch without a dispute) and deducts the published commission.")


def _vendor(user):
    v = getattr(user, "vendor", None)
    if not v:
        raise PermissionDenied("Vendor account required.")
    return v


def _slug(text, model):
    s = slugify(text)[:200] or secrets.token_hex(4)
    return s if not model.objects.filter(slug=s).exists() else f"{s}-{secrets.token_hex(2)}"


class VendorViewSet(NetPilotViewSet):
    queryset = Vendor.objects.all()
    module = "market"
    owner_field = "user"
    owner_create = True
    owner_actions = {"list", "retrieve", "create", "partial_update", "update", "dashboard"}
    public_actions = {"list", "retrieve", "terms"}
    filterset_fields = ["vendor_type", "status", "plan"]
    search_fields = ["business_name", "description", "location"]
    lookup_field = "slug"

    def get_serializer_class(self):
        u = self.request.user
        if u.is_authenticated and (u.has_code("market.manage") or self.action in ("create", "partial_update", "update", "dashboard")):
            return VendorSerializer
        return PublicVendorSerializer

    def public_queryset(self, qs):
        return qs.filter(status="verified")

    def set_owner(self, serializer):
        if Vendor.objects.filter(user=self.request.user).exists():
            raise ValidationError("You already have a vendor account.")
        if not self.request.data.get("accept_terms"):
            raise ValidationError({"accept_terms": "Accept the vendor terms to continue."})
        return {"user": self.request.user, "slug": _slug(serializer.validated_data["business_name"], Vendor),
                "terms_accepted_at": timezone.now()}

    def perform_create(self, serializer):
        extra = self.set_owner(serializer) if not self.request.user.has_code("market.manage") else \
            {"slug": _slug(serializer.validated_data["business_name"], Vendor), "user": self.request.user}
        v = serializer.save(**extra)
        u = self.request.user
        if u.is_customer or u.role == "academy_student":
            u.extra_permissions = list(set(u.extra_permissions + ["market.sell"]))
            u.save(update_fields=["extra_permissions"])
        from apps.notifications.services import notify_staff

        notify_staff("market.manage", "generic", {"title": "New vendor application", "body": v.business_name})

    def get_queryset(self):
        u = self.request.user
        if u.is_authenticated and not u.has_code("market.manage"):
            return Vendor.objects.filter(Q(status="verified") | Q(user=u))
        return super().get_queryset()

    @decorators.action(detail=False, methods=["get"], permission_classes=[permissions.AllowAny])
    def terms(self, request):
        return response.Response({"terms": VENDOR_TERMS})

    @decorators.action(detail=True, methods=["post"])
    def verify(self, request, slug=None):
        self.require("market.manage")
        v = self.get_object()
        v.status = "verified" if request.data.get("approve") else "rejected"
        v.save(update_fields=["status"])
        audit("market.vendor_decision", target=v, metadata={"status": v.status})
        return response.Response(VendorSerializer(v).data)

    @decorators.action(detail=False, methods=["get"])
    def dashboard(self, request):
        v = _vendor(request.user)
        orders = v.orders.exclude(status__in=["pending_payment", "cancelled"])
        return response.Response({
            "vendor": VendorSerializer(v).data, "listings": v.listings.values("status").annotate(n=Count("id")),
            "orders": orders.count(), "sales": orders.aggregate(s=Sum("total"))["s"] or 0,
            "commission": orders.aggregate(s=Sum("commission_amount"))["s"] or 0,
            "open_orders": v.orders.filter(status__in=["paid", "processing", "shipped"]).count(),
            "open_quotes": v.quote_requests.filter(status="open").count(), "inquiries": v.inquiries.count(),
            "low_stock": list(v.listings.filter(stock__lte=3, stock__isnull=False).values("id", "name", "stock")),
            "top_listings": list(orders.values("items__listing__name").annotate(n=Count("id")).order_by("-n")[:5]),
        })


class MarketCategoryViewSet(NetPilotViewSet):
    queryset = MarketCategory.objects.annotate(n=Count("listings", filter=Q(listings__status="approved")))
    serializer_class = MarketCategorySerializer
    module = "market"
    public_actions = {"list", "retrieve"}

    def get_queryset(self):
        return self.queryset.all()

    def is_allowed(self, action, user):
        return action in ("list", "retrieve") or user.has_code("market.manage")


class ListingViewSet(NetPilotViewSet):
    queryset = Listing.objects.select_related("vendor", "category")
    serializer_class = ListingSerializer
    module = "market"
    public_actions = {"list", "retrieve", "compare"}
    filterset_fields = ["category", "listing_type", "vendor", "status", "is_featured"]
    search_fields = ["name", "description", "sku"]
    ordering_fields = ["price", "rating", "created_at"]
    lookup_field = "slug"

    def get_queryset(self):
        u = self.request.user
        qs = Listing.objects.select_related("vendor", "category")
        pub = Q(status="approved", vendor__status="verified")
        params = self.request.query_params
        if u.is_authenticated and hasattr(u, "vendor") and params.get("mine"):
            return qs.filter(vendor=u.vendor)  # vendor centre: all own listings, any status
        if u.is_authenticated and u.has_code("market.manage"):
            pass
        elif u.is_authenticated and hasattr(u, "vendor"):
            qs = qs.filter(pub | Q(vendor=u.vendor))
        else:
            qs = qs.filter(pub)
        mn, mx = self.request.query_params.get("min_price"), self.request.query_params.get("max_price")
        if mn:
            qs = qs.filter(price__gte=mn)
        if mx:
            qs = qs.filter(price__lte=mx)
        return qs

    def is_allowed(self, action, user):
        if action in ("list", "retrieve", "compare", "favorite", "unfavorite"):
            return True
        return user.has_code("market.manage") or user.has_code("market.sell")

    def is_allowed_object(self, action, user, obj):
        if action in ("list", "retrieve", "favorite", "unfavorite"):
            return True
        return user.has_code("market.manage") or (hasattr(user, "vendor") and obj.vendor_id == user.vendor.id)

    def perform_create(self, serializer):
        v = _vendor(self.request.user)
        if v.status != "verified":
            raise PermissionDenied("Your vendor account must be verified before listing.")
        serializer.save(vendor=v, slug=_slug(serializer.validated_data["name"], Listing), status="pending")

    def perform_update(self, serializer):
        listing = serializer.save()
        if not self.request.user.has_code("market.manage") and listing.status == "approved":
            listing.status = "pending"  # material edits go back to review
            listing.save(update_fields=["status"])

    @decorators.action(detail=True, methods=["post"])
    def moderate(self, request, slug=None):
        self.require("market.manage")
        l = self.get_object()
        l.status = "approved" if request.data.get("approve") else "rejected"
        l.rejection_reason = request.data.get("reason", "")[:255]
        if request.data.get("feature_days"):
            from datetime import timedelta

            l.is_featured, l.featured_until = True, timezone.now() + timedelta(days=max(1, to_int(request.data.get("feature_days"), 7)))
        l.save()
        audit("market.listing_moderated", target=l, metadata={"status": l.status})
        return response.Response(ListingSerializer(l).data)

    @decorators.action(detail=False, methods=["get"], permission_classes=[permissions.AllowAny])
    def compare(self, request):
        ids = [i for i in request.query_params.get("ids", "").split(",") if i.isdigit()][:4]
        return response.Response(ListingSerializer(self.get_queryset().filter(pk__in=ids), many=True).data)

    @decorators.action(detail=True, methods=["post"])
    def favorite(self, request, slug=None):
        Favorite.objects.get_or_create(user=request.user, listing=self.get_object())
        return response.Response(status=204)

    @decorators.action(detail=True, methods=["post"])
    def unfavorite(self, request, slug=None):
        Favorite.objects.filter(user=request.user, listing=self.get_object()).delete()
        return response.Response(status=204)


class FavoriteViewSet(NetPilotViewSet):
    queryset = Favorite.objects.select_related("listing")
    serializer_class = FavoriteSerializer
    module = "market"
    owner_field = "user"
    owner_create = True
    owner_actions = {"list", "retrieve", "create", "destroy"}

    def set_owner(self, serializer):
        return {"user": self.request.user}


class QuoteRequestViewSet(NetPilotViewSet):
    queryset = QuoteRequest.objects.select_related("vendor", "listing")
    serializer_class = QuoteRequestSerializer
    module = "market"

    def get_queryset(self):
        u = self.request.user
        if u.has_code("market.manage"):
            return self.queryset.all()
        q = Q(buyer=u)
        if hasattr(u, "vendor"):
            q |= Q(vendor=u.vendor)
        return self.queryset.filter(q)

    def is_allowed(self, action, user):
        return True

    def is_allowed_object(self, action, user, obj):
        is_vendor = hasattr(user, "vendor") and obj.vendor_id == user.vendor.id
        if action == "respond":
            return is_vendor
        if action == "accept":
            return obj.buyer_id == user.pk
        return is_vendor or obj.buyer_id == user.pk or user.has_code("market.manage")

    def perform_create(self, serializer):
        serializer.save(buyer=self.request.user)

    @decorators.action(detail=True, methods=["post"])
    def respond(self, request, pk=None):
        q = self.get_object()
        q.quoted_amount, q.vendor_notes = request.data.get("amount"), request.data.get("notes", "")
        q.valid_until, q.status = request.data.get("valid_until") or None, "quoted"
        q.save()
        from apps.notifications.services import notify

        notify(q.buyer, "generic", {"title": "You received a quotation", "body": f"{q.vendor.business_name}: KES {q.quoted_amount}"})
        return response.Response(QuoteRequestSerializer(q).data)

    @decorators.action(detail=True, methods=["post"])
    def accept(self, request, pk=None):
        from decimal import Decimal

        from .models import Order, OrderItem

        q = self.get_object()
        if q.status != "quoted" or not q.quoted_amount:
            raise ValidationError("No quotation to accept.")
        total = Decimal(q.quoted_amount)
        order = Order.objects.create(number=services._number(), buyer=request.user, vendor=q.vendor, subtotal=total, total=total,
                                     commission_amount=(total * q.vendor.commission_percent / 100).quantize(Decimal("0.01")),
                                     quote=q, delivery_address=request.data.get("delivery_address", ""))
        if q.listing:
            OrderItem.objects.create(order=order, listing=q.listing, name=q.listing.name, unit_price=total, quantity=1)
        q.status = "accepted"
        q.save(update_fields=["status"])
        return response.Response(OrderSerializer(order).data, status=201)


class InquiryViewSet(NetPilotViewSet):
    queryset = Inquiry.objects.prefetch_related("messages").select_related("vendor")
    serializer_class = InquirySerializer
    module = "market"

    def get_queryset(self):
        u = self.request.user
        q = Q(buyer=u)
        if hasattr(u, "vendor"):
            q |= Q(vendor=u.vendor)
        return self.queryset.all() if u.has_code("market.manage") else self.queryset.filter(q)

    def is_allowed(self, action, user):
        return True

    def is_allowed_object(self, action, user, obj):
        return obj.buyer_id == user.pk or (hasattr(user, "vendor") and obj.vendor_id == user.vendor.id) or user.has_code("market.manage")

    def perform_create(self, serializer):
        first = serializer.validated_data.pop("first_message")
        inq = serializer.save(buyer=self.request.user)
        InquiryMessage.objects.create(inquiry=inq, author=self.request.user, body=first)
        from apps.notifications.services import notify

        notify(inq.vendor.user, "generic", {"title": f"New inquiry: {inq.subject}", "body": first[:120]})

    @decorators.action(detail=True, methods=["post"])
    def reply(self, request, pk=None):
        inq = self.get_object()
        m = InquiryMessage.objects.create(inquiry=inq, author=request.user, body=request.data.get("body", "")[:4000])
        return response.Response(InquiryMessageSerializer(m).data, status=201)


class OrderViewSet(NetPilotViewSet):
    queryset = Order.objects.prefetch_related("items").select_related("vendor", "buyer")
    serializer_class = OrderSerializer
    module = "market"
    filterset_fields = ["status", "vendor", "buyer"]
    search_fields = ["number"]

    def get_queryset(self):
        u = self.request.user
        if hasattr(u, "vendor") and self.request.query_params.get("mine_as_vendor"):
            return self.queryset.filter(vendor=u.vendor)
        if u.has_code("market.manage"):
            return self.queryset.all()
        q = Q(buyer=u)
        if hasattr(u, "vendor"):
            q |= Q(vendor=u.vendor)
        return self.queryset.filter(q)

    def is_allowed(self, action, user):
        return True

    def is_allowed_object(self, action, user, obj):
        is_vendor = hasattr(user, "vendor") and obj.vendor_id == user.vendor.id
        if action in ("mark_dispatched", "mark_processing"):
            return is_vendor
        if action in ("pay", "confirm_delivery", "cancel"):
            return obj.buyer_id == user.pk
        return is_vendor or obj.buyer_id == user.pk or user.has_code("market.manage")

    def create(self, request, *args, **kwargs):
        order = services.create_order(request.user, request.data.get("items", []), request.data.get("delivery_address", ""),
                                      request.data.get("delivery_phone", ""), request.data.get("promo_code", ""))
        return response.Response(OrderSerializer(order).data, status=201)

    @decorators.action(detail=True, methods=["post"])
    def pay(self, request, pk=None):
        o = self.get_object()
        if o.status != "pending_payment":
            raise ValidationError("Order is not awaiting payment.")
        from apps.payments.serializers import PaymentSerializer
        from apps.payments.services import initiate_payment

        pay = initiate_payment(customer=getattr(request.user, "customer", None), purpose="marketplace", amount=o.total,
                               phone=request.data.get("phone") or request.user.phone, market_order=o, initiated_by=request.user,
                               description="NetPilot Market")
        return response.Response(PaymentSerializer(pay).data, status=201)

    @decorators.action(detail=True, methods=["post"])
    def mark_processing(self, request, pk=None):
        o = self.get_object()
        o.status = "processing"
        o.save(update_fields=["status"])
        return response.Response(OrderSerializer(o).data)

    @decorators.action(detail=True, methods=["post"], url_path="dispatch")
    def mark_dispatched(self, request, pk=None):
        o = self.get_object()
        if o.status not in ("paid", "processing"):
            raise ValidationError("Only paid orders can be dispatched.")
        o.status, o.tracking_reference = "shipped", request.data.get("tracking_reference", "")[:80]
        o.save()
        from apps.notifications.services import notify

        notify(o.buyer, "generic", {"title": f"Order {o.number} dispatched", "body": o.tracking_reference or ""})
        return response.Response(OrderSerializer(o).data)

    @decorators.action(detail=True, methods=["post"])
    def confirm_delivery(self, request, pk=None):
        o = self.get_object()
        if o.status != "shipped":
            raise ValidationError("Order has not been dispatched.")
        o.status, o.delivered_at = "delivered", timezone.now()
        o.save()
        return response.Response(OrderSerializer(o).data)

    @decorators.action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        o = self.get_object()
        if o.status != "pending_payment":
            raise ValidationError("Paid orders must be cancelled via a dispute/refund.")
        o.status = "cancelled"
        o.save(update_fields=["status"])
        for it in o.items.all():
            if it.listing.stock is not None:
                Listing.objects.filter(pk=it.listing_id).update(stock=it.listing.stock + it.quantity)
        return response.Response(OrderSerializer(o).data)


class ReviewViewSet(NetPilotViewSet):
    queryset = Review.objects.select_related("author", "vendor", "listing")
    serializer_class = ReviewSerializer
    module = "market"
    public_actions = {"list", "retrieve"}
    filterset_fields = ["vendor", "listing", "status", "rating"]

    def get_queryset(self):
        u = self.request.user
        if u.is_authenticated and u.has_code("market.manage"):
            return self.queryset.all()
        q = Q(status="published")
        if u.is_authenticated:
            q |= Q(author=u)
        return self.queryset.filter(q)

    def is_allowed(self, action, user):
        if action in ("list", "retrieve", "create", "respond"):
            return True
        return user.has_code("market.manage")

    def is_allowed_object(self, action, user, obj):
        if action == "respond":
            return hasattr(user, "vendor") and obj.vendor_id == user.vendor.id
        return action in ("list", "retrieve") or user.has_code("market.manage")

    def perform_create(self, serializer):
        d = serializer.validated_data
        verified = Order.objects.filter(buyer=self.request.user, vendor=d["vendor"], status="delivered").exists()
        serializer.save(author=self.request.user, is_verified_purchase=verified)

    @decorators.action(detail=True, methods=["post"])
    def moderate(self, request, pk=None):
        self.require("market.manage")
        r = self.get_object()
        r.status = request.data.get("status", "published")
        r.save(update_fields=["status"])
        services.recompute_ratings(r.vendor, r.listing)
        return response.Response(ReviewSerializer(r).data)

    @decorators.action(detail=True, methods=["post"])
    def respond(self, request, pk=None):
        r = self.get_object()
        r.vendor_response = request.data.get("body", "")[:2000]
        r.save(update_fields=["vendor_response"])
        return response.Response(ReviewSerializer(r).data)


class DisputeViewSet(NetPilotViewSet):
    queryset = Dispute.objects.select_related("order__vendor", "raised_by")
    serializer_class = DisputeSerializer
    module = "market"
    filterset_fields = ["status"]

    def get_queryset(self):
        u = self.request.user
        if u.has_code("market.manage"):
            return self.queryset.all()
        q = Q(order__buyer=u)
        if hasattr(u, "vendor"):
            q |= Q(order__vendor=u.vendor)
        return self.queryset.filter(q)

    def is_allowed(self, action, user):
        return action in ("list", "retrieve", "create") or user.has_code("market.manage")

    def is_allowed_object(self, action, user, obj):
        return True

    def perform_create(self, serializer):
        o = serializer.validated_data["order"]
        if o.buyer_id != self.request.user.pk:
            raise PermissionDenied()
        d = serializer.save(raised_by=self.request.user)
        o.status = "disputed"
        o.save(update_fields=["status"])
        from apps.notifications.services import notify, notify_staff

        notify(o.vendor.user, "generic", {"title": f"Dispute on order {o.number}", "body": d.description[:120]})
        notify_staff("market.manage", "generic", {"title": "New marketplace dispute", "body": o.number})

    @decorators.action(detail=True, methods=["post"])
    def resolve(self, request, pk=None):
        self.require("market.manage")
        d = self.get_object()
        d.status, d.resolution, d.resolved_by = request.data.get("status", "resolved_buyer"), request.data.get("resolution", ""), request.user
        d.save()
        if d.status == "resolved_buyer":
            d.order.status = "refunded"
            d.order.save(update_fields=["status"])
        audit("market.dispute_resolved", target=d)
        return response.Response(DisputeSerializer(d).data)


class VendorPayoutViewSet(NetPilotViewSet):
    queryset = VendorPayout.objects.select_related("vendor")
    serializer_class = VendorPayoutSerializer
    module = "market"
    owner_field = "vendor__user"
    http_method_names = ["get", "post"]

    def create(self, request, *args, **kwargs):
        self.require("market.manage")
        from decimal import Decimal

        v = get_object_or_404(Vendor, pk=request.data.get("vendor"))
        cutoff = timezone.now() - __import__("datetime").timedelta(days=7)
        orders = Order.objects.filter(vendor=v, payout_released=False).filter(
            Q(status="delivered") | Q(status="shipped", updated_at__lte=cutoff)).exclude(disputes__status__in=["open", "vendor_response", "under_review"])
        gross = sum((o.total for o in orders), Decimal(0))
        comm = sum((o.commission_amount for o in orders), Decimal(0))
        p = VendorPayout.objects.create(vendor=v, gross=gross, commission=comm, net=gross - comm)
        p.orders.set(orders)
        orders.update(payout_released=True)
        audit("market.payout_created", category="payment", target=p)
        return response.Response(VendorPayoutSerializer(p).data, status=201)


class AdvertisementViewSet(NetPilotViewSet):
    queryset = Advertisement.objects.select_related("vendor", "listing")
    serializer_class = AdvertisementSerializer
    module = "market"
    owner_field = "vendor__user"
    owner_create = True
    public_actions = {"active"}

    def set_owner(self, serializer):
        return {"vendor": _vendor(self.request.user)}

    @decorators.action(detail=False, methods=["get"], permission_classes=[permissions.AllowAny])
    def active(self, request):
        now = timezone.now()
        qs = Advertisement.objects.filter(is_approved=True, starts_at__lte=now, ends_at__gte=now,
                                          placement=request.query_params.get("placement", "homepage"))[:5]
        Advertisement.objects.filter(pk__in=[a.pk for a in qs]).update(impressions=__import__("django.db.models", fromlist=["F"]).F("impressions") + 1)
        return response.Response(AdvertisementSerializer(qs, many=True).data)

    @decorators.action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        self.require("market.manage")
        a = self.get_object()
        a.is_approved = True
        a.save(update_fields=["is_approved"])
        return response.Response(AdvertisementSerializer(a).data)


class MarketStatsView(views.APIView):
    def get(self, request):
        if not request.user.has_code("market.manage"):
            raise PermissionDenied()
        return response.Response(services.market_stats())
