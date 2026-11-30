from celery import shared_task


@shared_task
def dispatch_pending():
    """Retry queued deliveries (failed transient sends)."""
    from .models import NotificationDelivery
    from .services import deliver

    n = 0
    for d in NotificationDelivery.objects.filter(status="queued", attempts__lt=3)[:500]:
        deliver(d)
        n += 1
    return n
