from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("plans", views.StoragePlanViewSet)
router.register("folders", views.FolderViewSet)
router.register("files", views.FileViewSet)
router.register("shares", views.ShareViewSet)
router.register("team", views.TeamMemberViewSet)
router.register("backups", views.BackupJobViewSet)
router.register("access-logs", views.CloudAccessLogViewSet)
urlpatterns = [
    path("account/", views.StorageAccountView.as_view()),
    path("shared-with-me/", views.SharedWithMeView.as_view()),
    path("s/<str:token>/", views.PublicShareView.as_view()),
    path("backup-client/report/", views.BackupClientReportView.as_view()),
    path("report/", views.StorageReportView.as_view()),
] + router.urls
