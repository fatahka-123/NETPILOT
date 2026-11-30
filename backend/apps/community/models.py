from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel

MOD_STATUS = [("pending", "Pending moderation"), ("published", "Published"), ("hidden", "Hidden"), ("removed", "Removed")]


class LocalBusiness(TimeStampedModel):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="local_businesses")
    name = models.CharField(max_length=150)
    slug = models.SlugField(unique=True)
    category = models.CharField(max_length=60)
    description = models.TextField(blank=True)
    phone = models.CharField(max_length=15, blank=True)
    address = models.CharField(max_length=200, blank=True)
    zone = models.ForeignKey("coverage.CoverageZone", on_delete=models.SET_NULL, null=True, blank=True)
    logo = models.ImageField(upload_to="community/businesses/", blank=True)
    is_verified = models.BooleanField(default=False)
    verified_at = models.DateTimeField(null=True, blank=True)
    subscription_tier = models.CharField(max_length=10, default="free", choices=[("free", "Free"), ("featured", "Featured"), ("premium", "Premium")])
    rating = models.FloatField(default=0)
    review_count = models.PositiveIntegerField(default=0)

    def __str__(self):
        return self.name


class Post(TimeStampedModel):
    KIND_CHOICES = [("announcement", "Local announcement"), ("news", "Community news"), ("notice", "Public notice"),
                    ("info", "Neighbourhood information"), ("discussion", "Discussion")]
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="community_posts")
    kind = models.CharField(max_length=15, choices=KIND_CHOICES, default="discussion")
    zone = models.ForeignKey("coverage.CoverageZone", on_delete=models.SET_NULL, null=True, blank=True)
    title = models.CharField(max_length=200)
    body = models.TextField()
    image = models.ImageField(upload_to="community/posts/", blank=True)
    status = models.CharField(max_length=10, choices=MOD_STATUS, default="published", db_index=True)
    is_pinned = models.BooleanField(default=False)
    is_official = models.BooleanField(default=False, help_text="Posted by NetPilot/moderators")


class CommunityListing(TimeStampedModel):
    KIND_CHOICES = [("sell", "For sale"), ("wanted", "Wanted"), ("product", "Local product"), ("service", "Local service"),
                    ("business_ad", "Business advertisement"), ("offer", "Community offer")]
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="community_listings")
    business = models.ForeignKey(LocalBusiness, on_delete=models.SET_NULL, null=True, blank=True)
    kind = models.CharField(max_length=12, choices=KIND_CHOICES)
    title = models.CharField(max_length=200)
    description = models.TextField()
    price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    images = models.JSONField(default=list, blank=True)
    zone = models.ForeignKey("coverage.CoverageZone", on_delete=models.SET_NULL, null=True, blank=True)
    contact_via_platform = models.BooleanField(default=True, help_text="Hide phone; buyers message through NetPilot")
    status = models.CharField(max_length=10, choices=MOD_STATUS, default="published", db_index=True)
    is_promoted = models.BooleanField(default=False)
    promoted_until = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)


class Event(TimeStampedModel):
    organiser = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="community_events")
    title = models.CharField(max_length=200)
    description = models.TextField()
    venue = models.CharField(max_length=200)
    zone = models.ForeignKey("coverage.CoverageZone", on_delete=models.SET_NULL, null=True, blank=True)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField(null=True, blank=True)
    capacity = models.PositiveIntegerField(null=True, blank=True)
    sponsor = models.CharField(max_length=150, blank=True)
    is_sponsored = models.BooleanField(default=False)
    status = models.CharField(max_length=10, choices=MOD_STATUS, default="published")


class EventRegistration(TimeStampedModel):
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="registrations")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    attendees = models.PositiveSmallIntegerField(default=1)

    class Meta:
        unique_together = ("event", "user")


class Poll(TimeStampedModel):
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    question = models.CharField(max_length=255)
    zone = models.ForeignKey("coverage.CoverageZone", on_delete=models.SET_NULL, null=True, blank=True)
    closes_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=MOD_STATUS, default="published")


class PollOption(models.Model):
    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="options")
    text = models.CharField(max_length=150)


class PollVote(models.Model):
    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="votes")
    option = models.ForeignKey(PollOption, on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)

    class Meta:
        unique_together = ("poll", "user")


class Comment(TimeStampedModel):
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    post = models.ForeignKey(Post, on_delete=models.CASCADE, null=True, blank=True, related_name="comments")
    listing = models.ForeignKey(CommunityListing, on_delete=models.CASCADE, null=True, blank=True, related_name="comments")
    event = models.ForeignKey(Event, on_delete=models.CASCADE, null=True, blank=True, related_name="comments")
    body = models.TextField()
    status = models.CharField(max_length=10, choices=MOD_STATUS, default="published")


class BusinessReview(TimeStampedModel):
    business = models.ForeignKey(LocalBusiness, on_delete=models.CASCADE, related_name="reviews")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    rating = models.PositiveSmallIntegerField()
    body = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=MOD_STATUS, default="published")

    class Meta:
        unique_together = ("business", "author")


class CommunityFeedback(TimeStampedModel):
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    topic = models.CharField(max_length=100)
    body = models.TextField()
    zone = models.ForeignKey("coverage.CoverageZone", on_delete=models.SET_NULL, null=True, blank=True)


class ContentFlag(TimeStampedModel):
    """User reports for any community content."""

    STATUS_CHOICES = [("open", "Open"), ("actioned", "Actioned"), ("dismissed", "Dismissed")]
    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    content_type = models.CharField(max_length=20, choices=[("post", "Post"), ("listing", "Listing"), ("event", "Event"),
                                                            ("comment", "Comment"), ("review", "Review"), ("poll", "Poll")])
    object_id = models.PositiveIntegerField()
    reason = models.CharField(max_length=20, choices=[("spam", "Spam"), ("fraud", "Fraud / scam"), ("abuse", "Abusive"),
                                                       ("inappropriate", "Inappropriate"), ("privacy", "Privacy violation"), ("other", "Other")])
    details = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="open")
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
