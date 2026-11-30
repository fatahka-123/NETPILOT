from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class SeekerProfile(TimeStampedModel):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="seeker_profile")
    headline = models.CharField(max_length=150, blank=True)
    summary = models.TextField(blank=True)
    skills = models.JSONField(default=list, blank=True)
    experience_years = models.PositiveSmallIntegerField(default=0)
    location = models.CharField(max_length=120, blank=True)
    cv = models.FileField(upload_to="careers/cvs/", blank=True)
    portfolio_links = models.JSONField(default=list, blank=True)
    is_freelancer = models.BooleanField(default=False)
    hourly_rate = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    is_public = models.BooleanField(default=False, help_text="Visible to verified employers")
    academy_certificates_visible = models.BooleanField(default=True)


class Employer(TimeStampedModel):
    STATUS_CHOICES = [("pending", "Pending verification"), ("verified", "Verified"), ("rejected", "Rejected"), ("suspended", "Suspended")]
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="employer")
    company_name = models.CharField(max_length=150)
    slug = models.SlugField(unique=True)
    description = models.TextField(blank=True)
    website = models.URLField(blank=True)
    logo = models.ImageField(upload_to="careers/employers/", blank=True)
    industry = models.CharField(max_length=80, blank=True)
    location = models.CharField(max_length=120, blank=True)
    registration_number = models.CharField(max_length=60, blank=True)
    kra_pin = models.CharField(max_length=20, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending", db_index=True)
    plan = models.CharField(max_length=10, default="free", choices=[("free", "Free"), ("pro", "Pro"), ("enterprise", "Enterprise")])
    verified_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.company_name


class JobListing(TimeStampedModel):
    TYPE_CHOICES = [("full_time", "Full-time"), ("part_time", "Part-time"), ("contract", "Contract"), ("internship", "Internship"),
                    ("freelance", "Freelance project"), ("local_business", "Local business opportunity")]
    STATUS_CHOICES = [("pending", "Pending review"), ("published", "Published"), ("closed", "Closed"), ("flagged", "Flagged — under review"),
                      ("removed", "Removed")]
    employer = models.ForeignKey(Employer, on_delete=models.CASCADE, related_name="jobs")
    title = models.CharField(max_length=200)
    job_type = models.CharField(max_length=15, choices=TYPE_CHOICES, default="full_time")
    location = models.CharField(max_length=120, blank=True)
    is_remote = models.BooleanField(default=False)
    description = models.TextField()
    requirements = models.TextField(blank=True)
    skills = models.JSONField(default=list, blank=True)
    salary_min = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    salary_max = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    budget = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, help_text="For freelance projects")
    application_deadline = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending", db_index=True)
    fraud_score = models.PositiveSmallIntegerField(default=0)
    fraud_signals = models.JSONField(default=list, blank=True)
    views = models.PositiveIntegerField(default=0)


class JobApplication(TimeStampedModel):
    STATUS_CHOICES = [("submitted", "Submitted"), ("reviewed", "Reviewed"), ("shortlisted", "Shortlisted"), ("interview", "Interview"),
                      ("offered", "Offered"), ("hired", "Hired"), ("rejected", "Not selected"), ("withdrawn", "Withdrawn")]
    job = models.ForeignKey(JobListing, on_delete=models.CASCADE, related_name="applications")
    applicant = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="job_applications")
    cover_letter = models.TextField(blank=True)
    cv = models.FileField(upload_to="careers/applications/", blank=True)
    proposed_rate = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="submitted", db_index=True)
    employer_notes = models.TextField(blank=True)

    class Meta:
        unique_together = ("job", "applicant")


class SavedJob(TimeStampedModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="saved_jobs")
    job = models.ForeignKey(JobListing, on_delete=models.CASCADE)

    class Meta:
        unique_together = ("user", "job")


class JobAlert(TimeStampedModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="job_alerts")
    keywords = models.CharField(max_length=200, blank=True)
    job_type = models.CharField(max_length=15, blank=True)
    location = models.CharField(max_length=120, blank=True)
    is_active = models.BooleanField(default=True)
    last_sent_at = models.DateTimeField(null=True, blank=True)


class FreelanceService(TimeStampedModel):
    freelancer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="freelance_services")
    title = models.CharField(max_length=200)
    description = models.TextField()
    category = models.CharField(max_length=60)
    starting_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    delivery_days = models.PositiveSmallIntegerField(null=True, blank=True)
    portfolio_links = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=10, default="published", choices=[("published", "Published"), ("hidden", "Hidden"), ("removed", "Removed")])


class ClientInquiry(TimeStampedModel):
    service = models.ForeignKey(FreelanceService, on_delete=models.CASCADE, related_name="inquiries")
    client = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    message = models.TextField()
    budget = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=10, default="open", choices=[("open", "Open"), ("replied", "Replied"), ("closed", "Closed")])


class JobReport(TimeStampedModel):
    job = models.ForeignKey(JobListing, on_delete=models.CASCADE, related_name="reports")
    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    reason = models.CharField(max_length=20, choices=[("fee_requested", "Asked me to pay a fee"), ("fake", "Fake company"),
                                                       ("misleading", "Misleading"), ("inappropriate", "Inappropriate"), ("other", "Other")])
    details = models.TextField(blank=True)
    status = models.CharField(max_length=10, default="open", choices=[("open", "Open"), ("actioned", "Actioned"), ("dismissed", "Dismissed")])
