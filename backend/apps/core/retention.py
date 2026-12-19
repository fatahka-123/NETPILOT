"""Data retention (Audit → Data retention): records older than each policy's days are removed once a day.

Kenya Data Protection Act, 2019: keep personal data no longer than needed. Records the law says to keep (payments,
receipts, invoices, audit logs, tax records) are never removed here, whatever a policy says — the policy for them is
shown for information only. Support tickets are kept too (customers' complaint history); only closed ones' chat
transcripts follow the policy.
"""
import logging
from datetime import timedelta

from django.utils import timezone

logger = logging.getLogger("netpilot.retention")

NEVER_REMOVED = {"payment_records", "audit_logs", "invoices", "receipts", "tax_records", "accounting"}
MIN_DAYS = 30  # a typo like "3" never wipes recent data


def _purge(data_type, cutoff):
    """Delete what one policy covers. Returns how many rows went."""
    n = 0
    if data_type == "connection_logs":
        from apps.home.models import DeviceConnectionLog
        from apps.hotspot.models import HotspotSession

        n += HotspotSession.objects.exclude(status="active").filter(ended_at__lt=cutoff).delete()[0]
        n += DeviceConnectionLog.objects.filter(at__lt=cutoff).delete()[0]
        try:
            from apps.network.models import ConnectionEvent

            n += ConnectionEvent.objects.filter(occurred_at__lt=cutoff).delete()[0]
        except Exception:  # noqa: BLE001 — older databases without that table
            pass
    elif data_type == "ai_conversations":
        from apps.ai.models import AIConversation

        n += AIConversation.objects.filter(updated_at__lt=cutoff).delete()[0]
    elif data_type == "support_chats":
        from apps.support.models import ChatSession

        n += ChatSession.objects.filter(updated_at__lt=cutoff).filter(status="closed").delete()[0]
    elif data_type == "camera_recordings":
        n += _expire_recordings(cutoff)
    return n


def _expire_recordings(policy_cutoff):
    """Recordings past the policy, or past the site's own (shorter) 'recording retention days', are marked deleted."""
    from apps.secure.models import Recording

    now = timezone.now()
    n = 0
    for rec in Recording.objects.filter(deleted_at__isnull=True).select_related("camera__site")[:20000]:
        site_days = getattr(getattr(rec.camera, "site", None), "recording_retention_days", None)
        cutoff = policy_cutoff
        if site_days:
            cutoff = max(cutoff, now - timedelta(days=int(site_days)))
        if rec.ended_at < cutoff:
            rec.deleted_at = now
            rec.save(update_fields=["deleted_at"])
            n += 1
    return n


def enforce_retention():
    from apps.core.audit import audit

    from .models import DataRetentionPolicy

    now = timezone.now()
    report = {}
    for p in DataRetentionPolicy.objects.all():
        if p.data_type in NEVER_REMOVED or not p.retention_days:
            continue
        days = max(MIN_DAYS, int(p.retention_days))
        try:
            n = _purge(p.data_type, now - timedelta(days=days))
        except Exception:  # noqa: BLE001 — one policy failing doesn't stop the others
            logger.exception("retention %s failed", p.data_type)
            continue
        if n:
            report[p.data_type] = n
    # Camera sites with their own retention but no camera policy still get it applied.
    if not DataRetentionPolicy.objects.filter(data_type="camera_recordings").exists():
        n = _expire_recordings(now - timedelta(days=36500))
        if n:
            report["camera_recordings"] = n
    if report:
        audit("core.retention_applied", category="system", metadata=report)
    return report
