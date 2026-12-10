"""Recycle bin: a copy of important records is kept when they're deleted, so they can be put back."""
from django.core import serializers
from django.db.models.signals import pre_delete
from django.dispatch import receiver

KEPT = ("customers.Customer", "catalog.Product", "network.Router", "network.AccessPoint", "hotspot.HotspotLocation",
        "coverage.Lead", "coverage.InventoryItem", "payments.Supplier", "payments.Expense", "ops.Quote", "ops.Asset",
        "ops.VoucherAgent", "ops.SmsGroup", "ops.FiberNode", "ops.FiberRoute", "support.Ticket")


@receiver(pre_delete)
def keep_copy(sender, instance, **kwargs):
    label = f"{sender._meta.app_label}.{sender.__name__}"
    if label not in KEPT:
        return
    try:
        from apps.core.middleware import get_request as current_request

        from .models import DeletedRecord

        req = current_request()
        u = getattr(req, "user", None)
        user = u if getattr(u, "is_authenticated", False) else None
        DeletedRecord.objects.create(model_label=label, object_id=str(instance.pk), summary=str(instance)[:255],
                                     data=serializers.serialize("json", [instance]), deleted_by=user)
    except Exception:  # noqa: BLE001 — never block a delete because the copy failed
        pass
