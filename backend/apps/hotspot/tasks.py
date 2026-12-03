from celery import shared_task


@shared_task
def expire_sessions():
    from .services import expire_sessions as run

    return run()


@shared_task
def sync_hotspot_usage():
    from .services import sync_usage

    return sync_usage()
