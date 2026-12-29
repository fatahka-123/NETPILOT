import logging
from decimal import Decimal

from django.conf import settings
from django.utils import timezone
from django.shortcuts import get_object_or_404
from rest_framework import decorators, permissions, response, throttling, views
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.api import HasCode, NetPilotViewSet
from apps.core.audit import audit
from apps.core.middleware import client_ip
from apps.core.numbers import to_int
from apps.core.reports import export, pdf_response

from . import services
from .analytics import cash_flow, financial_summary
from .models import (
    Expense,
    Invoice,
    Payment,
    PaymentCallback,
    Receipt,
    ReconciliationRun,
    Refund,
    Supplier,
    WalletTransaction,
)
from .serializers import (
    ExpenseSerializer,
    InvoiceSerializer,
    ManualPaymentSerializer,
    PayInitSerializer,
    PaymentCallbackSerializer,
    PaymentSerializer,
    ReceiptSerializer,
    ReconciliationRunSerializer,
    RefundSerializer,
    SupplierSerializer,
    WalletAdjustSerializer,
    WalletTransactionSerializer,
)
from .wallet import add_credit, wallet_balance


logger = logging.getLogger("netpilot.mpesa")


class PaymentThrottle(throttling.UserRateThrottle):
    scope = "payments"


class PaymentViewSet(NetPilotViewSet):
    queryset = Payment.objects.select_related("customer__user", "product", "subscription", "receipt")
    serializer_class = PaymentSerializer
    module = "payments"
    owner_field = "customer__user"
    owner_actions = {"list", "retrieve", "pay", "status", "simulate", "stop_waiting"}
    http_method_names = ["get", "post", "head", "options"]
    audit_category = "payment"
    filterset_fields = {"status": ["exact", "in"], "method": ["exact"], "purpose": ["exact"], "customer": ["exact"],
                        "is_demo": ["exact"], "environment": ["exact"], "provisioning_status": ["exact"],
                        "created_at": ["gte", "lte", "date"]}
    search_fields = ["reference", "mpesa_receipt", "phone", "payer_phone", "customer__account_number",
                     "customer__user__first_name", "customer__user__last_name", "checkout_request_id"]
    ordering_fields = ["created_at", "amount"]

    def create(self, request, *args, **kwargs):
        raise ValidationError("Use the pay action or a subscription/hotspot purchase to start a payment.")

    def _network_staff(self, user):
        return self.action == "retry_activation" and user.is_authenticated and user.has_code("network.provision")

    def is_allowed(self, action, user):
        return self._network_staff(user) or super().is_allowed(action, user)

    def is_allowed_object(self, action, user, obj):
        return self._network_staff(user) or super().is_allowed_object(action, user, obj)

    def get_queryset(self):
        if self._network_staff(self.request.user):
            return self.queryset.all()
        return super().get_queryset()

    @decorators.action(detail=False, methods=["post"], throttle_classes=[PaymentThrottle])
    def pay(self, request):
        """Customer-initiated STK push for an account top-up or an invoice."""
        s = PayInitSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        customer = getattr(request.user, "customer", None)
        if not customer:
            raise ValidationError("Customer account required.")
        d = s.validated_data
        invoice = None
        if d["purpose"] == "invoice":
            invoice = get_object_or_404(Invoice, pk=d.get("invoice"), customer=customer)
            if invoice.status in ("paid", "void", "draft"):
                raise ValidationError({"invoice": "This invoice can't be paid."})
            amount = d.get("amount") or invoice.balance
            if not 0 < Decimal(amount) <= Decimal(invoice.balance):
                raise ValidationError({"amount": f"Pay between KES 1 and the balance of KES {invoice.balance}."})
        else:
            amount = d.get("amount")
            if not amount:
                raise ValidationError({"amount": "Amount is required."})
        if not Decimal(1) <= Decimal(amount) <= Decimal(250000):
            raise ValidationError({"amount": "M-Pesa takes KES 1 to 250,000 per payment."})
        pay = services.initiate_payment(customer=customer, purpose=d["purpose"], amount=amount, invoice=invoice,
                                        phone=d["phone"], initiated_by=request.user, idempotency_key=d.get("idempotency_key"))
        return response.Response(PaymentSerializer(pay).data, status=201)

    @decorators.action(detail=True, methods=["get"])
    def status(self, request, pk=None):
        p = self.get_object()
        if p.status in ("processing", "pending"):
            # The customer is watching this screen: ask Safaricom directly instead of waiting for its message.
            services.check_pending_now(p)
            p.refresh_from_db()
        r = getattr(p, "receipt", None)
        return response.Response({"id": p.id, "status": p.status, "status_label": p.get_status_display(),
                                  "receipt": p.mpesa_receipt, "result": p.result_description,
                                  "fulfilled": bool(p.fulfilled_at), "demo": p.is_demo, "environment": p.environment,
                                  "reference": p.reference, "amount": str(p.amount),
                                  "account_number": p.customer.account_number if p.customer else None,
                                  "provisioning_status": p.provisioning_status,
                                  "unconfirmed_request": p.fulfilment_error == "unconfirmed_request",
                                  "receipt_id": r.id if r else None, "receipt_number": r.number if r else None})

    @decorators.action(detail=True, methods=["post"], url_path="stop-waiting")
    def stop_waiting(self, request, pk=None):
        """The customer got no prompt (or closed it): stop waiting so they can send a fresh one.
        If Safaricom later says this one was paid after all, it still completes."""
        p = self.get_object()
        if p.status in ("processing", "pending"):
            if (timezone.now() - p.created_at).total_seconds() < 20:
                return response.Response({"detail": "Give the prompt a few more seconds to arrive."}, status=400)
            services.check_pending_now(p, min_age=0, every=1)  # one last look first
            p.refresh_from_db()
            if p.status in ("processing", "pending"):
                services.give_up_waiting(p, "Stopped waiting for this prompt so a new one can be sent. No money was taken.",
                                         notify=False)
                p.refresh_from_db()
        return response.Response({"id": p.id, "status": p.status, "result": p.result_description})

    @decorators.action(detail=True, methods=["post"])
    def simulate(self, request, pk=None):
        """Demo mode only: simulate the customer completing (or cancelling) the STK prompt."""
        p = self.get_object()
        if settings.ENVIRONMENT == "production" and not p.is_demo:
            raise PermissionDenied()
        ok, result = services.simulate_demo_callback(p, success=request.data.get("success", True) is not False)
        p.refresh_from_db()
        return response.Response({"result": result, "payment": PaymentSerializer(p).data})

    @decorators.action(detail=True, methods=["post"])
    def retry_activation(self, request, pk=None):
        """Manual recovery: run the router step again for a paid payment whose internet activation failed."""
        if not (request.user.has_code("network.provision") or request.user.has_code("payments.manage")):
            raise PermissionDenied("You don't have access to retry activations.")
        p = self.get_object()
        if p.status != "completed" or not p.fulfilled_at:
            raise ValidationError("Only paid and fulfilled payments can be activated.")
        from .provisioning_state import retry

        status = retry(p, actor=request.user)
        p.refresh_from_db()
        return response.Response({"provisioning_status": status, "payment": PaymentSerializer(p).data})

    @decorators.action(detail=True, methods=["get"])
    def callbacks(self, request, pk=None):
        """Every message Safaricom sent about this payment (for investigating failures)."""
        self.require("payments.manage")
        p = self.get_object()
        return response.Response([{"id": c.id, "kind": c.kind, "received_at": c.received_at, "token_valid": c.token_valid,
                                   "processed": c.processed, "is_duplicate": c.is_duplicate,
                                   "processing_error": c.processing_error,
                                   "result": _redact((c.payload or {}).get("Body", {}).get("stkCallback", c.payload))}
                                  for c in p.callbacks.order_by("received_at")])

    @decorators.action(detail=True, methods=["post"])
    def verify(self, request, pk=None):
        self.require("payments.manage")
        p = self.get_object()
        return response.Response({"status": services.verify_pending(p)})

    @decorators.action(detail=True, methods=["post"])
    def refulfil(self, request, pk=None):
        """Retry fulfilment for a verified payment whose fulfilment failed (e.g. router offline)."""
        self.require("payments.manage")
        p = self.get_object()
        if p.status != "completed":
            raise ValidationError("Only verified payments can be fulfilled.")
        services.fulfil_payment(p.pk)
        p.refresh_from_db()
        return response.Response(PaymentSerializer(p).data)

    @decorators.action(detail=False, methods=["post"])
    def record_manual(self, request):
        self.require("finance.manage")
        s = ManualPaymentSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        from apps.customers.models import Customer
        from apps.subscriptions.models import Subscription

        d = s.validated_data
        customer = get_object_or_404(Customer, pk=d["customer"])
        sub = Subscription.objects.filter(pk=d.get("subscription"), customer=customer).first() if d.get("subscription") else None
        pay = services.record_manual_payment(customer=customer, amount=d["amount"], method=d["method"],
                                             reference=d["reference"], purpose="renewal" if sub else "topup",
                                             subscription=sub, recorded_by=request.user)
        return response.Response(PaymentSerializer(pay).data, status=201)

    @decorators.action(detail=False, methods=["get"])
    def export(self, request):
        self.require("payments.view")
        qs = self.filter_queryset(self.get_queryset())[:20000]
        return export(request, "payments", "Payments",
                      ["Date", "Reference", "M-Pesa receipt", "Account", "Phone", "Purpose", "Method", "Environment",
                       "Amount", "Status", "Activation", "Paid at", "Verified by"],
                      ((p.created_at, p.reference, p.mpesa_receipt, getattr(p.customer, "account_number", ""), p.phone,
                        p.purpose, p.method, p.environment, p.amount, p.get_status_display(),
                        p.get_provisioning_status_display(), p.paid_at, p.verification_method) for p in qs))


class PaymentCallbackViewSet(NetPilotViewSet):
    queryset = PaymentCallback.objects.select_related("payment")
    serializer_class = PaymentCallbackSerializer
    module = "payments"
    view_code = "payments.manage"
    http_method_names = ["get"]
    filterset_fields = ["kind", "processed", "is_duplicate", "token_valid"]


def _redact(data):
    """Payload for display with phone numbers masked to their last 3 digits (numbers or text, at any depth)."""
    import re

    phone = re.compile(r"^(?:254|0)\d{9}$")
    if isinstance(data, dict):
        return {k: _redact(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_redact(v) for v in data]
    if isinstance(data, (int, str)) and phone.match(str(data)):
        s = str(data)
        return s[:3] + "******" + s[-3:]
    return data


def _callback_checks(request, token):
    """Which M-Pesa configuration issued this callback URL (None = unknown token), and the source-IP check."""
    from .mpesa_config import config_for_callback_token

    cfg = config_for_callback_token(token)
    ip = client_ip(request)
    allowed = settings.MPESA["ALLOWED_CALLBACK_IPS"]
    return cfg, (not allowed or ip in allowed), ip


class MpesaCallbackView(views.APIView):
    """Public endpoints Safaricom calls. Protected by an unguessable token in the URL and optional IP allow-list."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = []

    def post(self, request, kind, token):
        cfg, ip_ok, ip = _callback_checks(request, token)
        token_valid = cfg is not None
        logger.info("M-Pesa %s message received from %s (key %s, agent %s)", kind, ip,
                    "valid" if token_valid else "UNKNOWN", request.META.get("HTTP_USER_AGENT", "-")[:60])
        if not token_valid or not ip_ok:
            audit("payment.callback_rejected", category="payment",
                  metadata={"kind": kind, "reason": "bad callback key" if not token_valid else "address not allowed"})
        if kind == "stk":
            ok, _ = services.process_stk_callback(request.data, source_ip=ip, token_valid=token_valid, ip_allowed=ip_ok,
                                                  config=cfg)
            if not ok:
                return response.Response({"ResultCode": 1, "ResultDesc": "Rejected"}, status=403)
            return response.Response({"ResultCode": 0, "ResultDesc": "Accepted"})
        if kind in ("c2b-confirmation", "c2b-validation"):
            return response.Response(services.process_c2b(request.data, source_ip=ip, token_valid=token_valid,
                                                          ip_allowed=ip_ok, confirm=kind == "c2b-confirmation"))
        if kind == "reversal":
            PaymentCallback.objects.create(kind="reversal", payload=request.data, source_ip=ip, token_valid=token_valid,
                                           ip_allowed=ip_ok)
            result = request.data.get("Result", {})
            conv = result.get("ConversationID") or result.get("OriginatorConversationID")
            refund = Refund.objects.filter(provider_reference=conv).first() if token_valid else None
            if refund and refund.status != "completed":  # a repeated callback must not count the refund twice
                refund.status = "completed" if str(result.get("ResultCode")) == "0" else "failed"
                refund.notes = str(result.get("ResultDesc", ""))[:500]
                refund.save()
                if refund.status == "completed":
                    from .services import apply_completed_refund

                    apply_completed_refund(refund)
            return response.Response({"ResultCode": 0, "ResultDesc": "Accepted"})
        return response.Response(status=404)


class InvoiceViewSet(NetPilotViewSet):
    queryset = Invoice.objects.select_related("customer__user").prefetch_related("lines")
    serializer_class = InvoiceSerializer
    module = "finance"
    owner_field = "customer__user"
    owner_actions = {"list", "retrieve", "pdf"}
    filterset_fields = ["status", "customer", "is_recurring"]
    search_fields = ["number", "customer__account_number"]
    audit_category = "payment"

    def staff_queryset(self, qs, user):
        return qs

    def is_staff_reader(self, user):
        return user.has_code("finance.view") or user.has_code("payments.view")

    @decorators.action(detail=True, methods=["post"])
    def issue(self, request, pk=None):
        self.require("finance.manage")
        inv = self.get_object()
        inv.status = "issued"
        inv.save(update_fields=["status"])
        from apps.notifications.services import notify

        notify(inv.customer.user, "invoice_issued", {"number": inv.number, "total": inv.total, "due": inv.due_date})
        return response.Response(InvoiceSerializer(inv).data)

    @decorators.action(detail=True, methods=["post"])
    def void(self, request, pk=None):
        self.require("finance.adjust")
        inv = self.get_object()
        inv.status = "void"
        inv.save(update_fields=["status"])
        audit("invoice.void", category="payment", target=inv)
        return response.Response(InvoiceSerializer(inv).data)

    @decorators.action(detail=True, methods=["get"])
    def pdf(self, request, pk=None):
        inv = self.get_object()
        rows = [(l.description, l.quantity, l.unit_price, f"{l.tax_rate}%", l.line_total) for l in inv.lines.all()]
        rows += [("", "", "", "Subtotal", inv.subtotal), ("", "", "", "VAT", inv.tax_amount), ("", "", "", "Total", inv.total),
                 ("", "", "", "Paid", inv.amount_paid), ("", "", "", "Balance", inv.balance)]
        return pdf_response(inv.number, f"Invoice {inv.number}", ["Description", "Qty", "Unit price", "Tax", "Amount"], rows,
                            subtitle=f"{inv.customer.display_name} · Account {inv.customer.account_number} · "
                                     f"Issued {inv.issue_date} · Due {inv.due_date}")


class ReceiptViewSet(NetPilotViewSet):
    queryset = Receipt.objects.select_related("payment", "customer")
    serializer_class = ReceiptSerializer
    module = "payments"
    owner_field = "customer__user"
    owner_actions = {"list", "retrieve", "pdf"}
    http_method_names = ["get"]

    @decorators.action(detail=True, methods=["get"])
    def pdf(self, request, pk=None):
        r = self.get_object()
        p = r.payment
        rows = [("Receipt number", r.number), ("Date", p.verified_at or p.created_at), ("Description", r.description),
                ("Payment method", p.get_method_display()), ("M-Pesa receipt", p.mpesa_receipt or "—"),
                ("Amount (KES)", r.amount), ("Of which VAT", r.tax_amount)]
        if p.is_demo:
            rows.append(("NOTE", "DEMO TRANSACTION — NOT A REAL PAYMENT"))
        return pdf_response(r.number, "Payment receipt", ["Item", "Value"], rows,
                            subtitle=f"{getattr(r.customer, 'display_name', '')} {getattr(r.customer, 'account_number', '')}")


class RefundViewSet(NetPilotViewSet):
    queryset = Refund.objects.select_related("payment__customer")
    serializer_class = RefundSerializer
    module = "finance"
    manage_code = "finance.adjust"
    view_code = "finance.view"
    filterset_fields = ["status", "method"]
    audit_category = "payment"

    def perform_create(self, serializer):
        r = serializer.save(requested_by=self.request.user)
        audit("payment.refund_requested", category="payment", target=r, metadata={"amount": str(r.amount)})

    @decorators.action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        self.require("finance.adjust")
        return response.Response(RefundSerializer(services.approve_refund(self.get_object(), request.user)).data)

    @decorators.action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        self.require("finance.adjust")
        r = self.get_object()
        r.status, r.approved_by, r.notes = "rejected", request.user, request.data.get("notes", "")
        r.save()
        audit("payment.refund_rejected", category="payment", target=r)
        return response.Response(RefundSerializer(r).data)


class WalletViewSet(NetPilotViewSet):
    queryset = WalletTransaction.objects.select_related("customer")
    serializer_class = WalletTransactionSerializer
    module = "finance"
    view_code = "finance.view"
    manage_code = "finance.adjust"
    owner_field = "customer__user"
    owner_actions = {"list", "retrieve", "balance"}
    http_method_names = ["get", "post"]
    filterset_fields = ["customer", "source"]

    def create(self, request, *args, **kwargs):
        raise ValidationError("Use the adjust action.")

    @decorators.action(detail=False, methods=["get"])
    def balance(self, request):
        customer = getattr(request.user, "customer", None)
        cid = request.query_params.get("customer")
        if cid and request.user.has_code("finance.view"):
            from apps.customers.models import Customer

            customer = get_object_or_404(Customer, pk=cid)
        if not customer:
            raise ValidationError("No customer.")
        return response.Response({"balance": wallet_balance(customer), "currency": "KES",
                                  "note": "Promotional credit — usable only for NetPilot services; not withdrawable."})

    @decorators.action(detail=False, methods=["post"])
    def adjust(self, request):
        self.require("finance.adjust")
        s = WalletAdjustSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        from apps.customers.models import Customer

        d = s.validated_data
        customer = get_object_or_404(Customer, pk=d["customer"])
        if d["amount"] > 0 and request.user.role not in ("super_admin", "isp_owner"):
            # Credit buys internet, so giving it is giving free internet: the owner decides. Staff can still take credit off.
            raise PermissionDenied("Only the owner can add credit to a customer's account.")
        if d["amount"] > 0:
            tx = add_credit(customer, d["amount"], "adjustment", d["reason"], expires_at=d.get("expires_at"),
                            created_by=request.user)
        else:
            from .wallet import spend_credit

            tx = spend_credit(customer, -d["amount"], f"Adjustment: {d['reason']}")
            audit("wallet.debit_adjustment", category="payment", target=customer, metadata={"amount": str(d["amount"])})
        return response.Response(WalletTransactionSerializer(tx).data, status=201)


class SupplierViewSet(NetPilotViewSet):
    queryset = Supplier.objects.all()
    serializer_class = SupplierSerializer
    module = "finance"
    search_fields = ["name", "category"]


class ExpenseViewSet(NetPilotViewSet):
    queryset = Expense.objects.select_related("supplier").defer("receipt_image")
    serializer_class = ExpenseSerializer
    module = "finance"
    manage_code = "expenses.manage"  # accountants record expenses without being able to touch customer payments
    filterset_fields = ["category", "supplier", "is_capital"]
    audit_category = "payment"

    def perform_create(self, serializer):
        e = serializer.save(recorded_by=self.request.user)
        audit("finance.expense_recorded", category="payment", target=e)

    @decorators.action(detail=False, methods=["get"])
    def export(self, request):
        qs = self.filter_queryset(self.get_queryset())
        return export(request, "expenses", "Expenses", ["Date", "Category", "Supplier", "Description", "Amount", "Capex"],
                      ((e.expense_date, e.category, getattr(e.supplier, "name", ""), e.description, e.amount, e.is_capital)
                       for e in qs))

    @decorators.action(detail=True, methods=["get", "post", "delete"], url_path="receipt")
    def receipt(self, request, pk=None):
        """The receipt photo: phone camera picture (shrunk before upload) or a PDF, kept with the expense."""
        from django.http import HttpResponse

        e = self.get_object()
        if request.method == "GET":
            if not e.receipt_type:
                raise ValidationError("No receipt photo on this expense.")
            r = HttpResponse(bytes(e.receipt_image), content_type=e.receipt_type)
            r["Content-Disposition"] = f'inline; filename="receipt-{e.pk}.{e.receipt_type.split("/")[-1]}"'
            r["X-Content-Type-Options"], r["Cache-Control"] = "nosniff", "private, max-age=300"
            return r
        self.require("expenses.manage")
        if request.method == "DELETE":
            Expense.objects.filter(pk=e.pk).update(receipt_image=None, receipt_type="")
            audit("finance.expense_receipt_removed", category="payment", target=e)
            return response.Response({"has_receipt": False})
        f = request.FILES.get("file")
        if not f:
            raise ValidationError({"file": "Choose a photo or PDF of the receipt."})
        if f.size > 3 * 1024 * 1024:
            raise ValidationError({"file": "That file is over 3 MB. Take the photo again or use a smaller PDF."})
        raw = f.read()
        kind = ("image/jpeg" if raw[:3] == b"\xff\xd8\xff" else "image/png" if raw[:8] == b"\x89PNG\r\n\x1a\n"
                else "image/webp" if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP" else "application/pdf" if raw[:5] == b"%PDF-" else "")
        if not kind:
            raise ValidationError({"file": "Only photos (JPG, PNG, WebP) or PDF receipts."})
        Expense.objects.filter(pk=e.pk).update(receipt_image=raw, receipt_type=kind)
        audit("finance.expense_receipt_added", category="payment", target=e, metadata={"type": kind, "bytes": len(raw)})
        return response.Response({"has_receipt": True, "type": kind})


class MoneyToolsView(views.APIView):
    """Cash-up, overdue invoices, profit by area and the M-Pesa statement check (see money_tools.py)."""
    permission_classes = [HasCode.of("finance.view", "payments.view")]

    def get(self, request, tool):
        from datetime import date

        from . import money_tools as mt

        q = request.query_params
        if tool == "cash-up":
            self._need(request, "finance.view")
            try:
                day = date.fromisoformat(q.get("day")) if q.get("day") else timezone.localdate()
            except ValueError:
                raise ValidationError({"day": "Use a date like 2026-12-24."})
            return response.Response(mt.cash_up(day))
        if tool == "overdue":
            self._need(request, "finance.view")
            return response.Response(mt.overdue_invoices())
        if tool == "profit-by-area":
            self._need(request, "finance.view")
            return response.Response(mt.profit_by_area(to_int(q.get("days"), 30)))
        raise ValidationError("Unknown tool.")

    def post(self, request, tool):
        from datetime import date

        from . import money_tools as mt

        d = request.data
        if tool == "cash-up":
            try:
                day = date.fromisoformat(str(d.get("day") or timezone.localdate()))
            except ValueError:
                raise ValidationError({"day": "Use a date like 2026-12-24."})
            c = mt.save_cash_count(day, d.get("staff"), d.get("counted"), d.get("note"), request.user)
            return response.Response({"id": c.pk, "difference": c.difference}, status=201)
        if tool == "overdue":
            return response.Response(mt.remind_invoices(d.get("ids"), d.get("channel"), d.get("text"), request.user))
        if tool == "statement":
            if not request.FILES.get("statement"):
                raise ValidationError({"statement": "Choose the M-Pesa statement file (Excel or CSV)."})
            return response.Response(ReconciliationRunSerializer(mt.check_statement(request.FILES["statement"], request.user)).data, status=201)
        if tool == "statement-credit":
            run = get_object_or_404(ReconciliationRun, pk=to_int(d.get("run"), 0))
            pay = mt.credit_statement_line(run, d.get("receipt"), d.get("customer"), d.get("subscription"), request.user)
            return response.Response(PaymentSerializer(pay).data, status=201)
        raise ValidationError("Unknown tool.")

    @staticmethod
    def _need(request, code):
        if not request.user.has_code(code):
            raise PermissionDenied("You don't have access to this.")


class ReconciliationViewSet(NetPilotViewSet):
    queryset = ReconciliationRun.objects.all()
    serializer_class = ReconciliationRunSerializer
    module = "payments"
    http_method_names = ["get", "post"]

    def create(self, request, *args, **kwargs):
        self.require("payments.manage")
        from .reconciliation import run_reconciliation

        run = run_reconciliation(request.user, request.FILES.get("statement"), days=to_int(request.data.get("days"), 2))
        return response.Response(ReconciliationRunSerializer(run).data, status=201)


class FinanceSummaryView(views.APIView):
    permission_classes = [HasCode.of("finance.view")]  # company income: not for cashiers, support or network staff

    def get(self, request):
        return response.Response(financial_summary(to_int(request.query_params.get("days"), 30)))


class CashFlowView(views.APIView):
    permission_classes = [HasCode.of("finance.view")]

    def get(self, request):
        data = cash_flow(to_int(request.query_params.get("months"), 12))
        if request.query_params.get("export"):
            return export(request, "cash-flow", "Cash flow", ["Month", "Inflow", "Outflow", "Net"],
                          ((r["month"], r["inflow"], r["outflow"], r["net"]) for r in data))
        return response.Response(data)


class FinancialStatementView(views.APIView):
    """Downloadable income statement for a period."""

    permission_classes = [HasCode.of("finance.view")]

    def get(self, request):
        s = financial_summary(to_int(request.query_params.get("days"), 30))
        rows = [("Revenue", s["revenue"]), ("Refunds", -s["refunds"])]
        rows += [(f"Expense: {e['category']}", -e["total"]) for e in s["expenses_by_category"]]
        rows += [("Net operating income", s["net_operating_income"]), ("MRR", s["monthly_recurring_revenue"])]
        return export(request, "income-statement", f"Income statement — last {s['period_days']} days", ["Line", "KES"], rows)


def _customer_from(request, account_number=None):
    from apps.customers.models import Customer

    if account_number and request.user.has_code("finance.view"):
        c = Customer.objects.filter(account_number__iexact=account_number.strip()).first()
        if not c:
            raise ValidationError({"account_number": "No customer with that account number."})
        return c
    c = getattr(request.user, "customer", None)
    if not c:
        raise ValidationError("No customer account is linked to this login.")
    return c


class PaybillInfoView(views.APIView):
    """How a customer pays by M-Pesa Paybill: business number + their unique account number, current balance and
    what the next renewal needs. Staff with finance.view can look up ?account_number=."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        from apps.core.integrations import integration_mode
        from apps.subscriptions.services import home_subscription

        c = _customer_from(request, request.query_params.get("account_number"))
        sub = home_subscription(c)
        mode = integration_mode("mpesa")
        price = sub.package.price if sub else None
        from .mpesa_settings import business_number, mpesa_config

        biz = business_number()
        cfg = mpesa_config()
        return response.Response({
            "business_number": biz or None, "account_name": (cfg and cfg.config.get("account_name")) or settings.MPESA.get("ACCOUNT_NAME") or "NetPilot",
            "payment_type": "Till" if ((cfg and cfg.config.get("transaction_type")) or settings.MPESA["TRANSACTION_TYPE"])
            == "CustomerBuyGoodsOnline" else "Paybill", "account_number": c.account_number, "mode": mode,
            "account_balance": str(c.account_balance), "subscription": sub and {
                "id": sub.id, "package": sub.package.name, "price": str(price), "status": sub.status, "expires_at": sub.expires_at},
            "amount_to_renew": str(max(0, (price or 0) - c.account_balance)) if sub else None,
            "steps": (["Open M-Pesa → Lipa na M-Pesa → Buy Goods and Services", f"Till number: {biz}",
                       "Enter the amount and your PIN",
                       "Then tell support your M-Pesa code so it can be added to your account"]
                      if ((cfg and cfg.config.get("transaction_type")) or settings.MPESA["TRANSACTION_TYPE"])
                      == "CustomerBuyGoodsOnline" and biz else
                      ["Open M-Pesa → Lipa na M-Pesa → Pay Bill",
                       f"Business number: {biz}" if biz else "Business number: shown here once NetPilot's Paybill is connected",
                       f"Account number: {c.account_number}", "Enter the amount and your PIN"]),
            "how_it_works": "Payments to your account number are added to your balance. Each time the balance covers your "
                            "package price, your internet is renewed automatically — pay in full, in parts, or ahead."})


class PaybillSimulateView(views.APIView):
    """DEMO MODE ONLY: simulate Safaricom's Paybill confirmation for an account number, exactly as a real C2B callback
    would arrive. Refused unless the M-Pesa integration is in demo mode."""

    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [throttling.UserRateThrottle]

    def post(self, request):
        from apps.core.live import real_money_required

        if real_money_required():
            raise PermissionDenied("Real internet is connected: Paybill payments can't be simulated.")
        from .mpesa_settings import business_number

        import secrets
        from decimal import Decimal, InvalidOperation

        from apps.core.integrations import integration_mode

        if integration_mode("mpesa") != "demo":
            raise PermissionDenied("Paybill simulation is only available in demo mode.")
        c = _customer_from(request, request.data.get("account_number"))
        try:
            amount = Decimal(str(request.data.get("amount", ""))).quantize(Decimal(1))
        except (InvalidOperation, ValueError):
            raise ValidationError({"amount": "Enter an amount in KES."})
        if amount < 1 or amount > 150000:
            raise ValidationError({"amount": "Enter between KES 1 and 150,000."})
        payload = {"TransactionType": "Pay Bill", "TransID": "DEMO" + secrets.token_hex(4).upper(), "TransAmount": str(amount),
                   "BusinessShortCode": business_number() or "DEMO", "BillRefNumber": c.account_number,
                   "MSISDN": c.user.phone or "254700000000", "FirstName": c.user.first_name or "Demo"}
        result = services.process_c2b(payload, source_ip=client_ip(request), token_valid=True, ip_allowed=True, confirm=True)
        pay = Payment.objects.filter(mpesa_receipt=payload["TransID"]).first()
        if pay:
            Payment.objects.filter(pk=pay.pk).update(is_demo=True)
        c.refresh_from_db()
        return response.Response({"result": result, "receipt": payload["TransID"], "payment_id": pay and pay.pk,
                                  "account_balance": str(c.account_balance)}, status=201)
