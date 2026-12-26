from django.conf import settings
from django.db import transaction
from django.db.models import Prefetch
from django.utils import timezone
from rest_framework import decorators, response, status
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.catalog.models import Product
from apps.core.api import NetPilotViewSet
from apps.core.audit import audit
from apps.core.numbers import to_int
from apps.core.reports import export

from . import services
from .models import CancellationRequest, ScheduledChange, Subscription
from .serializers import (
    CancellationRequestSerializer,
    ScheduledChangeSerializer,
    SubscribeSerializer,
    SubscriptionEventSerializer,
    SubscriptionSerializer,
)


class SubscriptionViewSet(NetPilotViewSet):
    queryset = Subscription.objects.select_related("customer__user", "package__internet", "pppoe").prefetch_related(
        Prefetch("scheduled_changes", to_attr="_np_sched",
                 queryset=ScheduledChange.objects.filter(status="scheduled").select_related("new_package").order_by("-created_at")))
    serializer_class = SubscriptionSerializer
    module = "subscriptions"
    owner_field = "customer__user"
    # Customers change packages through upgrade_quote/upgrade (pay the difference); change_package is staff-only.
    owner_actions = {"list", "retrieve", "subscribe", "renew", "cancel_order", "upgrade_quote", "change_options", "upgrade", "schedule_change", "cancel",
                     "events", "diagnose", "toggle_auto_renew"}
    audit_category = "subscription"
    filterset_fields = ["status", "package", "customer", "is_trial", "auto_renew"]
    search_fields = ["customer__account_number", "customer__user__email", "package__name", "pppoe__username"]
    ordering_fields = ["expires_at", "created_at"]

    def _customer_for(self, request):
        cid = request.data.get("customer")
        if cid and request.user.has_code("subscriptions.manage"):
            from apps.customers.models import Customer

            return Customer.objects.get(pk=cid)
        customer = getattr(request.user, "customer", None)
        if not customer:
            raise ValidationError("A customer account is required.")
        return customer

    @decorators.action(detail=False, methods=["post"])
    @transaction.atomic
    def subscribe(self, request):
        """Customer chooses a package. Creates a pending subscription and (optionally) starts M-Pesa payment.
        Service activates only when the payment callback is verified."""
        s = SubscribeSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        customer = self._customer_for(request)
        product = Product.objects.filter(pk=s.validated_data["package"], is_active=True).first()
        if not product or not product.is_available(customer.coverage_zone):
            raise ValidationError({"package": "This package is not available."})
        if not request.user.is_staff_member and not product.self_purchase:
            raise ValidationError({"package": "This package is set up by our team. Contact us to get it."})
        # A package choice is an order until it's paid: reuse an open unpaid order for the same package
        # instead of piling up new ones, and never show it as the customer's service before payment.
        loc_id = s.validated_data.get("location")
        if loc_id and not customer.locations.filter(pk=loc_id).exists():
            raise ValidationError({"location": "Choose one of your own addresses."})
        sub = customer.subscriptions.filter(package=product, status="awaiting_payment").order_by("-created_at").first()
        if sub is None:
            sub = Subscription.objects.create(customer=customer, package=product, status="awaiting_payment",
                                              location_id=s.validated_data.get("location"))
        services.log(sub, "created", request.user)
        payload = {"subscription": SubscriptionSerializer(sub).data}
        if s.validated_data["pay_now"]:
            from apps.payments.services import initiate_payment

            pay = initiate_payment(customer=customer, purpose="subscription", subscription=sub, product=product,
                                   phone=s.validated_data.get("phone") or customer.user.phone,
                                   promo_code=s.validated_data.get("promo_code", ""), initiated_by=request.user)
            from apps.payments.serializers import PaymentSerializer

            payload["payment"] = PaymentSerializer(pay).data
        return response.Response(payload, status=status.HTTP_201_CREATED)

    @decorators.action(detail=True, methods=["post"])
    def cancel_order(self, request, pk=None):
        """Customer cancels a package they chose but haven't paid for (nothing was charged)."""
        sub = self.get_object()
        if sub.status != "awaiting_payment":
            raise ValidationError("Only unpaid orders can be cancelled here.")
        if sub.payments.filter(status__in=["processing", "pending"]).exists():
            raise ValidationError("A payment for this order is still being confirmed. Please wait a minute.")
        sub.status = "cancelled"
        sub.save(update_fields=["status", "updated_at"])
        services.log(sub, "order_cancelled", request.user)
        return response.Response(SubscriptionSerializer(sub).data)

    @decorators.action(detail=True, methods=["post"])
    def renew(self, request, pk=None):
        sub = self.get_object()
        if sub.status == "cancelled":
            raise ValidationError("Cancelled subscriptions cannot be renewed.")
        from apps.payments.serializers import PaymentSerializer
        from apps.payments.services import initiate_payment

        # A downgrade booked for this renewal: renew at the new (lower) price.
        booked = services.booked_change(sub)
        product = booked.new_package if booked else sub.package
        pay = initiate_payment(customer=sub.customer, purpose="renewal", subscription=sub, product=product,
                               phone=request.data.get("phone") or sub.customer.user.phone,
                               promo_code=request.data.get("promo_code", ""), initiated_by=request.user)
        return response.Response(PaymentSerializer(pay).data, status=201)

    def _target_package(self, request):
        new = Product.objects.filter(pk=request.data.get("package") or request.query_params.get("to"), is_active=True).first()
        if not new:
            raise ValidationError({"package": "Choose a package."})
        if not request.user.is_staff_member and not new.self_purchase:
            raise ValidationError({"package": "This package is set up by our team. Contact us to move to it."})
        return new

    @decorators.action(detail=True, methods=["get"])
    def upgrade_quote(self, request, pk=None):
        """What changing to ?to=<package id> would cost now, with a plain-language breakdown."""
        return response.Response(services.quote_package_change(self.get_object(), self._target_package(request)))

    @decorators.action(detail=True, methods=["get"])
    def change_options(self, request, pk=None):
        """Every package this subscription can move to, each with the amount to top up now or the saving per period."""
        return response.Response(services.package_change_options(self.get_object(), customer_view=not request.user.is_staff_member))

    @decorators.action(detail=True, methods=["post"])
    def upgrade(self, request, pk=None):
        """Upgrade: charge the prorated difference by STK (or Paybill with the account number); the package switches
        automatically once the payment is verified. Downgrade: scheduled for the next renewal. Not running: switch now."""
        sub = self.get_object()
        new = self._target_package(request)
        if not request.user.is_staff_member:
            if sub.status in ("pending_installation", "pending", "awaiting_payment") and \
                    sub.payments.filter(status__in=["completed", "processing", "pending", "review"]).exists():
                # Paid (or being paid) and not started yet: switching now would start the dearer plan on the cheaper money.
                raise ValidationError({"package": "This plan is already paid (or a payment is being confirmed). "
                                                  "Contact us to change it before it starts."})
        quote = services.quote_package_change(sub, new)
        if quote["kind"] == "downgrade" and not request.user.is_staff_member and any(
                services.paid_for_change(c) for c in ScheduledChange.objects.filter(subscription=sub, status="scheduled")):
            raise ValidationError({"package": "Your next renewal is already paid for the plan you booked, so it can't be changed now."})
        out = {"quote": quote, "account_number": sub.customer.account_number}
        if quote["kind"] == "upgrade":
            from apps.payments.serializers import PaymentSerializer
            from apps.payments.services import initiate_payment

            pay = initiate_payment(customer=sub.customer, purpose="upgrade", subscription=sub, product=new,
                                   amount=quote["amount_due"], phone=request.data.get("phone") or sub.customer.user.phone,
                                   initiated_by=request.user, description=f"Upgrade to {new.name}"[:13])
            services.log(sub, "upgrade_requested", request.user, to=new.code, amount=quote["amount_due"], payment=pay.pk)
            out["payment"] = PaymentSerializer(pay).data
        elif quote["kind"] == "downgrade":
            ScheduledChange.objects.filter(subscription=sub, status="scheduled").update(status="cancelled")
            sc = ScheduledChange.objects.create(subscription=sub, new_package=new, effective_at=sub.expires_at,
                                                requested_by=request.user, note="Downgrade at renewal")
            out["scheduled"] = ScheduledChangeSerializer(sc).data
        else:
            services.change_package(sub, new, actor=request.user, prorate=False)
            out["subscription"] = SubscriptionSerializer(sub).data
        return response.Response(out, status=201)

    @decorators.action(detail=True, methods=["post"])
    def change_package(self, request, pk=None):
        sub = self.get_object()
        new = Product.objects.filter(pk=request.data.get("package"), is_active=True).first()
        if not new:
            raise ValidationError({"package": "Unknown package."})
        services.change_package(sub, new, actor=request.user, prorate=True)
        return response.Response(SubscriptionSerializer(sub).data)

    @decorators.action(detail=True, methods=["post"])
    def schedule_change(self, request, pk=None):
        sub = self.get_object()
        effective = request.data.get("effective_at") or sub.expires_at
        if not request.user.is_staff_member:
            # Customers book a change for their next renewal only (and only to packages they may buy). Moving sooner
            # is an upgrade, which charges the difference — otherwise a faster plan could be had for free until renewal.
            new = self._target_package(request)
            if not sub.expires_at:
                raise ValidationError({"effective_at": "Your plan isn't running — choose the new package when you renew."})
            effective = sub.expires_at
            request_package = new.pk
        else:
            request_package = request.data.get("package")
        s = ScheduledChangeSerializer(data={"subscription": sub.pk, "new_package": request_package,
                                            "effective_at": effective,
                                            "note": request.data.get("note", "")})
        s.is_valid(raise_exception=True)
        if s.validated_data["effective_at"] <= timezone.now():
            raise ValidationError({"effective_at": "Must be in the future."})
        s.save(requested_by=request.user)
        return response.Response(s.data, status=201)

    @decorators.action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        sub = self.get_object()
        open_req = sub.cancellations.filter(status="pending").first()
        if open_req:
            return response.Response(CancellationRequestSerializer(open_req).data)  # one open request at a time
        s = CancellationRequestSerializer(data={"subscription": sub.pk, "reason": request.data.get("reason", "other"),
                                                "details": request.data.get("details", "")})
        s.is_valid(raise_exception=True)
        req = s.save()
        from apps.rewards.services import retention_offer_for

        offer = retention_offer_for(sub)
        if offer:
            req.retention_offer = offer
            req.save(update_fields=["retention_offer"])
        return response.Response(CancellationRequestSerializer(req).data, status=201)

    @decorators.action(detail=True, methods=["post"])
    def toggle_auto_renew(self, request, pk=None):
        sub = self.get_object()
        sub.auto_renew = bool(request.data.get("auto_renew", not sub.auto_renew))
        sub.save(update_fields=["auto_renew"])
        return response.Response(SubscriptionSerializer(sub).data)

    @decorators.action(detail=True, methods=["get"])
    def events(self, request, pk=None):
        return response.Response(SubscriptionEventSerializer(self.get_object().events.all()[:100], many=True).data)

    @decorators.action(detail=True, methods=["post"])
    def diagnose(self, request, pk=None):
        from apps.network.diagnostics import run_diagnostics

        return response.Response(run_diagnostics(self.get_object()))

    # ---- staff operations
    @decorators.action(detail=True, methods=["post"])
    def suspend(self, request, pk=None):
        self.require("subscriptions.manage")
        services.suspend_subscription(self.get_object(), reason=request.data.get("reason", ""), actor=request.user)
        return response.Response(SubscriptionSerializer(self.get_object()).data)

    @decorators.action(detail=True, methods=["post"])
    def restore(self, request, pk=None):
        self.require("subscriptions.manage")
        services.restore_subscription(self.get_object(), actor=request.user)
        return response.Response(SubscriptionSerializer(self.get_object()).data)

    @decorators.action(detail=True, methods=["post"])
    def manual_activate(self, request, pk=None):
        """Activate without payment (e.g. trial, goodwill). Requires both subscription and financial adjustment rights."""
        self.require("subscriptions.manage")
        if request.user.role not in ("super_admin", "isp_owner"):  # internet without payment: the owner decides
            raise PermissionDenied("Only the owner can activate a plan without payment.")
        reason = request.data.get("reason", "").strip()
        if not reason:
            raise ValidationError({"reason": "A reason is required for manual activation."})
        days = to_int(request.data.get("days"), 0) or None
        if days and days < 0:
            raise ValidationError({"days": "Enter a positive number of days."})
        limit = getattr(settings, "NETPILOT_STAFF_FREE_DAYS_LIMIT", 31)
        if days and days > limit and request.user.role not in ("super_admin", "isp_owner"):
            raise PermissionDenied(f"Staff can give at most {limit} free days at a time. Ask the owner for more.")
        sub = services.activate_or_extend(self.get_object(), minutes=days * 1440 if days else None, actor=request.user)
        audit("subscription.manual_activate", category="payment", target=sub, metadata={"reason": reason, "days": days})
        return response.Response(SubscriptionSerializer(sub).data)

    @decorators.action(detail=False, methods=["get"])
    def export(self, request):
        self.require("subscriptions.view")
        qs = self.filter_queryset(self.get_queryset())[:10000]
        return export(request, "subscriptions", "Subscriptions",
                      ["Account", "Customer", "Package", "Status", "Starts", "Expires", "Auto-renew"],
                      ((s.customer.account_number, s.customer.display_name, s.package.name, s.status, s.starts_at,
                        s.expires_at, s.auto_renew) for s in qs))


class ScheduledChangeViewSet(NetPilotViewSet):
    queryset = ScheduledChange.objects.select_related("subscription", "new_package")
    serializer_class = ScheduledChangeSerializer
    module = "subscriptions"
    owner_field = "subscription__customer__user"
    owner_actions = {"list", "retrieve", "destroy"}
    filterset_fields = ["status", "subscription"]

    def perform_destroy(self, instance):
        from .services import paid_for_change

        if paid_for_change(instance) and self.request.user.role not in ("super_admin", "isp_owner"):
            raise ValidationError("The renewal at this plan's price is already paid, so this change can't be cancelled. "
                                  "Contact us if something is wrong.")
        instance.status = "cancelled"
        instance.save()
        audit("subscription.scheduled_change_cancelled", category="subscription", target=instance.subscription,
              metadata={"change": instance.pk})


class CancellationRequestViewSet(NetPilotViewSet):
    queryset = CancellationRequest.objects.select_related("subscription__customer")
    serializer_class = CancellationRequestSerializer
    module = "subscriptions"
    owner_field = "subscription__customer__user"
    owner_actions = {"list", "retrieve", "withdraw", "accept_offer"}
    filterset_fields = ["status", "reason"]

    @decorators.action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        self.require("subscriptions.manage")
        req = self.get_object()
        sub = req.subscription
        req.status, req.handled_by = "approved", request.user
        req.effective_at = sub.expires_at or timezone.now()
        req.save()
        sub.auto_renew = False
        sub.cancelled_at = timezone.now()
        sub.status = "cancelled" if not sub.expires_at or sub.expires_at <= timezone.now() else sub.status
        sub.save()
        services.log(sub, "cancellation_approved", request.user)
        return response.Response(CancellationRequestSerializer(req).data)

    @decorators.action(detail=True, methods=["post"])
    def withdraw(self, request, pk=None):
        req = self.get_object()
        if req.status != "pending":
            # A request that was settled (approved, or kept with the free days) can't be reopened and replayed.
            raise ValidationError("This request is already settled.")
        req.status = "withdrawn"
        req.save()
        return response.Response(CancellationRequestSerializer(req).data)

    @decorators.action(detail=True, methods=["post"])
    @transaction.atomic
    def accept_offer(self, request, pk=None):
        req = CancellationRequest.objects.select_for_update().get(pk=self.get_object().pk)
        if not req.retention_offer or req.status != "pending":
            raise ValidationError("No offer to accept.")
        from apps.customers.models import Customer
        from apps.rewards.services import apply_retention_offer, retention_used_recently

        Customer.objects.select_for_update().filter(pk=req.subscription.customer_id).first()  # one at a time per customer
        if retention_used_recently(req.subscription.customer):
            raise ValidationError("This offer is no longer available (free days were already given in the last 6 months).")
        apply_retention_offer(req)
        req.status = "retained"
        req.save()
        return response.Response(CancellationRequestSerializer(req).data)
