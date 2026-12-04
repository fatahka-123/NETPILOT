"""Keep Wi-Fi codes on the right router when venues or routers change."""
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from apps.network.models import Router

from .models import HotspotLocation


@receiver(pre_save, sender=HotspotLocation)
def _remember_router(sender, instance, **kwargs):
    instance._np_old_router_id = (HotspotLocation.objects.filter(pk=instance.pk).values_list("router_id", flat=True).first()
                                  if instance.pk else None)


@receiver(post_save, sender=HotspotLocation)
def _venue_moved(sender, instance, created, **kwargs):
    if not created and getattr(instance, "_np_old_router_id", None) != instance.router_id:
        # The venue now uses another router: its live codes are sent there by the next 3-minute check.
        from .models import Voucher

        Voucher.objects.filter(location=instance, status__in=("sold", "active"), provisioned=True).update(provisioned=False)


@receiver(pre_save, sender=Router)
def _remember_identity(sender, instance, **kwargs):
    instance._np_old_identity = (Router.objects.filter(pk=instance.pk).values_list("identity", flat=True).first()
                                 if instance.pk else None)


@receiver(post_save, sender=Router)
def _router_renamed(sender, instance, created, **kwargs):
    old = getattr(instance, "_np_old_identity", None)
    if not created and old is not None and old != instance.identity:
        from .services import mark_router_changed

        mark_router_changed(instance)  # RADIUS venue lock uses the router name: re-send codes with the new one
