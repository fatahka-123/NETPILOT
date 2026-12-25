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
    from apps.hotspot.insights import send_daily

    from .operations import daily_report as run

    out = run()
    try:
        send_daily()  # yesterday's Wi-Fi voucher report, once, after 7 a.m.
    except Exception:  # noqa: BLE001 — never block the main report
        import logging

        logging.getLogger(__name__).exception("voucher daily report failed")
    return out


@shared_task
def data_retention():
    from .retention import enforce_retention

    return enforce_retention()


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


@shared_task
def ops_minutely():
    """Scheduled messages and device passes (on/off on time)."""
    from apps.ops import services

    from apps.ops import extras

    from apps.ops import activations

    from apps.network import care

    return {"messages": services.send_due_messages(), "passes": services.sync_bindings(), "reminders": extras.run_reminders(),
            "hotspot_back_on": activations.restore_expired_pauses(), "outage_messages": care.send_due_outage_messages(),
            "maintenance_warnings": care.prewarn_planned(), "scheduled_bulk": _scheduled_bulk()}


def _scheduled_bulk():
    from apps.ops.bulk_more import run_due

    try:
        return run_due()
    except Exception:  # noqa: BLE001 — never stops the other minutely jobs
        import logging

        logging.getLogger("netpilot").exception("scheduled bulk changes")
        return "error"


@shared_task
def ops_hourly():
    """Recurring expenses, deleting router readings older than 35 days and integration call logs older than 30;
    daily auto-restarts are checked every 5 min."""
    from apps.core.integrations import prune_logs
    from apps.network.monitoring import prune_samples
    from apps.ops import services

    return {"recurring": services.process_recurring(), "old_readings_removed": prune_samples(),
            "old_integration_logs_removed": prune_logs(), "old_firewall_bans_removed": _prune_bans()}


def _prune_bans():
    from datetime import timedelta

    from django.utils import timezone

    from .models import FirewallBan

    return FirewallBan.objects.filter(expires_at__lt=timezone.now() - timedelta(days=90)).delete()[0]


@shared_task
def ops_auto_reboot():
    from apps.ops import services

    return services.auto_reboots()


@shared_task
def device_care():
    """Every 5 minutes: site agent stopped/back phone alerts, the hourly fibre signal round, Monday's fibre report."""
    from apps.ops import device_care as dc

    return dc.run()


@shared_task
def router_backups():
    """Every 5 minutes: one good settings backup a day for each router (agent routers answer on the next round)."""
    from apps.ops import services

    return services.backup_all()


@shared_task
def voucher_stock():
    """Every 5 minutes: keep printed Wi-Fi code stock topped up with new random codes, following demand."""
    from apps.hotspot.stock import run_all

    return {"rules": run_all()}


@shared_task
def poll_olts():
    """Every 5 minutes: read each OLT over SNMP (status, uptime, ONUs online)."""
    from apps.ops.olt import poll_all

    return poll_all()


@shared_task
def poll_snmp_devices():
    """Every 5 minutes: wireless links, switches and UPS NetPilot reaches itself (site agents send theirs every minute),
    and alerts for sites on battery or weak links."""
    from apps.network.snmp_devices import poll_direct

    return poll_direct()


@shared_task
def activation_watch():
    """Every 15 minutes: paid-but-not-connected and offline-too-long checks, outage compensation drafts and automatic
    renew links (each switched on/off in Auto notifications)."""
    from apps.ops.watchers import run

    return run()
