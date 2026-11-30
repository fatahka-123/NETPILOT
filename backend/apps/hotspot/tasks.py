from celery import shared_task


@shared_task
def expire_sessions():
    from .services import expire_sessions as run

    return run()
