from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("categories", views.CourseCategoryViewSet)
router.register("courses", views.CourseViewSet)
router.register("lessons", views.LessonViewSet)
router.register("assignments", views.AssignmentViewSet)
router.register("submissions", views.SubmissionViewSet)
router.register("quizzes", views.QuizViewSet)
router.register("questions", views.QuestionViewSet)
router.register("enrollments", views.EnrollmentViewSet)
router.register("instructors", views.InstructorProfileViewSet)
router.register("paths", views.LearningPathViewSet)
router.register("threads", views.DiscussionThreadViewSet)
router.register("posts", views.DiscussionPostViewSet)
router.register("live-classes", views.LiveClassViewSet)
router.register("licenses", views.InstitutionalLicenseViewSet)
router.register("reports", views.ContentReportViewSet)
router.register("earnings", views.InstructorEarningViewSet)
urlpatterns = [
    path("verify/<str:code>/", views.CertificateVerifyView.as_view()),
    path("certificates/<int:pk>/pdf/", views.CertificatePDFView.as_view()),
    path("admin-report/", views.AcademyReportView.as_view()),
] + router.urls
