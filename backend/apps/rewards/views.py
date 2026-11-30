from django.conf import settings
from django.db.models import Count, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import decorators, response, views
from rest_framework.exceptions import ValidationError

from apps.core.api import HasCode, NetPilotViewSet
from apps.core.audit import audit
from apps.core.numbers import to_int
from apps.core.reports import export

from . import services
from .models import (
    Campaign,
    PointsTransaction,
    Redemption,
    Referral,
    RewardItem,
    RewardRule,
)
from .serializers import (
    CampaignSerializer,
    PointsTransactionSerializer,
    RedemptionSerializer,
    ReferralSerializer,
    RewardItemSerializer,
    RewardRuleSerializer,
)


def _customer(request):
    c = getattr(request.user, "customer", None)
    if not c:
        raise ValidationError("Customer account required.")
    return c


class LoyaltyDashboardView(views.APIView):
    def get(self, request):
        c = _customer(request)
        rc = services.ensure_referral_code(c)
        pts = PointsTransaction.objects.filter(customer=c, status="posted")
        soon = timezone.now() + __import__("datetime").timedelta(days=30)
        return response.Response({
            "points_balance": services.points_balance(c),
            "points_earned": pts.filter(points__gt=0).aggregate(s=Sum("points"))["s"] or 0,
            "points_redeemed": -(pts.filter(points__lt=0).aggregate(s=Sum("points"))["s"] or 0),
            "expiring_soon": pts.filter(points__gt=0, expires_at__lte=soon, expires_at__gt=timezone.now()).aggregate(s=Sum("points"))["s"] or 0,
            "referral_code": rc.code,
            "referral_link": f"{settings.PUBLIC_SITE_URL}/join?ref={rc.code}",
            "referrals": {"total": c.referrals_made.count(),
                          "by_status": list(c.referrals_made.values("status").annotate(n=Count("id")))},
            "available_rewards": RewardItemSerializer(RewardItem.objects.filter(is_active=True), many=True).data,
            "history": PointsTransactionSerializer(pts[:30], many=True).data,
            "rules": [{"name": r.name, "event": r.get_event_display(), "reward": f"{r.value} {r.get_reward_type_display()}"}
                      for r in RewardRule.objects.filter(is_active=True)],
        })


class ReferralQRView(views.APIView):
    """Returns the referral link encoded for a QR code (rendered client-side)."""

    def get(self, request):
        rc = services.ensure_referral_code(_customer(request))
        return response.Response({"qr_payload": f"{settings.PUBLIC_SITE_URL}/join?ref={rc.code}", "code": rc.code})


class RedeemView(views.APIView):
    def post(self, request):
        item = get_object_or_404(RewardItem, pk=request.data.get("item"))
        return response.Response(RedemptionSerializer(services.redeem(_customer(request), item)).data, status=201)


class ReferralViewSet(NetPilotViewSet):
    queryset = Referral.objects.select_related("referrer", "referred")
    serializer_class = ReferralSerializer
    module = "rewards"
    owner_field = "referrer__user"
    http_method_names = ["get", "post"]
    filterset_fields = ["status"]

    def create(self, request, *args, **kwargs):
        raise ValidationError("Referrals are created when a new customer signs up with a code.")

    @decorators.action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        self.require("rewards.manage")
        r = self.get_object()
        r.status = "rejected"
        r.fraud_flags = list(set(r.fraud_flags + ["manual_review"]))
        r.save()
        audit("rewards.referral_rejected", target=r)
        return response.Response(ReferralSerializer(r).data)

    @decorators.action(detail=False, methods=["get"])
    def flagged(self, request):
        self.require("rewards.view")
        return response.Response(ReferralSerializer(self.get_queryset().exclude(fraud_flags=[]), many=True).data)


class CampaignViewSet(NetPilotViewSet):
    queryset = Campaign.objects.all()
    serializer_class = CampaignSerializer
    module = "rewards"


class RewardRuleViewSet(NetPilotViewSet):
    queryset = RewardRule.objects.all()
    serializer_class = RewardRuleSerializer
    module = "rewards"


class RewardItemViewSet(NetPilotViewSet):
    queryset = RewardItem.objects.all()
    serializer_class = RewardItemSerializer
    module = "rewards"


class PointsTransactionViewSet(NetPilotViewSet):
    queryset = PointsTransaction.objects.select_related("customer")
    serializer_class = PointsTransactionSerializer
    module = "rewards"
    owner_field = "customer__user"
    http_method_names = ["get", "post"]
    filterset_fields = ["status", "customer", "rule"]

    def create(self, request, *args, **kwargs):
        """Special/manual reward — always pending approval by a second person."""
        self.require("rewards.manage")
        from apps.customers.models import Customer

        c = get_object_or_404(Customer, pk=request.data.get("customer"))
        import secrets

        tx = PointsTransaction.objects.create(customer=c, points=to_int(request.data.get("points"), 0),
                                              reason=request.data.get("reason", "Special reward")[:255], status="pending_approval",
                                              idempotency_key=f"manual:{secrets.token_hex(8)}")
        audit("rewards.special_requested", target=tx)
        return response.Response(PointsTransactionSerializer(tx).data, status=201)

    @decorators.action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        self.require("rewards.manage")
        tx = self.get_object()
        if tx.status != "pending_approval":
            raise ValidationError("Not pending.")
        tx.status, tx.approved_by = "posted", request.user
        tx.save()
        audit("rewards.special_approved", target=tx)
        return response.Response(PointsTransactionSerializer(tx).data)


class RedemptionViewSet(NetPilotViewSet):
    queryset = Redemption.objects.select_related("item", "customer")
    serializer_class = RedemptionSerializer
    module = "rewards"
    owner_field = "customer__user"
    http_method_names = ["get"]


class LoyaltyReportView(views.APIView):
    permission_classes = [HasCode.of("rewards.view")]

    def get(self, request):
        pts = PointsTransaction.objects.filter(status="posted")
        data = {"points_issued": pts.filter(points__gt=0).aggregate(s=Sum("points"))["s"] or 0,
                "points_redeemed": -(pts.filter(points__lt=0).aggregate(s=Sum("points"))["s"] or 0),
                "referrals": list(Referral.objects.values("status").annotate(n=Count("id"))),
                "top_referrers": list(Referral.objects.filter(status="rewarded").values("referrer__account_number")
                                      .annotate(n=Count("id")).order_by("-n")[:10]),
                "redemptions_by_item": list(Redemption.objects.values("item__name").annotate(n=Count("id")))}
        if request.query_params.get("export"):
            return export(request, "loyalty", "Loyalty report", ["Metric", "Value"],
                          [("Points issued", data["points_issued"]), ("Points redeemed", data["points_redeemed"])])
        return response.Response(data)
