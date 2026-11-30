from celery import shared_task


@shared_task
def run_scheduled_automations():
    from .services import run_scheduled

    return run_scheduled()
