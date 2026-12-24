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


# ------------------------------------------------------------------------------------------------ device history
# Router / Starlink status changes (for the uptime report) and fibre-box light readings (for the weekly signal check)
# are recorded here, whichever part of NetPilot saved them.
from django.db.models.signals import post_save, pre_save  # noqa: E402

WATCHED = {"network.Router": "router", "network.StarlinkTerminal": "starlink"}


@receiver(pre_save)
def _remember_old(sender, instance, **kwargs):
    label = f"{sender._meta.app_label}.{sender.__name__}"
    if label not in WATCHED and label != "ops.OpticalUnit":
        return
    if instance.pk:
        old = sender.objects.filter(pk=instance.pk).values("status", *(("rx_power",) if label == "ops.OpticalUnit" else ())).first()
        instance._np_old = old or {}
    else:
        instance._np_old = {}


@receiver(post_save)
def _record_history(sender, instance, created, **kwargs):
    label = f"{sender._meta.app_label}.{sender.__name__}"
    if label not in WATCHED and label != "ops.OpticalUnit":
        return
    from django.db import transaction
    from django.utils import timezone

    old = getattr(instance, "_np_old", {}) or {}
    try:
        with transaction.atomic():  # a savepoint: a problem here can't break the save that called us
            if label in WATCHED:
                if created or old.get("status") != instance.status:
                    from apps.network.models import DeviceStatusChange

                    DeviceStatusChange.objects.create(kind=WATCHED[label], object_id=instance.pk, name=instance.name[:100],
                                                      status=instance.status, is_demo=instance.is_demo, at=timezone.now())
            # a changed light level from anywhere, or a completed "read signal" (even when the value is the same)
            elif instance.rx_power is not None and (created or old.get("rx_power") != instance.rx_power
                                                     or getattr(instance, "_np_signal_read", False)):
                from .models import OnuSignalReading

                OnuSignalReading.objects.create(onu=instance, rx_power=instance.rx_power, tx_power=instance.tx_power, at=timezone.now())
    except Exception:  # noqa: BLE001 — history must never stop the device itself from being saved
        import logging

        logging.getLogger(__name__).exception("device history not recorded for %s %s", label, instance.pk)
