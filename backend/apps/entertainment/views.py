from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import decorators, permissions, response, views

from apps.core.api import NetPilotViewSet

from .models import (CatalogItem, ContentCategory, ContentPartner, PartnerAccountLink, PromotionalPackage, ReferralClick,
                     WatchlistEntry)
from .serializers import (CatalogItemSerializer, ContentCategorySerializer, ContentPartnerSerializer,
                          PartnerAccountLinkSerializer, PromotionalPackageSerializer, WatchlistEntrySerializer)


class PublicCatalog(NetPilotViewSet):
    module = "entertainment"
    public_actions = {"list", "retrieve"}

    def public_queryset(self, qs):
        return qs.filter(is_active=True) if hasattr(qs.model, "is_active") else qs

    def get_queryset(self):
        u = self.request.user
        if u.is_authenticated and u.has_code("entertainment.manage"):
            return self.queryset.all()
        return self.public_queryset(self.queryset.all())

    def is_allowed(self, action, user):
        return action in self.public_actions or (user.is_authenticated and user.has_code("entertainment.manage"))


class ContentPartnerViewSet(PublicCatalog):
    queryset = ContentPartner.objects.all()
    serializer_class = ContentPartnerSerializer
    filterset_fields = ["partner_type"]


class ContentCategoryViewSet(PublicCatalog):
    queryset = ContentCategory.objects.all().order_by("sort_order")
    serializer_class = ContentCategorySerializer


class CatalogItemViewSet(PublicCatalog):
    queryset = CatalogItem.objects.select_related("partner").prefetch_related("categories")
    serializer_class = CatalogItemSerializer
    public_actions = {"list", "retrieve", "open", "recommended"}
    filterset_fields = ["item_type", "partner", "categories", "is_family_friendly", "is_featured"]
    search_fields = ["title", "synopsis", "tags"]

    def public_queryset(self, qs):
        now = timezone.now()
        qs = qs.filter(partner__is_active=True).filter(Q(available_from__isnull=True) | Q(available_from__lte=now)) \
            .filter(Q(available_until__isnull=True) | Q(available_until__gte=now))
        if self.request.query_params.get("family") == "true":
            qs = qs.filter(is_family_friendly=True)
        return qs

    @decorators.action(detail=True, methods=["post"], permission_classes=[permissions.AllowAny])
    def open(self, request, pk=None):
        item = self.get_object()
        ReferralClick.objects.create(partner=item.partner, item=item, user=request.user if request.user.is_authenticated else None)
        return response.Response({"url": item.deep_link, "partner": item.partner.name,
                                  "note": "Opens on the licensed partner's service."})

    @decorators.action(detail=False, methods=["get"], permission_classes=[permissions.AllowAny])
    def recommended(self, request):
        qs = self.get_queryset()
        if request.user.is_authenticated:
            cats = WatchlistEntry.objects.filter(user=request.user).values_list("item__categories", flat=True)
            seen = WatchlistEntry.objects.filter(user=request.user).values_list("item", flat=True)
            if cats:
                qs = qs.filter(categories__in=list(cats)).exclude(pk__in=list(seen)).distinct()
        return response.Response(CatalogItemSerializer(qs.order_by("-is_featured", "-created_at")[:20], many=True).data)


class WatchlistViewSet(NetPilotViewSet):
    queryset = WatchlistEntry.objects.select_related("item__partner")
    serializer_class = WatchlistEntrySerializer
    module = "entertainment"
    owner_field = "user"
    owner_create = True
    owner_actions = {"list", "retrieve", "create", "partial_update", "destroy"}

    def set_owner(self, serializer):
        return {"user": self.request.user}


class PartnerAccountLinkViewSet(NetPilotViewSet):
    queryset = PartnerAccountLink.objects.select_related("partner")
    serializer_class = PartnerAccountLinkSerializer
    module = "entertainment"
    owner_field = "user"
    owner_create = True
    owner_actions = {"list", "retrieve", "create", "destroy"}

    def set_owner(self, serializer):
        return {"user": self.request.user, "status": "unknown" if not serializer.validated_data["partner"].supports_subscription_status_api else "pending"}


class PromotionalPackageViewSet(PublicCatalog):
    queryset = PromotionalPackage.objects.prefetch_related("partners")
    serializer_class = PromotionalPackageSerializer


class EntertainmentAnalyticsView(views.APIView):
    def get(self, request):
        if not request.user.has_code("entertainment.manage"):
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied()
        return response.Response({
            "clicks_by_partner": list(ReferralClick.objects.values("partner__name").annotate(n=Count("id")).order_by("-n")),
            "top_items": list(ReferralClick.objects.exclude(item=None).values("item__title").annotate(n=Count("id")).order_by("-n")[:15]),
            "watchlist_entries": WatchlistEntry.objects.count(),
        })
