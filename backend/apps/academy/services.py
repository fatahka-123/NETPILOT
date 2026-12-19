from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from .models import Certificate, Enrollment, InstructorEarning, LessonProgress, QuizAttempt


def has_subscription_access(user):
    c = getattr(user, "customer", None)
    return bool(c and c.subscriptions.filter(package__category="academy", status__in=["active", "grace"]).exists())


def can_view_lesson(user, lesson):
    if lesson.is_preview:
        return True
    if not user.is_authenticated:
        return False
    if lesson.course.instructor_id == user.pk or user.has_code("academy.manage"):
        return True
    return Enrollment.objects.filter(student=user, course=lesson.course, status__in=["active", "completed"]).exists()


@transaction.atomic
def enroll(user, course, phone=None, license_code=None):
    if course.status != "published":
        raise ValidationError("This course is not open for enrollment.")
    existing = Enrollment.objects.filter(student=user, course=course).first()
    if existing and existing.status in ("active", "completed"):
        return existing, None
    enr = existing or Enrollment(student=user, course=course)
    enr.is_saved_only = False
    if license_code:
        from .models import InstitutionalLicense

        lic = InstitutionalLicense.objects.filter(join_code=license_code, valid_from__lte=timezone.localdate(),
                                                  valid_until__gte=timezone.localdate()).first()
        if not lic or (lic.courses.exists() and not lic.courses.filter(pk=course.pk).exists()):
            raise ValidationError({"license_code": "Invalid licence code for this course."})
        if lic.enrollment_set.values("student").distinct().count() >= lic.seats:
            raise ValidationError({"license_code": "All licence seats are in use."})
        enr.license, enr.status = lic, "active"
        enr.save()
        return enr, None
    if course.access in ("free", "sponsored") or (course.access == "subscription" and has_subscription_access(user)):
        enr.status = "active"
        enr.save()
        return enr, None
    if course.access == "subscription":
        raise ValidationError("This course is included with an Academy subscription. Subscribe to get access.")
    customer = getattr(user, "customer", None)
    from apps.payments.services import initiate_payment

    enr.status = "pending_payment"
    enr.save()
    pay = initiate_payment(customer=customer, purpose="academy", amount=course.price, phone=phone or user.phone,
                           initiated_by=user, description="NetPilot Academy")
    enr.payment = pay
    enr.save(update_fields=["payment"])
    return enr, pay


def activate_paid_enrollments(payment):
    for enr in payment.academy_enrollments.select_related("course"):
        if enr.status == "pending_payment":
            enr.status = "active"
            enr.save(update_fields=["status"])
            profile = getattr(enr.course.instructor, "instructor_profile", None)
            share = profile.revenue_share_percent if profile else Decimal(70)
            InstructorEarning.objects.get_or_create(enrollment=enr, defaults={
                "instructor": enr.course.instructor, "gross": payment.amount, "share_percent": share,
                "amount": (payment.amount * share / 100).quantize(Decimal("0.01"))})


def complete_lesson(enrollment, lesson):
    LessonProgress.objects.get_or_create(enrollment=enrollment, lesson=lesson)
    total = enrollment.course.lessons.count() or 1
    done = enrollment.lesson_progress.count()
    enrollment.progress_percent = min(100, round(100 * done / total))
    enrollment.save(update_fields=["progress_percent"])
    maybe_complete(enrollment)
    return enrollment


def grade_quiz(user, quiz, answers: dict):
    attempts = QuizAttempt.objects.filter(quiz=quiz, student=user).count()
    if attempts >= quiz.max_attempts:
        raise ValidationError(f"Maximum of {quiz.max_attempts} attempts reached.")
    qs = list(quiz.questions.all())
    if not qs:
        raise ValidationError("Quiz has no questions.")
    correct = sum(1 for q in qs if str(answers.get(str(q.id))) == str(q.correct_index))
    pct = round(100 * correct / len(qs))
    a = QuizAttempt.objects.create(quiz=quiz, student=user, answers=answers, score_percent=pct, passed=pct >= _pass_mark(quiz))
    feedback = [{"question": q.id, "correct": str(answers.get(str(q.id))) == str(q.correct_index), "explanation": q.explanation} for q in qs]
    enr = Enrollment.objects.filter(student=user, course=quiz.course).first()
    if enr:
        maybe_complete(enr)
    return a, feedback


def _pass_mark(quiz):
    """A course's final assessment uses the course pass mark shown to learners ("score at least X%"), if higher."""
    mark = quiz.pass_percent or 0
    if quiz.is_final_assessment and quiz.course.pass_mark_percent:
        mark = max(mark, quiz.course.pass_mark_percent)
    return mark


def maybe_complete(enrollment):
    if enrollment.status == "completed":
        return
    course = enrollment.course
    lessons_done = enrollment.progress_percent >= 100
    finals = course.quizzes.filter(is_final_assessment=True)
    finals_passed = all(QuizAttempt.objects.filter(quiz=q, student=enrollment.student, passed=True).exists() for q in finals)
    if lessons_done and finals_passed:
        enrollment.status, enrollment.completed_at = "completed", timezone.now()
        enrollment.save(update_fields=["status", "completed_at"])
        if course.certificate_enabled:
            num, code = Certificate.new_codes()
            Certificate.objects.get_or_create(enrollment=enrollment, defaults={"number": num, "verification_code": code})


def recommendations(user, limit=6):
    """Personalised: categories of courses the learner engaged with + failed-skill areas, else popular."""
    from django.db.models import Count

    from .models import Course

    cats = list(Enrollment.objects.filter(student=user).values_list("course__category", flat=True))
    taken = Enrollment.objects.filter(student=user).values_list("course", flat=True)
    qs = Course.objects.filter(status="published").exclude(pk__in=taken)
    if cats:
        qs = qs.filter(category__in=cats)
    out = list(qs.annotate(n=Count("enrollments")).order_by("-n")[:limit])
    if len(out) < limit:
        out += list(Course.objects.filter(status="published").exclude(pk__in=list(taken) + [c.pk for c in out])
                    .annotate(n=Count("enrollments")).order_by("-n")[: limit - len(out)])
    return out
