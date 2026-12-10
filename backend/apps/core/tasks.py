from celery import shared_task


@shared_task
def audit_router_sessions():
    from .operations import audit_router_sessions as run

    return run()


@shared_task
def ops_watch():
    from .operations import watch

    return watch()


@shared_task
def daily_report():
    from .operations import daily_report as run

    return run()


@shared_task
def audit_paid_access():
    from .operations import audit_paid_access as run

    return run()


@shared_task
def watch_customer_routers():
    from apps.network.cpe import watch

    return watch()


@shared_task
def watch_access_points():
    from apps.network.ap_monitor import poll_all

    return poll_all()


@shared_task
def self_heal():
    """Fix quiet routers and access points of paying customers (restarts and messages only)."""
    from apps.network.self_heal import run

    return run()
