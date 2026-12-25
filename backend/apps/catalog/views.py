from rest_framework.exceptions import PermissionDenied
from rest_framework import decorators, permissions, response

from apps.core.api import NetPilotViewSet

from .models import Bundle, Product, Promotion
from .serializers import (BundleSerializer, ProductSerializer, PromotionSerializer, PublicProductSerializer,
                          QuoteSerializer, RecommendSerializer)
from .services import price_quote, recommend_packages


class ProductViewSet(NetPilotViewSet):
    """Public: active public products. Staff with catalog.manage: full CRUD."""

    queryset = Product.objects.select_related("internet").prefetch_related("available_zones")
    module = "catalog"
    public_actions = {"list", "retrieve", "recommend", "quote"}
    filterset_fields = ["category", "audience", "billing_period", "billing_type", "is_active", "is_featured"]
    search_fields = ["name", "code", "description"]
    ordering_fields = ["price", "sort_order", "name"]
    audit_category = "subscription"

    VALUE_FIELDS = ("price", "duration_minutes", "billing_period", "setup_fee", "happy_price")

    def create(self, request, *args, **kwargs):
        if getattr(request.user, "role", "") not in ("super_admin", "isp_owner"):
            raise PermissionDenied("Only the owner can create a package (it sets a price and what it buys).")
        return super().create(request, *args, **kwargs)

    def perform_update(self, serializer):
        inst = serializer.instance
        moved = [f for f in self.VALUE_FIELDS if f in serializer.validated_data and serializer.validated_data[f] != getattr(inst, f, None)]
        if moved and getattr(self.request.user, "role", "") not in ("super_admin", "isp_owner"):
            raise PermissionDenied(f"Only the owner can change a package's price or length ({', '.join(moved)}).")
        super().perform_update(serializer)

    def get_serializer_class(self):
        user = self.request.user
        if user.is_authenticated and user.has_code("catalog.view"):
            return ProductSerializer
        return PublicProductSerializer

    def public_queryset(self, qs):
        qs = qs.filter(is_active=True, is_public=True, self_purchase=True)
        zone = self.request.query_params.get("zone")
        if zone:
            from django.db.models import Q

            qs = qs.filter(Q(available_zones__isnull=True) | Q(available_zones=zone)).distinct()
        return qs

    def get_queryset(self):
        user = self.request.user
        if user.is_authenticated and not user.has_code("catalog.view"):
            return self.public_queryset(self.base_queryset())
        return super().get_queryset()

    @decorators.action(detail=False, methods=["post"], permission_classes=[permissions.AllowAny])
    def recommend(self, request):
        s = RecommendSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return response.Response(recommend_packages(**s.validated_data))

    @decorators.action(detail=False, methods=["post"], permission_classes=[permissions.AllowAny])
    def quote(self, request):
        s = QuoteSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        customer = getattr(request.user, "customer", None) if request.user.is_authenticated else None
        return response.Response(price_quote(s.validated_data["product"], customer, s.validated_data.get("promo_code", ""),
                                             s.validated_data["include_setup"]))


class BundleViewSet(NetPilotViewSet):
    queryset = Bundle.objects.prefetch_related("products")
    serializer_class = BundleSerializer
    module = "catalog"
    public_actions = {"list", "retrieve"}

    def public_queryset(self, qs):
        return qs.filter(is_active=True, is_public=True)

    def get_queryset(self):
        user = self.request.user
        if user.is_authenticated and not user.has_code("catalog.view"):
            return self.public_queryset(self.base_queryset())
        return super().get_queryset()


class PromotionViewSet(NetPilotViewSet):
    queryset = Promotion.objects.prefetch_related("products")
    serializer_class = PromotionSerializer
    module = "catalog"
    filterset_fields = ["is_active", "discount_type"]

    def _owner_only(self):
        if getattr(self.request.user, "role", "") not in ("super_admin", "isp_owner"):
            raise PermissionDenied("Only the owner can create or change promotion codes (discounts and free days are money).")

    def create(self, request, *args, **kwargs):
        self._owner_only()
        return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        self._owner_only()
        return super().update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        self._owner_only()
        return super().destroy(request, *args, **kwargs)
