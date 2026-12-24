from rest_framework import serializers

from apps.core.api import model_serializer

from .models import (Expense, Invoice, InvoiceLine, Payment, PaymentCallback, ReconciliationRun, Receipt, Refund, Supplier,
                     WalletTransaction)


class PaymentSerializer(serializers.ModelSerializer):
    customer_account = serializers.CharField(source="customer.account_number", read_only=True, default=None)
    purpose_label = serializers.CharField(source="get_purpose_display", read_only=True)
    receipt_number = serializers.SerializerMethodField()
    receipt_id = serializers.SerializerMethodField()
    reused = serializers.SerializerMethodField(help_text="True when an open prompt for the same thing was returned instead of a new one")

    class Meta:
        model = Payment
        exclude = ["idempotency_key"]
        read_only_fields = [f.name for f in Payment._meta.fields if f.name not in ("idempotency_key",)]

    def get_receipt_number(self, obj):
        r = getattr(obj, "receipt", None)
        return r.number if r else None

    def get_reused(self, obj):
        return bool(getattr(obj, "reused", False))

    def get_receipt_id(self, obj):
        r = getattr(obj, "receipt", None)
        return r.id if r else None


PaymentCallbackSerializer = model_serializer(PaymentCallback)
ReceiptSerializer = model_serializer(Receipt)
InvoiceLineSerializer = model_serializer(InvoiceLine, read_only=("invoice",))
RefundSerializer = model_serializer(Refund, read_only=("status", "requested_by", "approved_by", "processed_at",
                                                       "provider_reference"))
WalletTransactionSerializer = model_serializer(WalletTransaction, exclude=["idempotency_key"])
SupplierSerializer = model_serializer(Supplier)
ExpenseSerializer = model_serializer(Expense, read_only=("recorded_by",), exclude=["receipt_image", "receipt_type", "receipt_file"],
                                     extra={"has_receipt": serializers.BooleanField(read_only=True)})
ReconciliationRunSerializer = model_serializer(ReconciliationRun)


class InvoiceSerializer(serializers.ModelSerializer):
    lines = InvoiceLineSerializer(many=True, required=False)
    balance = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    customer_account = serializers.CharField(source="customer.account_number", read_only=True, default="")
    customer_name = serializers.CharField(source="customer.display_name", read_only=True, default="")

    class Meta:
        model = Invoice
        fields = "__all__"
        read_only_fields = ["number", "subtotal", "tax_amount", "total", "amount_paid", "public_id", "is_demo"]

    def create(self, validated):
        from .services import next_invoice_number, recalc_invoice

        lines = validated.pop("lines", [])
        inv = Invoice.objects.create(number=next_invoice_number(), **validated)
        for line in lines:
            line.pop("invoice", None)
            InvoiceLine.objects.create(invoice=inv, **line)
        return recalc_invoice(inv)


class PayInitSerializer(serializers.Serializer):
    phone = serializers.CharField()
    amount = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=1, required=False)
    purpose = serializers.ChoiceField(choices=["topup", "invoice"], default="topup")
    invoice = serializers.IntegerField(required=False)
    idempotency_key = serializers.CharField(required=False, max_length=64)


class ManualPaymentSerializer(serializers.Serializer):
    customer = serializers.IntegerField()
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=1)
    method = serializers.ChoiceField(choices=["cash", "bank"])
    reference = serializers.CharField(max_length=100)
    subscription = serializers.IntegerField(required=False, allow_null=True)


class WalletAdjustSerializer(serializers.Serializer):
    customer = serializers.IntegerField()
    amount = serializers.DecimalField(max_digits=10, decimal_places=2)
    reason = serializers.CharField(max_length=255)
    expires_at = serializers.DateTimeField(required=False, allow_null=True)
