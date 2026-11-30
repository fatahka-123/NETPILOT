import secrets

from django.conf import settings
from django.db.models import Avg, Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.text import slugify
from rest_framework import decorators, permissions, response, views
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.api import NetPilotViewSet
from apps.core.audit import audit
from apps.core.numbers import to_int
from apps.core.reports import export, pdf_response

from . import services
from .models import (
    Assignment,
    Certificate,
    ContentReport,
    Course,
    CourseCategory,
    DiscussionPost,
    DiscussionThread,
    Enrollment,
    InstitutionalLicense,
    InstructorEarning,
    InstructorProfile,
    LearningPath,
    Lesson,
    LiveClass,
    Question,
    Quiz,
    Submission,
)
from .serializers import (
    AssignmentSerializer,
    ContentReportSerializer,
    CourseCategorySerializer,
    CourseSerializer,
    DiscussionPostSerializer,
    DiscussionThreadSerializer,
    EnrollmentSerializer,
    InstitutionalLicenseSerializer,
    InstructorEarningSerializer,
    InstructorProfileSerializer,
    LearningPathSerializer,
    LessonSerializer,
    LiveClassSerializer,
    QuestionSerializer,
    QuizAttemptSerializer,
    QuizSerializer,
    SubmissionSerializer,
)


class CourseCategoryViewSet(NetPilotViewSet):
    queryset = CourseCategory.objects.annotate(n=Count("courses", filter=Q(courses__status="published")))
    serializer_class = CourseCategorySerializer
    module = "academy"
    public_actions = {"list", "retrieve"}

    def public_queryset(self, qs):
        return qs

    def get_queryset(self):
        return self.queryset.all()

    def is_allowed(self, action, user):
        return action in ("list", "retrieve") or user.has_code("academy.manage")


class InstructorOwned(NetPilotViewSet):
    """Instructors manage their own course content; academy admins manage everything."""

    module = "academy"
    course_path = "course"

    def get_queryset(self):
        u = self.request.user
        qs = self.queryset.all()
        if u.is_authenticated and u.has_code("academy.manage"):
            return qs
        q = Q(**{f"{self.course_path}__status": "published"}) if self.course_path == "course" else Q(**{f"{self.course_path}__course__status": "published"})
        if u.is_authenticated:
            q |= Q(**{f"{self.course_path}__instructor": u}) if self.course_path == "course" else Q(**{f"{self.course_path}__course__instructor": u})
        return qs.filter(q)

    def _is_teacher(self, user, course):
        return user.has_code("academy.manage") or (user.has_code("academy.teach") and course.instructor_id == user.pk)

    def is_allowed(self, action, user):
        if action in ("list", "retrieve"):
            return True
        return user.has_code("academy.manage") or user.has_code("academy.teach")

    def is_allowed_object(self, action, user, obj):
        course = obj if isinstance(obj, Course) else getattr(obj, self.course_path)
        if action in ("list", "retrieve"):
            return course.status == "published" or self._is_teacher(user, course)
        return self._is_teacher(user, course)

    def perform_create(self, serializer):
        course = serializer.validated_data.get(self.course_path)
        if course and not self._is_teacher(self.request.user, course):
            raise PermissionDenied("You can only add content to your own courses.")
        super().perform_create(serializer)


class CourseViewSet(InstructorOwned):
    queryset = Course.objects.select_related("category", "instructor")
    serializer_class = CourseSerializer
    public_actions = {"list", "retrieve"}
    filterset_fields = ["category", "level", "access", "status", "instructor", "language"]
    search_fields = ["title", "subtitle", "description"]
    lookup_field = "slug"

    def is_allowed(self, action, user):
        learner = {"enroll", "save", "recommended", "my_learning", "ai_tutor"}
        if action in learner and user.is_authenticated:
            return True
        return super().is_allowed(action, user)

    def is_allowed_object(self, action, user, obj):
        if action in ("enroll", "save", "ai_tutor"):
            return obj.status == "published"
        return super().is_allowed_object(action, user, obj)

    def get_queryset(self):
        u = self.request.user
        qs = Course.objects.select_related("category", "instructor")
        if u.is_authenticated and u.has_code("academy.manage"):
            return qs
        pub = Q(status="published")
        if u.is_authenticated and u.has_code("academy.teach"):
            return qs.filter(pub | Q(instructor=u))
        return qs.filter(pub)

    def perform_create(self, serializer):
        u = self.request.user
        prof = getattr(u, "instructor_profile", None)
        if not u.has_code("academy.manage") and (not prof or prof.status != "approved"):
            raise PermissionDenied("Your instructor profile must be approved before you create courses.")
        slug = slugify(serializer.validated_data["title"])[:200] or secrets.token_hex(4)
        if Course.objects.filter(slug=slug).exists():
            slug = f"{slug}-{secrets.token_hex(2)}"
        serializer.save(instructor=u, slug=slug)

    @decorators.action(detail=True, methods=["post"])
    def submit_for_review(self, request, slug=None):
        c = self.get_object()
        if not self._is_teacher(request.user, c):
            raise PermissionDenied()
        if not c.lessons.exists():
            raise ValidationError("Add at least one lesson before submitting.")
        c.status = "pending_review"
        c.save(update_fields=["status"])
        return response.Response(CourseSerializer(c, context={"request": request}).data)

    @decorators.action(detail=True, methods=["post"])
    def review(self, request, slug=None):
        self.require("academy.manage")
        c = self.get_object()
        decision = request.data.get("decision")
        if decision not in ("publish", "reject"):
            raise ValidationError({"decision": "publish or reject"})
        c.status = "published" if decision == "publish" else "rejected"
        c.review_notes = request.data.get("notes", "")
        if decision == "publish":
            c.published_at = timezone.now()
        c.save()
        audit(f"academy.course_{c.status}", target=c)
        return response.Response(CourseSerializer(c, context={"request": request}).data)

    @decorators.action(detail=True, methods=["post"])
    def enroll(self, request, slug=None):
        enr, pay = services.enroll(request.user, self.get_object(), request.data.get("phone"), request.data.get("license_code"))
        data = {"enrollment": EnrollmentSerializer(enr).data}
        if pay:
            from apps.payments.serializers import PaymentSerializer

            data["payment"] = PaymentSerializer(pay).data
        return response.Response(data, status=201)

    @decorators.action(detail=True, methods=["post"])
    def save(self, request, slug=None):
        c = self.get_object()
        enr, created = Enrollment.objects.get_or_create(student=request.user, course=c, defaults={"status": "cancelled", "is_saved_only": True})
        return response.Response(EnrollmentSerializer(enr).data, status=201 if created else 200)

    @decorators.action(detail=False, methods=["get"])
    def recommended(self, request):
        return response.Response(CourseSerializer(services.recommendations(request.user), many=True, context={"request": request}).data)

    @decorators.action(detail=False, methods=["get"])
    def my_learning(self, request):
        enrs = Enrollment.objects.filter(student=request.user).select_related("course", "certificate")
        return response.Response(EnrollmentSerializer(enrs, many=True).data)

    @decorators.action(detail=True, methods=["get"])
    def analytics(self, request, slug=None):
        c = self.get_object()
        if not self._is_teacher(request.user, c):
            raise PermissionDenied()
        e = c.enrollments.exclude(is_saved_only=True)
        return response.Response({"enrollments": e.count(), "active": e.filter(status="active").count(),
                                  "completed": e.filter(status="completed").count(),
                                  "completion_rate": round(100 * e.filter(status="completed").count() / e.count(), 1) if e.count() else None,
                                  "avg_progress": e.aggregate(a=Avg("progress_percent"))["a"],
                                  "quiz_avg": {q.title: q.attempts.aggregate(a=Avg("score_percent"))["a"] for q in c.quizzes.all()}})

    @decorators.action(detail=True, methods=["post"])
    def ai_tutor(self, request, slug=None):
        from apps.ai.assistants import chat

        c = self.get_object()
        q = request.data.get("question", "")
        return response.Response(chat(request.user, "learning", f"[Course: {c.title}] {q}", request.data.get("conversation")))


class LessonViewSet(InstructorOwned):
    queryset = Lesson.objects.select_related("course")
    serializer_class = LessonSerializer
    filterset_fields = ["course"]

    def get_queryset(self):
        u = self.request.user
        if u.has_code("academy.manage"):
            return Lesson.objects.all()
        return Lesson.objects.filter(Q(course__status="published") | Q(course__instructor=u))

    def is_allowed(self, action, user):
        if action == "complete":
            return True
        return super().is_allowed(action, user)

    def is_allowed_object(self, action, user, obj):
        if action == "complete":
            return services.can_view_lesson(user, obj)
        return super().is_allowed_object(action, user, obj)

    @decorators.action(detail=True, methods=["post"])
    def complete(self, request, pk=None):
        lesson = self.get_object()
        enr = get_object_or_404(Enrollment, student=request.user, course=lesson.course, status__in=["active", "completed"])
        return response.Response(EnrollmentSerializer(services.complete_lesson(enr, lesson)).data)


class AssignmentViewSet(InstructorOwned):
    queryset = Assignment.objects.select_related("course")
    serializer_class = AssignmentSerializer
    filterset_fields = ["course"]


class SubmissionViewSet(NetPilotViewSet):
    queryset = Submission.objects.select_related("assignment__course", "student")
    serializer_class = SubmissionSerializer
    module = "academy"
    owner_field = "student"
    owner_create = True
    owner_actions = {"list", "retrieve", "create"}
    filterset_fields = ["assignment", "student"]

    def get_queryset(self):
        u = self.request.user
        if u.has_code("academy.manage"):
            return self.queryset.all()
        return self.queryset.filter(Q(student=u) | Q(assignment__course__instructor=u))

    def is_allowed(self, action, user):
        return True if action in ("list", "retrieve", "create", "grade") else super().is_allowed(action, user)

    def is_allowed_object(self, action, user, obj):
        teacher = obj.assignment.course.instructor_id == user.pk or user.has_code("academy.manage")
        return teacher if action == "grade" else (teacher or obj.student_id == user.pk)

    def perform_create(self, serializer):
        a = serializer.validated_data["assignment"]
        if not Enrollment.objects.filter(student=self.request.user, course=a.course, status__in=["active", "completed"]).exists():
            raise PermissionDenied("Enroll in the course first.")
        serializer.save(student=self.request.user)

    @decorators.action(detail=True, methods=["post"])
    def grade(self, request, pk=None):
        s = self.get_object()
        score = to_int(request.data.get("score"), -1)
        if not 0 <= score <= s.assignment.max_score:
            raise ValidationError({"score": "Invalid score."})
        s.score, s.feedback, s.graded_by, s.graded_at = score, request.data.get("feedback", ""), request.user, timezone.now()
        s.save()
        return response.Response(SubmissionSerializer(s).data)


class QuizViewSet(InstructorOwned):
    queryset = Quiz.objects.select_related("course").prefetch_related("questions")
    serializer_class = QuizSerializer
    filterset_fields = ["course", "is_final_assessment", "is_skill_assessment"]

    def is_allowed(self, action, user):
        return True if action == "attempt" else super().is_allowed(action, user)

    def is_allowed_object(self, action, user, obj):
        if action in ("attempt", "retrieve"):
            return obj.is_skill_assessment or Enrollment.objects.filter(student=user, course=obj.course, status__in=["active", "completed"]).exists() \
                or self._is_teacher(user, obj.course)
        return super().is_allowed_object(action, user, obj)

    @decorators.action(detail=True, methods=["post"])
    def attempt(self, request, pk=None):
        a, feedback = services.grade_quiz(request.user, self.get_object(), request.data.get("answers", {}))
        return response.Response({"attempt": QuizAttemptSerializer(a).data, "feedback": feedback})


class QuestionViewSet(InstructorOwned):
    queryset = Question.objects.select_related("quiz__course")
    serializer_class = QuestionSerializer
    course_path = "quiz"

    def is_allowed_object(self, action, user, obj):
        return self._is_teacher(user, obj.quiz.course)

    def perform_create(self, serializer):
        if not self._is_teacher(self.request.user, serializer.validated_data["quiz"].course):
            raise PermissionDenied()
        serializer.save()

    def get_queryset(self):
        u = self.request.user
        return self.queryset.all() if u.has_code("academy.manage") else self.queryset.filter(quiz__course__instructor=u)


class EnrollmentViewSet(NetPilotViewSet):
    queryset = Enrollment.objects.select_related("course", "student")
    serializer_class = EnrollmentSerializer
    module = "academy"
    owner_field = "student"
    http_method_names = ["get"]
    filterset_fields = ["course", "status"]

    def get_queryset(self):
        u = self.request.user
        if u.has_code("academy.manage"):
            return self.queryset.all()
        return self.queryset.filter(Q(student=u) | Q(course__instructor=u))

    def is_allowed(self, action, user):
        return True

    def is_allowed_object(self, action, user, obj):
        return True


class CertificateVerifyView(views.APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request, code):
        c = Certificate.objects.filter(verification_code=code).select_related("enrollment__course", "enrollment__student").first()
        if not c:
            return response.Response({"valid": False}, status=404)
        return response.Response({"valid": not c.is_revoked, "number": c.number, "course": c.enrollment.course.title,
                                  "student": c.enrollment.student.get_full_name(), "issued_at": c.issued_at})


class CertificatePDFView(views.APIView):
    def get(self, request, pk):
        c = get_object_or_404(Certificate.objects.select_related("enrollment__course", "enrollment__student"), pk=pk)
        if c.enrollment.student_id != request.user.pk and not request.user.has_code("academy.manage"):
            raise PermissionDenied()
        e = c.enrollment
        return pdf_response(c.number, "Certificate of Completion", ["", ""],
                            [("Awarded to", e.student.get_full_name()), ("Course", e.course.title),
                             ("Completed", e.completed_at.date() if e.completed_at else ""), ("Certificate no.", c.number),
                             ("Verify at", f"{settings.PUBLIC_SITE_URL}/verify/{c.verification_code}")])


class InstructorProfileViewSet(NetPilotViewSet):
    queryset = InstructorProfile.objects.select_related("user")
    serializer_class = InstructorProfileSerializer
    module = "academy"
    owner_field = "user"
    owner_create = True
    owner_actions = {"list", "retrieve", "create", "partial_update"}
    filterset_fields = ["status"]

    def set_owner(self, serializer):
        if InstructorProfile.objects.filter(user=self.request.user).exists():
            raise ValidationError("You already applied.")
        if not serializer.validated_data.get("content_rights_confirmed"):
            raise ValidationError({"content_rights_confirmed": "Please confirm you hold rights to your content."})
        return {"user": self.request.user}

    @decorators.action(detail=True, methods=["post"])
    def decide(self, request, pk=None):
        self.require("academy.manage")
        p = self.get_object()
        p.status = "approved" if request.data.get("approve") else "rejected"
        p.save(update_fields=["status"])
        if p.status == "approved":
            u = p.user
            if u.role in ("residential_customer", "academy_student") or u.is_customer:
                if u.role == "academy_student":
                    u.role = "academy_instructor"
                else:
                    u.extra_permissions = list(set(u.extra_permissions + ["academy.teach"]))
                u.save()
        audit("academy.instructor_decision", target=p, metadata={"status": p.status})
        return response.Response(InstructorProfileSerializer(p).data)


class LearningPathViewSet(NetPilotViewSet):
    queryset = LearningPath.objects.prefetch_related("courses")
    serializer_class = LearningPathSerializer
    module = "academy"
    public_actions = {"list", "retrieve"}

    def public_queryset(self, qs):
        return qs

    def is_allowed(self, action, user):
        return action in ("list", "retrieve") or user.has_code("academy.manage")

    def get_queryset(self):
        return self.queryset.all()


class DiscussionThreadViewSet(NetPilotViewSet):
    queryset = DiscussionThread.objects.filter(is_hidden=False).select_related("author")
    serializer_class = DiscussionThreadSerializer
    module = "academy"
    owner_field = "author"
    owner_create = True
    owner_actions = {"list", "retrieve", "create", "partial_update", "destroy"}
    filterset_fields = ["course"]

    def get_queryset(self):
        from django.db.models import Q

        u = self.request.user
        if u.has_code("academy.manage"):
            return self.queryset.all()
        return self.queryset.filter(Q(course__enrollments__student=u) | Q(course__instructor=u)).distinct()

    def is_allowed(self, action, user):
        return True

    def set_owner(self, serializer):
        course = serializer.validated_data["course"]
        if not (course.enrollments.filter(student=self.request.user).exists() or course.instructor_id == self.request.user.pk):
            raise PermissionDenied("Enroll to join the discussion.")
        return {"author": self.request.user}


class DiscussionPostViewSet(NetPilotViewSet):
    queryset = DiscussionPost.objects.filter(is_hidden=False).select_related("author")
    serializer_class = DiscussionPostSerializer
    module = "academy"
    owner_field = "author"
    owner_create = True
    owner_actions = {"list", "retrieve", "create", "partial_update", "destroy"}
    filterset_fields = ["thread"]

    def get_queryset(self):
        return self.queryset.all()

    def is_allowed(self, action, user):
        return True

    def set_owner(self, serializer):
        return {"author": self.request.user}


class LiveClassViewSet(InstructorOwned):
    queryset = LiveClass.objects.select_related("course")
    serializer_class = LiveClassSerializer
    filterset_fields = ["course"]

    def perform_create(self, serializer):
        course = serializer.validated_data["course"]
        if not self._is_teacher(self.request.user, course):
            raise PermissionDenied()
        url = serializer.validated_data.get("join_url") or f"https://meet.jit.si/NetPilot-{course.slug}-{secrets.token_hex(4)}"
        serializer.save(join_url=url)


class InstitutionalLicenseViewSet(NetPilotViewSet):
    queryset = InstitutionalLicense.objects.all()
    serializer_class = InstitutionalLicenseSerializer
    module = "academy"
    owner_field = "admin_user"
    manage_code = "academy.manage"
    view_code = "academy.manage"

    def perform_create(self, serializer):
        serializer.save(join_code=secrets.token_hex(4).upper())


class ContentReportViewSet(NetPilotViewSet):
    queryset = ContentReport.objects.all()
    serializer_class = ContentReportSerializer
    module = "academy"
    owner_field = "reporter"
    owner_create = True
    view_code = "academy.manage"

    def set_owner(self, serializer):
        return {"reporter": self.request.user}

    @decorators.action(detail=True, methods=["post"])
    def resolve(self, request, pk=None):
        self.require("academy.manage")
        r = self.get_object()
        r.status, r.resolved_by = request.data.get("status", "action_taken"), request.user
        r.save()
        if r.status == "action_taken":
            for obj in (r.thread, r.post):
                if obj:
                    obj.is_hidden = True
                    obj.save(update_fields=["is_hidden"])
            if r.course and request.data.get("unpublish"):
                r.course.status = "archived"
                r.course.save(update_fields=["status"])
        return response.Response(ContentReportSerializer(r).data)


class InstructorEarningViewSet(NetPilotViewSet):
    queryset = InstructorEarning.objects.all()
    serializer_class = InstructorEarningSerializer
    module = "academy"
    owner_field = "instructor"
    http_method_names = ["get"]
    view_code = "academy.manage"


class AcademyReportView(views.APIView):
    def get(self, request):
        if not request.user.has_code("academy.manage"):
            raise PermissionDenied()
        rows = [(c.title, c.status, c.enrollments.count(), c.enrollments.filter(status="completed").count(), c.access, c.price)
                for c in Course.objects.all()]
        if request.query_params.get("export"):
            return export(request, "academy", "Education report", ["Course", "Status", "Enrolled", "Completed", "Access", "Price"], rows)
        return response.Response({"courses": len(rows), "enrollments": Enrollment.objects.exclude(is_saved_only=True).count(),
                                  "certificates": Certificate.objects.count(),
                                  "instructors_pending": InstructorProfile.objects.filter(status="pending").count(),
                                  "rows": [dict(zip(["course", "status", "enrolled", "completed", "access", "price"], r)) for r in rows]})
