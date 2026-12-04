from celery import shared_task


@shared_task
def process_expirations():
    from .services import process_expirations as run

    return run()


@shared_task
def send_renewal_reminders():
    from .services import send_renewal_reminders as run

    return run()


@shared_task
def cancel_unpaid_orders():
    """Packages chosen but never paid lapse after 24 hours (nothing was charged)."""
    from .services import cancel_unpaid_orders as run

    return run()


@shared_task
def enforce_cutoffs():
    from .services import enforce_cutoffs as run

    return run()


@shared_task
def check_fair_usage():
    from .services import check_all_fair_usage

    return check_all_fair_usage()
