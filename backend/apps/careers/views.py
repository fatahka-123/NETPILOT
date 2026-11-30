import secrets

from django.db.models import Count, F, Q
from django.utils import timezone
from django.utils.text import slugify
from rest_framework import decorators, permissions, response, views
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.api import NetPilotViewSet
from apps.core.audit import audit

from . import services
from .models import (ClientInquiry, Employer, FreelanceService, JobAlert, JobApplication, JobListing, JobReport, SavedJob,
                     SeekerProfile)
from .serializers import (ClientInquirySerializer, EmployerSerializer, FreelanceServiceSerializer, JobAlertSerializer,
                          JobApplicationSerializer, JobListingSerializer, JobReportSerializer, SavedJobSerializer,
                          SeekerProfileSerializer)


class OwnedByUser(NetPilotViewSet):
    module = "careers"
    view_code = "careers.moderate"
    manage_code = "careers.moderate"
    owner_create = True
    owner_actions = {"list", "retrieve", "create", "update", "partial_update", "destroy"}
    owner_field = "user"

    def set_owner(self, serializer):
        return {self.owner_field: self.request.user}


class SeekerProfileViewSet(OwnedByUser):
    queryset = SeekerProfile.objects.select_related("user")
    serializer_class = SeekerProfileSerializer
    owner_actions = OwnedByUser.owner_actions | {"me"}

    def get_queryset(self):
        u = self.request.user
        if u.has_code("careers.moderate"):
            return self.queryset.all()
        q = Q(user=u)
        if hasattr(u, "employer") and u.employer.status == "verified":
            q |= Q(is_public=True)  # only verified employers can browse candidate profiles
        return self.queryset.filter(q)

    @decorators.action(detail=False, methods=["get", "patch"])
    def me(self, request):
        prof, _ = SeekerProfile.objects.get_or_create(user=request.user)
        if request.method == "PATCH":
            s = SeekerProfileSerializer(prof, data=request.data, partial=True)
            s.is_valid(raise_exception=True)
            s.save()
        return response.Response(SeekerProfileSerializer(prof).data)


class EmployerViewSet(OwnedByUser):
    queryset = Employer.objects.all()
    serializer_class = EmployerSerializer
    public_actions = {"list", "retrieve"}
    filterset_fields = ["status", "industry"]

    def public_queryset(self, qs):
        return qs.filter(status="verified")

    def get_queryset(self):
        u = self.request.user
        if u.is_authenticated and u.has_code("careers.moderate"):
            return Employer.objects.all()
        q = Q(status="verified")
        if u.is_authenticated:
            q |= Q(user=u)
        return Employer.objects.filter(q)

    def set_owner(self, serializer):
        if Employer.objects.filter(user=self.request.user).exists():
            raise ValidationError("You already have an employer profile.")
        slug = slugify(serializer.validated_data["company_name"])[:200] or secrets.token_hex(3)
        if Employer.objects.filter(slug=slug).exists():
            slug = f"{slug}-{secrets.token_hex(2)}"
        return {"user": self.request.user, "slug": slug}

    @decorators.action(detail=True, methods=["post"])
    def verify(self, request, pk=None):
        self.require("careers.moderate")
        e = self.get_object()
        e.status = "verified" if request.data.get("approve") else "rejected"
        e.verified_at = timezone.now() if e.status == "verified" else None
        e.save()
        audit("careers.employer_decision", target=e, metadata={"status": e.status})
        return response.Response(EmployerSerializer(e).data)

    @decorators.action(detail=False, methods=["get"])
    def analytics(self, request):
        e = getattr(request.user, "employer", None)
        if not e:
            raise PermissionDenied()
        jobs = e.jobs.annotate(apps=Count("applications"))
        return response.Response({"jobs": jobs.count(), "published": jobs.filter(status="published").count(),
                                  "applications": sum(j.apps for j in jobs), "views": sum(j.views for j in jobs),
                                  "by_status": list(JobApplication.objects.filter(job__employer=e).values("status").annotate(n=Count("id")))})


class JobListingViewSet(NetPilotViewSet):
    queryset = JobListing.objects.select_related("employer")
    serializer_class = JobListingSerializer
    module = "careers"
    view_code = "careers.moderate"
    manage_code = "careers.moderate"
    public_actions = {"list", "retrieve"}
    filterset_fields = ["job_type", "is_remote", "employer", "status"]
    search_fields = ["title", "description", "location", "skills"]
    ordering_fields = ["created_at", "salary_max"]

    def get_queryset(self):
        u = self.request.user
        qs = JobListing.objects.select_related("employer")
        if u.is_authenticated and u.has_code("careers.moderate"):
            return qs
        if u.is_authenticated and hasattr(u, "employer") and self.request.query_params.get("mine"):
            return qs.filter(employer=u.employer)
        q = Q(status="published")
        if u.is_authenticated and hasattr(u, "employer"):
            q |= Q(employer=u.employer)
        if self.request.query_params.get("verified_only") == "true":
            qs = qs.filter(employer__status="verified")
        return qs.filter(q)

    def is_allowed(self, action, user):
        if action in ("list", "retrieve", "recommended", "save", "skills_gap", "report"):
            return action in ("list", "retrieve") or user.is_authenticated
        return user.is_authenticated and (hasattr(user, "employer") or user.has_code("careers.moderate"))

    def is_allowed_object(self, action, user, obj):
        if action in ("retrieve", "save", "skills_gap", "report"):
            return True
        return user.has_code("careers.moderate") or (hasattr(user, "employer") and obj.employer_id == user.employer.id)

    def retrieve(self, request, *args, **kwargs):
        obj = self.get_object()
        JobListing.objects.filter(pk=obj.pk).update(views=F("views") + 1)
        return response.Response(self.get_serializer(obj).data)

    def perform_create(self, serializer):
        emp = getattr(self.request.user, "employer", None)
        if not emp:
            raise PermissionDenied("Create an employer profile first.")
        job = serializer.save(employer=emp)
        score, signals = services.fraud_assess(job)
        job.fraud_score, job.fraud_signals = score, signals
        job.status = "flagged" if score >= 40 else ("published" if emp.status == "verified" else "pending")
        job.save()
        if job.status == "flagged":
            from apps.notifications.services import notify_staff

            notify_staff("careers.moderate", "generic", {"title": "Job listing flagged", "body": f"{job.title}: {', '.join(signals)}"})

    @decorators.action(detail=True, methods=["post"])
    def moderate(self, request, pk=None):
        self.require("careers.moderate")
        j = self.get_object()
        j.status = request.data.get("status", "published")
        j.save(update_fields=["status"])
        audit("careers.job_moderated", target=j, metadata={"status": j.status})
        return response.Response(JobListingSerializer(j).data)

    @decorators.action(detail=False, methods=["get"])
    def recommended(self, request):
        return response.Response(JobListingSerializer(services.recommend_jobs(request.user), many=True).data)

    @decorators.action(detail=True, methods=["post"])
    def save(self, request, pk=None):
        SavedJob.objects.get_or_create(user=request.user, job=self.get_object())
        return response.Response(status=204)

    @decorators.action(detail=True, methods=["get"])
    def skills_gap(self, request, pk=None):
        prof = getattr(request.user, "seeker_profile", None)
        return response.Response(services.skills_gap(prof.skills if prof else [], self.get_object()))

    @decorators.action(detail=True, methods=["post"])
    def report(self, request, pk=None):
        j = self.get_object()
        r = JobReport.objects.create(job=j, reporter=request.user, reason=request.data.get("reason", "other"),
                                     details=request.data.get("details", "")[:2000])
        if r.reason == "fee_requested" or j.reports.filter(status="open").count() >= 3:
            j.status = "flagged"
            j.save(update_fields=["status"])
        return response.Response(JobReportSerializer(r).data, status=201)


class JobApplicationViewSet(NetPilotViewSet):
    queryset = JobApplication.objects.select_related("job__employer", "applicant")
    serializer_class = JobApplicationSerializer
    module = "careers"
    view_code = "careers.moderate"
    filterset_fields = ["job", "status", "applicant"]

    def get_queryset(self):
        u = self.request.user
        if hasattr(u, "employer") and self.request.query_params.get("as_employer"):
            return self.queryset.filter(job__employer=u.employer)
        if u.has_code("careers.moderate"):
            return self.queryset.all()
        q = Q(applicant=u)
        if hasattr(u, "employer"):
            q |= Q(job__employer=u.employer)
        return self.queryset.filter(q)

    def is_allowed(self, action, user):
        return user.is_authenticated

    def is_allowed_object(self, action, user, obj):
        emp = hasattr(user, "employer") and obj.job.employer_id == user.employer.id
        if action in ("set_status",):
            return emp
        if action == "withdraw":
            return obj.applicant_id == user.pk
        return emp or obj.applicant_id == user.pk or user.has_code("careers.moderate")

    def perform_create(self, serializer):
        job = serializer.validated_data["job"]
        if job.status != "published":
            raise ValidationError("This job is not accepting applications.")
        if job.application_deadline and job.application_deadline < timezone.localdate():
            raise ValidationError("The application deadline has passed.")
        prof = getattr(self.request.user, "seeker_profile", None)
        cv = serializer.validated_data.get("cv") or (prof.cv if prof and prof.cv else None)
        a = serializer.save(applicant=self.request.user, **({"cv": cv} if cv else {}))
        from apps.notifications.services import notify

        notify(job.employer.user, "generic", {"title": f"New application: {job.title}", "body": self.request.user.get_full_name()})

    @decorators.action(detail=True, methods=["post"])
    def set_status(self, request, pk=None):
        a = self.get_object()
        st = request.data.get("status")
        if st not in dict(JobApplication.STATUS_CHOICES) or st == "withdrawn":
            raise ValidationError({"status": "Invalid."})
        a.status, a.employer_notes = st, request.data.get("notes", a.employer_notes)
        a.save()
        from apps.notifications.services import notify

        notify(a.applicant, "generic", {"title": f"Application update: {a.job.title}", "body": a.get_status_display()})
        return response.Response(JobApplicationSerializer(a).data)

    @decorators.action(detail=True, methods=["post"])
    def withdraw(self, request, pk=None):
        a = self.get_object()
        a.status = "withdrawn"
        a.save(update_fields=["status"])
        return response.Response(JobApplicationSerializer(a).data)


class SavedJobViewSet(OwnedByUser):
    queryset = SavedJob.objects.select_related("job")
    serializer_class = SavedJobSerializer


class JobAlertViewSet(OwnedByUser):
    queryset = JobAlert.objects.all()
    serializer_class = JobAlertSerializer


class FreelanceServiceViewSet(OwnedByUser):
    queryset = FreelanceService.objects.select_related("freelancer")
    serializer_class = FreelanceServiceSerializer
    owner_field = "freelancer"
    public_actions = {"list", "retrieve"}
    search_fields = ["title", "description", "category"]

    def public_queryset(self, qs):
        return qs.filter(status="published")

    def get_queryset(self):
        u = self.request.user
        if u.is_authenticated and not u.has_code("careers.moderate"):
            return FreelanceService.objects.filter(Q(status="published") | Q(freelancer=u))
        return super().get_queryset()


class ClientInquiryViewSet(NetPilotViewSet):
    queryset = ClientInquiry.objects.select_related("service")
    serializer_class = ClientInquirySerializer
    module = "careers"
    view_code = "careers.moderate"

    def get_queryset(self):
        u = self.request.user
        return self.queryset.filter(Q(client=u) | Q(service__freelancer=u))

    def is_allowed(self, action, user):
        return user.is_authenticated

    def is_allowed_object(self, action, user, obj):
        return obj.client_id == user.pk or obj.service.freelancer_id == user.pk

    def perform_create(self, serializer):
        inq = serializer.save(client=self.request.user)
        from apps.notifications.services import notify

        notify(inq.service.freelancer, "generic", {"title": f"New client inquiry: {inq.service.title}", "body": inq.message[:120]})


class JobReportViewSet(NetPilotViewSet):
    queryset = JobReport.objects.select_related("job")
    serializer_class = JobReportSerializer
    module = "careers"
    view_code = "careers.moderate"
    manage_code = "careers.moderate"
    owner_field = "reporter"
    filterset_fields = ["status", "reason"]

    @decorators.action(detail=True, methods=["post"])
    def handle(self, request, pk=None):
        self.require("careers.moderate")
        r = self.get_object()
        r.status = request.data.get("status", "actioned")
        r.save(update_fields=["status"])
        if r.status == "actioned":
            r.job.status = "removed"
            r.job.save(update_fields=["status"])
            if request.data.get("suspend_employer"):
                r.job.employer.status = "suspended"
                r.job.employer.save(update_fields=["status"])
        audit("careers.report_handled", target=r)
        return response.Response(JobReportSerializer(r).data)


class CareerAssistantView(views.APIView):
    """CV feedback, interview prep, JD analysis and career advice (uses the AI career assistant)."""

    def post(self, request):
        from apps.ai.assistants import chat

        task = request.data.get("task", "advice")
        prof = getattr(request.user, "seeker_profile", None)
        context = f"Profile: {prof.headline if prof else ''}; skills: {', '.join(prof.skills) if prof else ''}. " if prof else ""
        prompts = {"cv": "Review my CV summary and suggest specific improvements: ",
                   "interview": "Help me prepare for an interview for this role: ",
                   "jd": "Analyse this job description: key requirements, red flags, and how I match: ",
                   "advice": "Career advice: "}
        return response.Response(chat(request.user, "career", context + prompts.get(task, "") + request.data.get("text", "")[:3000],
                                      request.data.get("conversation")))
