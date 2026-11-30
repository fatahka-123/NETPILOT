import secrets

from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class CourseCategory(TimeStampedModel):
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(unique=True)
    icon = models.CharField(max_length=40, blank=True)

    def __str__(self):
        return self.name


class InstructorProfile(TimeStampedModel):
    STATUS_CHOICES = [("pending", "Pending approval"), ("approved", "Approved"), ("rejected", "Rejected"), ("suspended", "Suspended")]
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="instructor_profile")
    bio = models.TextField(blank=True)
    expertise = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending")
    revenue_share_percent = models.DecimalField(max_digits=5, decimal_places=2, default=70)
    payout_phone = models.CharField(max_length=15, blank=True)
    content_rights_confirmed = models.BooleanField(default=False, help_text="Instructor confirms rights to all uploaded content")


class Course(TimeStampedModel):
    LEVEL_CHOICES = [("beginner", "Beginner"), ("intermediate", "Intermediate"), ("advanced", "Advanced")]
    STATUS_CHOICES = [("draft", "Draft"), ("pending_review", "Pending review"), ("published", "Published"), ("rejected", "Rejected"),
                      ("archived", "Archived")]
    ACCESS_CHOICES = [("free", "Free"), ("premium", "Premium (one-time)"), ("subscription", "Included in Academy subscription"),
                      ("sponsored", "Sponsored programme")]
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True)
    subtitle = models.CharField(max_length=255, blank=True)
    description = models.TextField()
    category = models.ForeignKey(CourseCategory, on_delete=models.PROTECT, related_name="courses")
    instructor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="courses_taught")
    level = models.CharField(max_length=15, choices=LEVEL_CHOICES, default="beginner")
    language = models.CharField(max_length=5, default="en")
    thumbnail = models.ImageField(upload_to="academy/thumbs/", blank=True)
    access = models.CharField(max_length=12, choices=ACCESS_CHOICES, default="free")
    price = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    sponsor = models.CharField(max_length=150, blank=True)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default="draft", db_index=True)
    learning_outcomes = models.JSONField(default=list, blank=True)
    prerequisites = models.JSONField(default=list, blank=True)
    estimated_hours = models.PositiveSmallIntegerField(default=1)
    certificate_enabled = models.BooleanField(default=True)
    pass_mark_percent = models.PositiveSmallIntegerField(default=70)
    license_note = models.CharField(max_length=255, blank=True, help_text="Licensing/IP permissions for third-party material")
    review_notes = models.TextField(blank=True)
    published_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.title


class Lesson(TimeStampedModel):
    TYPE_CHOICES = [("video", "Video"), ("text", "Reading"), ("download", "Downloadable material"), ("live", "Live class")]
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="lessons")
    module_title = models.CharField(max_length=150, default="Module 1")
    title = models.CharField(max_length=200)
    lesson_type = models.CharField(max_length=10, choices=TYPE_CHOICES, default="video")
    order = models.PositiveIntegerField(default=0)
    video_file = models.FileField(upload_to="academy/videos/", blank=True)
    video_url = models.URLField(blank=True)
    content = models.TextField(blank=True)
    material = models.FileField(upload_to="academy/materials/", blank=True)
    duration_minutes = models.PositiveSmallIntegerField(default=5)
    is_preview = models.BooleanField(default=False)

    class Meta:
        ordering = ["course", "order"]


class Enrollment(TimeStampedModel):
    STATUS_CHOICES = [("pending_payment", "Pending payment"), ("active", "Active"), ("completed", "Completed"), ("cancelled", "Cancelled")]
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="enrollments")
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="enrollments")
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="active")
    progress_percent = models.PositiveSmallIntegerField(default=0)
    completed_at = models.DateTimeField(null=True, blank=True)
    payment = models.ForeignKey("payments.Payment", on_delete=models.SET_NULL, null=True, blank=True, related_name="academy_enrollments")
    license = models.ForeignKey("InstitutionalLicense", on_delete=models.SET_NULL, null=True, blank=True)
    is_saved_only = models.BooleanField(default=False, help_text="Saved/bookmarked, not yet enrolled")

    class Meta:
        unique_together = ("student", "course")


class LessonProgress(models.Model):
    enrollment = models.ForeignKey(Enrollment, on_delete=models.CASCADE, related_name="lesson_progress")
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE)
    completed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("enrollment", "lesson")


class Assignment(TimeStampedModel):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="assignments")
    title = models.CharField(max_length=200)
    instructions = models.TextField()
    due_days_after_enrollment = models.PositiveSmallIntegerField(null=True, blank=True)
    max_score = models.PositiveSmallIntegerField(default=100)


class Submission(TimeStampedModel):
    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE, related_name="submissions")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="assignment_submissions")
    text = models.TextField(blank=True)
    file = models.FileField(upload_to="academy/submissions/", blank=True)
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    feedback = models.TextField(blank=True)
    graded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    graded_at = models.DateTimeField(null=True, blank=True)


class Quiz(TimeStampedModel):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="quizzes")
    lesson = models.ForeignKey(Lesson, on_delete=models.SET_NULL, null=True, blank=True)
    title = models.CharField(max_length=200)
    is_final_assessment = models.BooleanField(default=False)
    pass_percent = models.PositiveSmallIntegerField(default=70)
    max_attempts = models.PositiveSmallIntegerField(default=3)
    is_skill_assessment = models.BooleanField(default=False)


class Question(models.Model):
    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE, related_name="questions")
    text = models.TextField()
    options = models.JSONField(help_text='["option A", "option B", ...]')
    correct_index = models.PositiveSmallIntegerField()
    explanation = models.TextField(blank=True)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order"]


class QuizAttempt(TimeStampedModel):
    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE, related_name="attempts")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="quiz_attempts")
    answers = models.JSONField(default=dict)
    score_percent = models.PositiveSmallIntegerField(default=0)
    passed = models.BooleanField(default=False)


class Certificate(TimeStampedModel):
    enrollment = models.OneToOneField(Enrollment, on_delete=models.CASCADE, related_name="certificate")
    number = models.CharField(max_length=20, unique=True)
    verification_code = models.CharField(max_length=16, unique=True)
    issued_at = models.DateTimeField(auto_now_add=True)
    is_revoked = models.BooleanField(default=False)

    @staticmethod
    def new_codes():
        return "NPA" + secrets.token_hex(4).upper(), secrets.token_urlsafe(9)


class LearningPath(TimeStampedModel):
    title = models.CharField(max_length=200)
    slug = models.SlugField(unique=True)
    description = models.TextField(blank=True)
    courses = models.ManyToManyField(Course, through="LearningPathStep")
    target_role = models.CharField(max_length=100, blank=True)


class LearningPathStep(models.Model):
    path = models.ForeignKey(LearningPath, on_delete=models.CASCADE)
    course = models.ForeignKey(Course, on_delete=models.CASCADE)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order"]


class DiscussionThread(TimeStampedModel):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="threads")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.CharField(max_length=200)
    body = models.TextField()
    is_hidden = models.BooleanField(default=False)


class DiscussionPost(TimeStampedModel):
    thread = models.ForeignKey(DiscussionThread, on_delete=models.CASCADE, related_name="posts")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    body = models.TextField()
    is_hidden = models.BooleanField(default=False)


class LiveClass(TimeStampedModel):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="live_classes")
    title = models.CharField(max_length=200)
    starts_at = models.DateTimeField()
    duration_minutes = models.PositiveSmallIntegerField(default=60)
    provider = models.CharField(max_length=20, default="jitsi", choices=[("jitsi", "Jitsi Meet"), ("zoom", "Zoom"), ("meet", "Google Meet")])
    join_url = models.URLField(blank=True)
    recording_url = models.URLField(blank=True)


class InstitutionalLicense(TimeStampedModel):
    organisation = models.CharField(max_length=150)
    business_account = models.ForeignKey("business.BusinessAccount", on_delete=models.SET_NULL, null=True, blank=True)
    seats = models.PositiveIntegerField()
    courses = models.ManyToManyField(Course, blank=True, help_text="Empty = all premium courses")
    valid_from = models.DateField()
    valid_until = models.DateField()
    admin_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    join_code = models.CharField(max_length=12, unique=True)
    partnership_note = models.CharField(max_length=255, blank=True)


class ContentReport(TimeStampedModel):
    STATUS_CHOICES = [("open", "Open"), ("action_taken", "Action taken"), ("dismissed", "Dismissed")]
    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    course = models.ForeignKey(Course, on_delete=models.CASCADE, null=True, blank=True)
    thread = models.ForeignKey(DiscussionThread, on_delete=models.CASCADE, null=True, blank=True)
    post = models.ForeignKey(DiscussionPost, on_delete=models.CASCADE, null=True, blank=True)
    reason = models.CharField(max_length=40, choices=[("copyright", "Copyright / IP"), ("inappropriate", "Inappropriate"),
                                                       ("spam", "Spam"), ("inaccurate", "Inaccurate"), ("other", "Other")])
    details = models.TextField(blank=True)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default="open")
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")


class InstructorEarning(TimeStampedModel):
    instructor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="instructor_earnings")
    enrollment = models.OneToOneField(Enrollment, on_delete=models.CASCADE)
    gross = models.DecimalField(max_digits=10, decimal_places=2)
    share_percent = models.DecimalField(max_digits=5, decimal_places=2)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    paid = models.BooleanField(default=False)
