from rest_framework import serializers

from apps.core.api import model_serializer

from .models import (Assignment, Certificate, ContentReport, Course, CourseCategory, DiscussionPost, DiscussionThread,
                     Enrollment, InstitutionalLicense, InstructorEarning, InstructorProfile, LearningPath, Lesson, LiveClass,
                     Question, Quiz, QuizAttempt, Submission)

CourseCategorySerializer = model_serializer(CourseCategory)
InstructorProfileSerializer = model_serializer(InstructorProfile, read_only=("user", "status", "revenue_share_percent"))
AssignmentSerializer = model_serializer(Assignment)
SubmissionSerializer = model_serializer(Submission, read_only=("student", "score", "feedback", "graded_by", "graded_at"))
CertificateSerializer = model_serializer(Certificate)
LearningPathSerializer = model_serializer(LearningPath)
DiscussionThreadSerializer = model_serializer(DiscussionThread, read_only=("author", "is_hidden"))
DiscussionPostSerializer = model_serializer(DiscussionPost, read_only=("author", "is_hidden"))
LiveClassSerializer = model_serializer(LiveClass)
InstitutionalLicenseSerializer = model_serializer(InstitutionalLicense, read_only=("join_code",))
ContentReportSerializer = model_serializer(ContentReport, read_only=("reporter", "status", "resolved_by"))
InstructorEarningSerializer = model_serializer(InstructorEarning)
QuizAttemptSerializer = model_serializer(QuizAttempt, read_only=("student", "score_percent", "passed"))


class QuestionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Question
        fields = "__all__"


class StudentQuestionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Question
        fields = ["id", "text", "options", "order"]  # never expose the answer key to students


class QuizSerializer(serializers.ModelSerializer):
    questions = serializers.SerializerMethodField()

    class Meta:
        model = Quiz
        fields = "__all__"

    def get_questions(self, obj):
        req = self.context.get("request")
        teacher = req and (obj.course.instructor_id == req.user.pk or req.user.has_code("academy.manage"))
        return (QuestionSerializer if teacher else StudentQuestionSerializer)(obj.questions.all(), many=True).data


class LessonSerializer(serializers.ModelSerializer):
    locked = serializers.SerializerMethodField()

    class Meta:
        model = Lesson
        fields = "__all__"

    def get_locked(self, obj):
        from .services import can_view_lesson

        req = self.context.get("request")
        return not (req and can_view_lesson(req.user, obj))

    def to_representation(self, obj):
        data = super().to_representation(obj)
        if data["locked"]:
            for k in ("video_file", "video_url", "content", "material"):
                data[k] = None
        return data


class CourseSerializer(serializers.ModelSerializer):
    instructor_name = serializers.CharField(source="instructor.get_full_name", read_only=True)
    category_name = serializers.CharField(source="category.name", read_only=True)
    lesson_count = serializers.IntegerField(source="lessons.count", read_only=True)
    enrolled = serializers.SerializerMethodField()

    class Meta:
        model = Course
        fields = "__all__"
        read_only_fields = ["instructor", "status", "review_notes", "published_at", "public_id", "is_demo"]

    def get_enrolled(self, obj):
        req = self.context.get("request")
        if not req or not req.user.is_authenticated:
            return None
        e = obj.enrollments.filter(student=req.user).first()
        return {"status": e.status, "progress": e.progress_percent} if e else None


class EnrollmentSerializer(serializers.ModelSerializer):
    course_title = serializers.CharField(source="course.title", read_only=True)
    course_slug = serializers.CharField(source="course.slug", read_only=True)
    certificate = CertificateSerializer(read_only=True)

    class Meta:
        model = Enrollment
        fields = "__all__"
        read_only_fields = ["student", "status", "progress_percent", "completed_at", "payment", "license", "public_id", "is_demo"]
