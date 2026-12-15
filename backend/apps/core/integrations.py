"""Helpers for the central integration layer: mode resolution, call logging, status tracking."""
import time
from datetime import timedelta
from contextlib import contextmanager

from django.conf import settings
from django.utils import timezone

from .models import IntegrationConfig, IntegrationLog

SETTINGS_MAP = {"mpesa": "MPESA", "mikrotik": "MIKROTIK", "freeradius": "RADIUS", "starlink": "STARLINK",
                "sms": "SMS", "whatsapp": "WHATSAPP", "ai": "AI"}


def integration_mode(kind: str) -> str:
    """DB configuration wins over environment so admins can switch modes from the dashboard."""
    if kind == "mpesa":
        from apps.payments.mpesa_config import active_environment

        return active_environment()
    cfg = IntegrationConfig.objects.filter(kind=kind).order_by("-updated_at").first()
    conf = getattr(settings, SETTINGS_MAP.get(kind, ""), None) or {}
    # The placeholder row created at install (never configured) defers to the server environment, so values kept
    # there survive a restart on hosts whose database is reset.
    untouched = cfg is not None and not cfg.config and not cfg._secrets and cfg.status == "unconfigured"
    if cfg and not (untouched and conf.get("MODE")):
        return cfg.mode
    return conf.get("MODE", "demo")


@contextmanager
def logged_call(kind, action, *, mode=None, request_summary=None, integration=None):
    """Wrap every external call. Records duration, outcome and updates integration health."""
    mode = mode or integration_mode(kind)
    started = time.monotonic()
    record = {"response": {}}
    try:
        yield record
    except Exception as exc:
        IntegrationLog.objects.create(
            integration=integration, kind=kind, action=action, success=False, mode=mode,
            request_summary=request_summary or {}, error=str(exc)[:2000],
            duration_ms=int((time.monotonic() - started) * 1000),
        )
        IntegrationConfig.objects.filter(kind=kind).update(status="error", last_error=str(exc)[:2000], last_error_at=timezone.now())
        raise
    else:
        IntegrationLog.objects.create(
            integration=integration, kind=kind, action=action, success=True, mode=mode,
            request_summary=request_summary or {}, response_summary=record["response"],
            duration_ms=int((time.monotonic() - started) * 1000),
        )
        IntegrationConfig.objects.filter(kind=kind).update(status="ok", last_success_at=timezone.now())


INTEGRATION_LOG_DAYS = 30  # technical log of every router/M-Pesa/SMS call: written several times a minute


def prune_logs(days=INTEGRATION_LOG_DAYS, batch=5000):
    """Delete integration call records older than `days`, a few thousand at a time, so the table can't fill the
    database. (Payments, audit logs, tickets and other records with legal retention rules are not touched.)"""
    cutoff = timezone.now() - timedelta(days=days)
    removed = 0
    while True:
        ids = list(IntegrationLog.objects.filter(created_at__lt=cutoff).values_list("pk", flat=True)[:batch])
        if not ids:
            return removed
        removed += IntegrationLog.objects.filter(pk__in=ids).delete()[0]
