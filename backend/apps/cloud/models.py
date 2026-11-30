import secrets

from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class StoragePlan(TimeStampedModel):
    name = models.CharField(max_length=80)
    product = models.OneToOneField("catalog.Product", on_delete=models.SET_NULL, null=True, blank=True,
                                   help_text="Paid plans are sold via the catalog (category=cloud)")
    quota_gb = models.PositiveIntegerField()
    max_file_mb = models.PositiveIntegerField(default=50)
    version_history_days = models.PositiveSmallIntegerField(default=30)
    is_free_tier = models.BooleanField(default=False)
    team_features = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.name} ({self.quota_gb} GB)"


class StorageAccount(TimeStampedModel):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="storage_account", null=True, blank=True)
    business = models.OneToOneField("business.BusinessAccount", on_delete=models.CASCADE, null=True, blank=True, related_name="storage_account")
    plan = models.ForeignKey(StoragePlan, on_delete=models.PROTECT)
    used_bytes = models.BigIntegerField(default=0)
    alert_sent_at_percent = models.PositiveSmallIntegerField(default=0)

    @property
    def quota_bytes(self):
        return self.plan.quota_gb * 1024 ** 3


class Folder(TimeStampedModel):
    account = models.ForeignKey(StorageAccount, on_delete=models.CASCADE, related_name="folders")
    parent = models.ForeignKey("self", on_delete=models.CASCADE, null=True, blank=True, related_name="children")
    name = models.CharField(max_length=200)
    is_team_folder = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)

    class Meta:
        unique_together = ("account", "parent", "name")


class StoredFile(TimeStampedModel):
    account = models.ForeignKey(StorageAccount, on_delete=models.CASCADE, related_name="files")
    folder = models.ForeignKey(Folder, on_delete=models.CASCADE, null=True, blank=True, related_name="files")
    name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=120, blank=True)
    size = models.BigIntegerField()
    current_version = models.PositiveIntegerField(default=1)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    deleted_at = models.DateTimeField(null=True, blank=True, db_index=True)
    is_backup = models.BooleanField(default=False)


class FileVersion(TimeStampedModel):
    file = models.ForeignKey(StoredFile, on_delete=models.CASCADE, related_name="versions")
    version = models.PositiveIntegerField()
    blob = models.FileField(upload_to="cloud/%Y/%m/", help_text="Encrypted at rest (Fernet)")
    size = models.BigIntegerField()
    sha256 = models.CharField(max_length=64)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)

    class Meta:
        unique_together = ("file", "version")
        ordering = ["-version"]


class Share(TimeStampedModel):
    PERMISSION_CHOICES = [("view", "View / download"), ("edit", "Edit (upload new versions)")]
    file = models.ForeignKey(StoredFile, on_delete=models.CASCADE, null=True, blank=True, related_name="shares")
    folder = models.ForeignKey(Folder, on_delete=models.CASCADE, null=True, blank=True, related_name="shares")
    shared_with = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True, related_name="cloud_shares",
                                    help_text="Blank = link share")
    token = models.CharField(max_length=48, unique=True)
    permission = models.CharField(max_length=5, choices=PERMISSION_CHOICES, default="view")
    expires_at = models.DateTimeField(null=True, blank=True)
    password_hash = models.CharField(max_length=128, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    download_count = models.PositiveIntegerField(default=0)
    is_revoked = models.BooleanField(default=False)

    @staticmethod
    def new_token():
        return secrets.token_urlsafe(32)


class TeamMember(TimeStampedModel):
    account = models.ForeignKey(StorageAccount, on_delete=models.CASCADE, related_name="team_members")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="cloud_teams")
    role = models.CharField(max_length=10, default="member", choices=[("admin", "Admin"), ("member", "Member"), ("viewer", "Viewer")])

    class Meta:
        unique_together = ("account", "user")


class BackupJob(TimeStampedModel):
    STATUS_CHOICES = [("scheduled", "Scheduled"), ("running", "Running"), ("verified", "Completed & verified"),
                      ("unverified", "Uploaded — verification pending"), ("failed", "Failed")]
    account = models.ForeignKey(StorageAccount, on_delete=models.CASCADE, related_name="backup_jobs")
    device_name = models.CharField(max_length=120)
    source = models.CharField(max_length=20, default="documents", choices=[("photos", "Photos"), ("documents", "Documents"),
                                                                            ("business", "Business files"), ("custom", "Custom")])
    schedule = models.CharField(max_length=20, default="daily")
    client_token_hash = models.CharField(max_length=64, blank=True)
    last_run_at = models.DateTimeField(null=True, blank=True)
    last_status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="scheduled")
    last_files = models.PositiveIntegerField(default=0)
    last_bytes = models.BigIntegerField(default=0)
    last_error = models.CharField(max_length=255, blank=True)


class CloudAccessLog(models.Model):
    account = models.ForeignKey(StorageAccount, on_delete=models.CASCADE, related_name="access_logs")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    file = models.ForeignKey(StoredFile, on_delete=models.SET_NULL, null=True, blank=True)
    action = models.CharField(max_length=20)
    via_share = models.ForeignKey(Share, on_delete=models.SET_NULL, null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    at = models.DateTimeField(auto_now_add=True, db_index=True)
