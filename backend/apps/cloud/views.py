import hashlib
import secrets

from django.contrib.auth.hashers import check_password, make_password
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import decorators, parsers, permissions, response, views
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.api import NetPilotViewSet
from apps.core.numbers import to_int

from . import services
from .models import (
    BackupJob,
    CloudAccessLog,
    Folder,
    Share,
    StoragePlan,
    StoredFile,
    TeamMember,
)
from .serializers import (
    BackupJobSerializer,
    CloudAccessLogSerializer,
    FileVersionSerializer,
    FolderSerializer,
    ShareSerializer,
    StorageAccountSerializer,
    StoragePlanSerializer,
    StoredFileSerializer,
    TeamMemberSerializer,
)


class CloudBase(NetPilotViewSet):
    module = "cloud"

    def account(self):
        return services.account_for(self.request.user)

    def is_allowed(self, action, user):
        return user.is_authenticated

    def is_allowed_object(self, action, user, obj):
        return True  # querysets are scoped to the caller's storage account

    def writable(self):
        if services.role_in(self.request.user, self.account()) not in ("owner", "admin", "member"):
            raise PermissionDenied("Read-only access.")


class StoragePlanViewSet(NetPilotViewSet):
    queryset = StoragePlan.objects.select_related("product")
    serializer_class = StoragePlanSerializer
    module = "cloud"
    public_actions = {"list", "retrieve"}

    def public_queryset(self, qs):
        return qs

    def get_queryset(self):
        return StoragePlan.objects.all()

    def is_allowed(self, action, user):
        return action in ("list", "retrieve") or user.has_code("cloud.manage")


class StorageAccountView(views.APIView):
    def get(self, request):
        acct = services.account_for(request.user)
        data = StorageAccountSerializer(acct).data
        data["role"] = services.role_in(request.user, acct)
        data["backup_status"] = BackupJobSerializer(acct.backup_jobs.all(), many=True).data
        return response.Response(data)


class FolderViewSet(CloudBase):
    queryset = Folder.objects.all()
    serializer_class = FolderSerializer
    filterset_fields = ["parent", "is_team_folder"]

    def get_queryset(self):
        return Folder.objects.filter(account=self.account())

    def perform_create(self, serializer):
        self.writable()
        parent = serializer.validated_data.get("parent")
        if parent and parent.account_id != self.account().id:
            raise PermissionDenied()
        serializer.save(account=self.account(), created_by=self.request.user)


class FileViewSet(CloudBase):
    queryset = StoredFile.objects.all()
    serializer_class = StoredFileSerializer
    filterset_fields = ["folder", "is_backup"]
    search_fields = ["name"]
    parser_classes = [parsers.MultiPartParser, parsers.JSONParser]

    def get_queryset(self):
        qs = StoredFile.objects.filter(account=self.account())
        if self.request.query_params.get("trash") == "true":
            return qs.filter(deleted_at__isnull=False)
        return qs.filter(deleted_at__isnull=True)

    def create(self, request, *args, **kwargs):
        f = request.FILES.get("file")
        if not f:
            raise ValidationError({"file": "Required."})
        acct = self.account()
        folder = Folder.objects.filter(pk=request.data.get("folder"), account=acct).first() if request.data.get("folder") else None
        existing = StoredFile.objects.filter(account=acct, folder=folder, name=f.name, deleted_at__isnull=True).first()
        sf = services.upload(request.user, acct, f, folder, existing, is_backup=request.data.get("backup") == "true")
        return response.Response(StoredFileSerializer(sf).data, status=201)

    @decorators.action(detail=True, methods=["get"])
    def download(self, request, pk=None):
        sf = self.get_object()
        v = sf.versions.filter(version=to_int(request.query_params.get("version"), sf.current_version)).first()
        if not v:
            raise ValidationError("Version not found.")
        data = services.read_version(v)
        services.log(sf.account, request.user, "download", sf)
        resp = HttpResponse(data, content_type=sf.content_type or "application/octet-stream")
        resp["Content-Disposition"] = f'attachment; filename="{sf.name}"'
        return resp

    @decorators.action(detail=True, methods=["get"])
    def versions(self, request, pk=None):
        return response.Response(FileVersionSerializer(self.get_object().versions.all(), many=True).data)

    @decorators.action(detail=True, methods=["post"])
    def restore_version(self, request, pk=None):
        self.writable()
        sf = self.get_object()
        v = get_object_or_404(sf.versions, version=to_int(request.data.get("version"), 0))
        from django.core.files.uploadedfile import SimpleUploadedFile

        data = services.read_version(v)
        services.upload(request.user, sf.account, SimpleUploadedFile(sf.name, data, sf.content_type), sf.folder, sf)
        return response.Response(StoredFileSerializer(sf).data)

    def perform_destroy(self, instance):
        self.writable()
        instance.deleted_at = timezone.now()
        instance.save(update_fields=["deleted_at"])
        services.log(instance.account, self.request.user, "delete", instance)
        services.recalc_usage(instance.account)

    @decorators.action(detail=True, methods=["post"])
    def restore(self, request, pk=None):
        sf = get_object_or_404(StoredFile, pk=pk, account=self.account())
        sf.deleted_at = None
        sf.save(update_fields=["deleted_at"])
        services.recalc_usage(sf.account)
        return response.Response(StoredFileSerializer(sf).data)


class ShareViewSet(CloudBase):
    queryset = Share.objects.all()
    serializer_class = ShareSerializer

    def get_queryset(self):
        acct = self.account()
        return Share.objects.filter(file__account=acct) | Share.objects.filter(folder__account=acct)

    def perform_create(self, serializer):
        self.writable()
        d = serializer.validated_data
        acct = self.account()
        if (d.get("file") and d["file"].account_id != acct.id) or (d.get("folder") and d["folder"].account_id != acct.id):
            raise PermissionDenied()
        pw = d.pop("password", "")
        serializer.save(token=Share.new_token(), created_by=self.request.user, password_hash=make_password(pw) if pw else "")

    @decorators.action(detail=True, methods=["post"])
    def revoke(self, request, pk=None):
        s = self.get_object()
        s.is_revoked = True
        s.save(update_fields=["is_revoked"])
        return response.Response(ShareSerializer(s).data)


class SharedWithMeView(views.APIView):
    def get(self, request):
        shares = Share.objects.filter(shared_with=request.user, is_revoked=False).select_related("file", "folder")
        return response.Response(ShareSerializer(shares, many=True).data)


class PublicShareView(views.APIView):
    """Secure link download: unguessable token, optional password and expiry; every download is logged."""

    permission_classes = [permissions.AllowAny]

    def post(self, request, token):
        s = Share.objects.filter(token=token, is_revoked=False, shared_with__isnull=True, file__isnull=False).select_related("file").first()
        if not s or (s.expires_at and s.expires_at < timezone.now()) or s.file.deleted_at:
            return response.Response({"detail": "Link expired or invalid."}, status=404)
        if s.password_hash and not check_password(request.data.get("password", ""), s.password_hash):
            return response.Response({"detail": "Password required."}, status=401)
        v = s.file.versions.first()
        data = services.read_version(v)
        Share.objects.filter(pk=s.pk).update(download_count=s.download_count + 1)
        services.log(s.file.account, None, "share_download", s.file, s)
        resp = HttpResponse(data, content_type=s.file.content_type or "application/octet-stream")
        resp["Content-Disposition"] = f'attachment; filename="{s.file.name}"'
        return resp


class TeamMemberViewSet(CloudBase):
    queryset = TeamMember.objects.select_related("user")
    serializer_class = TeamMemberSerializer

    def get_queryset(self):
        return TeamMember.objects.filter(account=self.account())

    def perform_create(self, serializer):
        acct = self.account()
        if services.role_in(self.request.user, acct) not in ("owner", "admin") or not acct.plan.team_features:
            raise PermissionDenied("Team management needs a business plan and admin rights.")
        serializer.save(account=acct)


class BackupJobViewSet(CloudBase):
    queryset = BackupJob.objects.all()
    serializer_class = BackupJobSerializer

    def get_queryset(self):
        return BackupJob.objects.filter(account=self.account())

    def create(self, request, *args, **kwargs):
        raw = "npb_" + secrets.token_urlsafe(24)
        job = BackupJob.objects.create(account=self.account(), device_name=request.data.get("device_name", "My device")[:120],
                                       source=request.data.get("source", "documents"), schedule=request.data.get("schedule", "daily"),
                                       client_token_hash=hashlib.sha256(raw.encode()).hexdigest())
        return response.Response({**BackupJobSerializer(job).data, "client_token": raw,
                                  "note": "Configure the backup client with this token. Backups are marked 'verified' only after "
                                          "the client's checksum manifest matches what NetPilot stored."}, status=201)


class BackupClientReportView(views.APIView):
    """Backup client posts its manifest after uploading (Authorization: Backup <token>)."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def post(self, request):
        h = request.META.get("HTTP_AUTHORIZATION", "")
        if not h.startswith("Backup "):
            return response.Response(status=401)
        job = BackupJob.objects.filter(client_token_hash=hashlib.sha256(h[7:].strip().encode()).hexdigest()).first()
        if not job:
            return response.Response(status=401)
        job = services.verify_backup(job, request.data.get("manifest", []))
        return response.Response(BackupJobSerializer(job).data)


class CloudAccessLogViewSet(CloudBase):
    queryset = CloudAccessLog.objects.all()
    serializer_class = CloudAccessLogSerializer
    http_method_names = ["get"]

    def get_queryset(self):
        acct = self.account()
        if services.role_in(self.request.user, acct) not in ("owner", "admin"):
            return CloudAccessLog.objects.none()
        return CloudAccessLog.objects.filter(account=acct).order_by("-at")


class StorageReportView(views.APIView):
    def get(self, request):
        acct = services.account_for(request.user)
        from django.db.models import Count, Sum

        files = StoredFile.objects.filter(account=acct, deleted_at__isnull=True)
        return response.Response({"files": files.count(), "used_bytes": acct.used_bytes, "quota_bytes": acct.quota_bytes,
                                  "by_type": list(files.values("content_type").annotate(n=Count("id"), size=Sum("size")).order_by("-size")[:10]),
                                  "by_uploader": list(files.values("uploaded_by__email").annotate(n=Count("id"), size=Sum("size")))})
