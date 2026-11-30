from rest_framework import serializers

from apps.core.api import model_serializer

from .models import (ClientInquiry, Employer, FreelanceService, JobAlert, JobApplication, JobListing, JobReport, SavedJob,
                     SeekerProfile)

SeekerProfileSerializer = model_serializer(SeekerProfile, read_only=("user",))
EmployerSerializer = model_serializer(Employer, read_only=("user", "slug", "status", "verified_at"))
SavedJobSerializer = model_serializer(SavedJob, read_only=("user",))
JobAlertSerializer = model_serializer(JobAlert, read_only=("user", "last_sent_at"))
FreelanceServiceSerializer = model_serializer(FreelanceService, read_only=("freelancer", "status"))
ClientInquirySerializer = model_serializer(ClientInquiry, read_only=("client", "status"))
JobReportSerializer = model_serializer(JobReport, read_only=("reporter", "status"))


class JobListingSerializer(serializers.ModelSerializer):
    employer_name = serializers.CharField(source="employer.company_name", read_only=True)
    employer_verified = serializers.SerializerMethodField()
    application_count = serializers.IntegerField(source="applications.count", read_only=True)

    class Meta:
        model = JobListing
        fields = "__all__"
        read_only_fields = ["employer", "status", "fraud_score", "fraud_signals", "views", "public_id", "is_demo"]

    def get_employer_verified(self, obj):
        return obj.employer.status == "verified"


class JobApplicationSerializer(serializers.ModelSerializer):
    job_title = serializers.CharField(source="job.title", read_only=True)
    applicant_name = serializers.CharField(source="applicant.get_full_name", read_only=True)

    class Meta:
        model = JobApplication
        fields = "__all__"
        read_only_fields = ["applicant", "status", "employer_notes", "public_id", "is_demo"]
