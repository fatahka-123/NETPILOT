from celery import shared_task

from .models import Router, StarlinkTerminal


@shared_task
def poll_router_task(router_id):
    from .monitoring import poll_router

    return poll_router(Router.objects.get(pk=router_id))


@shared_task
def poll_all_routers():
    for rid in Router.objects.filter(is_managed=True).values_list("id", flat=True):
        poll_router_task.delay(rid)


@shared_task
def poll_starlink_terminals():
    """Demo mode generates labelled simulated metrics; live metrics arrive via the edge-agent ingest API."""
    from apps.core.integrations import integration_mode

    from .monitoring import demo_starlink_metrics, ingest_starlink

    if integration_mode("starlink") != "demo":
        return
    from datetime import timedelta

    from django.utils import timezone

    recent = timezone.now() - timedelta(minutes=5)
    for t in StarlinkTerminal.objects.all():
        if (t.latest_metrics or {}).get("simulated") is False and t.last_seen_at and t.last_seen_at >= recent:
            continue  # a real dish reported through its site agent: never overwrite real readings with demo ones
        ingest_starlink(t, demo_starlink_metrics(t), simulated=True)


@shared_task(bind=True, max_retries=5, default_retry_delay=60)
def provisioning_task(self, subscription_id, action):
    from apps.core.exceptions import IntegrationError
    from apps.subscriptions.models import Subscription

    from . import provisioning

    sub = Subscription.objects.select_related("package__internet", "customer").get(pk=subscription_id)
    try:
        return getattr(provisioning, action)(sub).status
    except IntegrationError as exc:
        if exc.retryable:
            raise self.retry(exc=exc)
        raise


@shared_task
def undo_unconfirmed_load_balance():
    """Every minute: the Safe-Mode undo, and every 5 minutes: follow DHCP links whose gateway changed."""
    from django.core.cache import cache

    from .loadbalance import follow_gateways, undo_unconfirmed

    out = undo_unconfirmed()
    if cache.add("np:lb-follow-gateways", 1, 300):
        out.update(follow_gateways())
    return out
