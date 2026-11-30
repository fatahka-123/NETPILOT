from celery import shared_task


@shared_task
def process_expirations():
    from .services import process_expirations as run

    return run()


@shared_task
def send_renewal_reminders():
    from .services import send_renewal_reminders as run

    return run()
