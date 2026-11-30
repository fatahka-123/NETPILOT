import hashlib

from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.crypto import _fernet
from apps.core.middleware import client_ip, get_request

from .models import (
    CloudAccessLog,
    FileVersion,
    StorageAccount,
    StoragePlan,
    StoredFile,
    TeamMember,
)


def account_for(user, create=True):
    acct = getattr(user, "storage_account", None)
    if acct:
        return acct
    tm = TeamMember.objects.filter(user=user).select_related("account").first()
    if tm:
        return tm.account
    if not create:
        return None
    free = StoragePlan.objects.filter(is_free_tier=True).first() or StoragePlan.objects.create(name="Free", quota_gb=5, is_free_tier=True)
    # The Cloud page loads several panels at once, so two requests can race to create the account: let one win.
    from django.db import IntegrityError, transaction

    try:
        with transaction.atomic():
            return StorageAccount.objects.create(owner=user, plan=free)
    except IntegrityError:
        return StorageAccount.objects.get(owner=user)


def role_in(user, account):
    if account.owner_id == user.pk:
        return "owner"
    tm = TeamMember.objects.filter(account=account, user=user).first()
    return tm.role if tm else None


def log(account, user, action, file=None, share=None):
    CloudAccessLog.objects.create(account=account, user=user if getattr(user, "pk", None) else None, file=file, action=action,
                                  via_share=share, ip_address=client_ip(get_request()))


@transaction.atomic
def upload(user, account, f, folder=None, existing=None, is_backup=False):
    role = role_in(user, account)
    if role not in ("owner", "admin", "member"):
        raise PermissionDenied("You can't upload to this storage.")
    if f.size > account.plan.max_file_mb * 1024 * 1024:
        raise ValidationError(f"File exceeds the {account.plan.max_file_mb} MB limit for your plan.")
    acct = StorageAccount.objects.select_for_update().get(pk=account.pk)
    if acct.used_bytes + f.size > acct.quota_bytes:
        raise ValidationError("Not enough storage space. Upgrade your plan or delete files.")
    raw = f.read()
    digest = hashlib.sha256(raw).hexdigest()
    encrypted = _fernet().encrypt(raw)
    if existing:
        sf = existing
        sf.current_version += 1
        sf.size, sf.content_type = f.size, getattr(f, "content_type", "")[:120]
        sf.save()
    else:
        sf = StoredFile.objects.create(account=acct, folder=folder, name=f.name[:255], content_type=getattr(f, "content_type", "")[:120],
                                       size=f.size, uploaded_by=user, is_backup=is_backup)
    v = FileVersion(file=sf, version=sf.current_version, size=f.size, sha256=digest, uploaded_by=user)
    v.blob.save(f"{sf.public_id}-v{sf.current_version}.enc", ContentFile(encrypted), save=False)
    v.save()
    StorageAccount.objects.filter(pk=acct.pk).update(used_bytes=F("used_bytes") + f.size)
    log(acct, user, "upload", sf)
    _usage_alert(acct)
    return sf


def read_version(version):
    data = _fernet().decrypt(version.blob.read())
    version.blob.close()
    if hashlib.sha256(data).hexdigest() != version.sha256:
        raise ValidationError("Integrity check failed for this file version.")
    return data


def recalc_usage(account):
    total = FileVersion.objects.filter(file__account=account, file__deleted_at__isnull=True).aggregate(s=Sum("size"))["s"] or 0
    StorageAccount.objects.filter(pk=account.pk).update(used_bytes=total)
    return total


def _usage_alert(acct):
    acct.refresh_from_db()
    pct = int(100 * acct.used_bytes / acct.quota_bytes) if acct.quota_bytes else 0
    for threshold in (95, 80):
        if pct >= threshold and acct.alert_sent_at_percent < threshold and acct.owner:
            from apps.notifications.services import notify

            notify(acct.owner, "generic", {"title": "Storage almost full", "body": f"You've used {pct}% of your {acct.plan.quota_gb} GB."})
            acct.alert_sent_at_percent = threshold
            acct.save(update_fields=["alert_sent_at_percent"])
            break


def verify_backup(job, manifest):
    """manifest: [{"name":..., "sha256":...}] from the backup client; verified only if every file matches what we stored."""
    names = {m["name"]: m["sha256"] for m in manifest}
    files = StoredFile.objects.filter(account=job.account, is_backup=True, name__in=list(names), deleted_at__isnull=True)
    matched = 0
    for f in files:
        v = f.versions.first()
        if v and v.sha256 == names.get(f.name):
            matched += 1
    job.last_run_at = timezone.now()
    job.last_files = matched
    job.last_status = "verified" if matched == len(names) and names else ("unverified" if matched else "failed")
    job.last_error = "" if job.last_status == "verified" else f"{len(names) - matched} file(s) missing or mismatched"
    job.save()
    return job
