from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class CoverageZone(TimeStampedModel):
    STATUS_CHOICES = [("live", "Live"), ("limited", "Limited capacity"), ("planned", "Planned"), ("survey", "Under survey")]
    name = models.CharField(max_length=120)
    slug = models.SlugField(unique=True)
    county = models.CharField(max_length=80, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="live")
    polygon = models.JSONField(null=True, blank=True, help_text="GeoJSON Polygon coordinates [[lng, lat], ...]")
    center_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    center_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    radius_km = models.FloatField(default=2.0, help_text="Used when no polygon is drawn")
    capacity_subscribers = models.PositiveIntegerField(null=True, blank=True)
    expected_launch = models.DateField(null=True, blank=True)
    public_description = models.CharField(max_length=255, blank=True)

    def __str__(self):
        return self.name


class ServiceDemandRequest(TimeStampedModel):
    """Interest registered from unavailable locations / community expansion requests (§18.A, §23.19)."""

    STATUS_CHOICES = [("registered", "Registered"), ("under_review", "Under review"), ("planned", "Planned"),
                      ("in_progress", "Build in progress"), ("available", "Now available"), ("declined", "Not planned")]
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=15)
    email = models.EmailField(blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    address = models.CharField(max_length=255)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    zone = models.ForeignKey(CoverageZone, on_delete=models.SET_NULL, null=True, blank=True, related_name="demand_requests")
    nearest_zone = models.ForeignKey(CoverageZone, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    distance_km = models.FloatField(null=True, blank=True)
    is_community_request = models.BooleanField(default=False)
    households_represented = models.PositiveIntegerField(default=1)
    service_interest = models.CharField(max_length=20, default="residential")
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default="registered")
    project = models.ForeignKey("InfrastructureProject", on_delete=models.SET_NULL, null=True, blank=True, related_name="demand")
    consent_to_contact = models.BooleanField(default=True)


class Lead(TimeStampedModel):
    STAGE_CHOICES = [("new", "New"), ("contacted", "Contacted"), ("survey", "Site survey"), ("quoted", "Quoted"),
                     ("won", "Won"), ("lost", "Lost")]
    SOURCE_CHOICES = [("website", "Website"), ("coverage_check", "Coverage checker"), ("referral", "Referral"),
                      ("partner", "Partner"), ("walk_in", "Walk-in"), ("field", "Field sales"), ("phone", "Phone")]
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=15)
    email = models.EmailField(blank=True)
    business_name = models.CharField(max_length=150, blank=True)
    interest = models.CharField(max_length=30, default="residential")
    address = models.CharField(max_length=255, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    zone = models.ForeignKey(CoverageZone, on_delete=models.SET_NULL, null=True, blank=True)
    source = models.CharField(max_length=15, choices=SOURCE_CHOICES, default="website")
    stage = models.CharField(max_length=10, choices=STAGE_CHOICES, default="new", db_index=True)
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="leads")
    partner = models.ForeignKey("partners.Partner", on_delete=models.SET_NULL, null=True, blank=True)
    appointment_at = models.DateTimeField(null=True, blank=True)
    converted_customer = models.ForeignKey("customers.Customer", on_delete=models.SET_NULL, null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    notes = models.TextField(blank=True)
    lost_reason = models.CharField(max_length=255, blank=True)


class SiteSurvey(TimeStampedModel):
    lead = models.ForeignKey(Lead, on_delete=models.SET_NULL, null=True, blank=True, related_name="surveys")
    installation = models.ForeignKey("support.InstallationRequest", on_delete=models.SET_NULL, null=True, blank=True)
    surveyor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    line_of_sight = models.BooleanField(null=True)
    signal_dbm = models.FloatField(null=True, blank=True)
    nearest_access_point = models.ForeignKey("network.AccessPoint", on_delete=models.SET_NULL, null=True, blank=True)
    feasible = models.BooleanField(null=True)
    recommended_equipment = models.CharField(max_length=255, blank=True)
    estimated_cost = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    findings = models.TextField(blank=True)
    photos = models.ManyToManyField("core.Attachment", blank=True)


class InfrastructureProject(TimeStampedModel):
    STATUS_CHOICES = [("proposed", "Proposed"), ("approved", "Approved"), ("in_progress", "In progress"),
                      ("completed", "Completed"), ("on_hold", "On hold")]
    name = models.CharField(max_length=150)
    zone = models.ForeignKey(CoverageZone, on_delete=models.SET_NULL, null=True, blank=True)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="proposed")
    estimated_cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    estimated_customers = models.PositiveIntegerField(default=0)
    priority_score = models.FloatField(default=0)
    target_date = models.DateField(null=True, blank=True)
    proposed_route = models.JSONField(null=True, blank=True, help_text="GeoJSON LineString for backhaul / distribution route")
    capacity_mbps = models.PositiveIntegerField(null=True, blank=True)
    is_public = models.BooleanField(default=False, help_text="Show progress to communities")
    public_progress_note = models.CharField(max_length=255, blank=True)


class InventoryItem(TimeStampedModel):
    STATUS_CHOICES = [("in_stock", "In stock"), ("allocated", "Allocated"), ("deployed", "Deployed"), ("faulty", "Faulty"),
                      ("retired", "Retired")]
    sku = models.CharField(max_length=60)
    name = models.CharField(max_length=150)
    category = models.CharField(max_length=40, help_text="router, cpe, ap, cable, starlink, mast, ups, camera…")
    serial_number = models.CharField(max_length=80, blank=True, db_index=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="in_stock")
    quantity = models.PositiveIntegerField(default=1)
    unit_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    location = models.CharField(max_length=120, blank=True)
    allocated_to_work_order = models.ForeignKey("support.WorkOrder", on_delete=models.SET_NULL, null=True, blank=True)
    allocated_to_project = models.ForeignKey(InfrastructureProject, on_delete=models.SET_NULL, null=True, blank=True)
    supplier = models.ForeignKey("payments.Supplier", on_delete=models.SET_NULL, null=True, blank=True)
