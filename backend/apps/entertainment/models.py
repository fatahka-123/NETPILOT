from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class ContentPartner(TimeStampedModel):
    TYPE_CHOICES = [("streaming", "Licensed streaming provider"), ("music", "Music service"), ("podcast", "Podcast platform"),
                    ("local", "Licensed local content provider"), ("sports", "Sports rights holder")]
    name = models.CharField(max_length=120)
    slug = models.SlugField(unique=True)
    partner_type = models.CharField(max_length=10, choices=TYPE_CHOICES)
    description = models.TextField(blank=True)
    website = models.URLField()
    logo = models.ImageField(upload_to="entertainment/partners/", blank=True)
    referral_url_template = models.CharField(max_length=255, blank=True, help_text="e.g. https://partner.example/join?ref={code}")
    license_reference = models.CharField(max_length=120, help_text="Agreement/licence reference proving authorisation")
    supports_subscription_status_api = models.BooleanField(default=False)
    bundle_product = models.ForeignKey("catalog.Product", on_delete=models.SET_NULL, null=True, blank=True)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.name


class ContentCategory(TimeStampedModel):
    name = models.CharField(max_length=80)
    slug = models.SlugField(unique=True)
    kind = models.CharField(max_length=10, choices=[("movies", "Movies"), ("tv", "TV shows"), ("music", "Music"), ("podcasts", "Podcasts"),
                                                    ("sports", "Sports"), ("local", "Local entertainment"), ("family", "Family")])
    sort_order = models.PositiveSmallIntegerField(default=100)


class CatalogItem(TimeStampedModel):
    """Discovery metadata only — content is played on the licensed partner's own service via deep link."""

    partner = models.ForeignKey(ContentPartner, on_delete=models.CASCADE, related_name="items")
    categories = models.ManyToManyField(ContentCategory, related_name="items")
    title = models.CharField(max_length=200)
    item_type = models.CharField(max_length=10, choices=[("movie", "Movie"), ("series", "Series"), ("album", "Album"), ("playlist", "Playlist"),
                                                         ("podcast", "Podcast"), ("event", "Live event"), ("channel", "Channel")])
    synopsis = models.TextField(blank=True)
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    duration_minutes = models.PositiveSmallIntegerField(null=True, blank=True)
    artwork_url = models.URLField(blank=True, help_text="Artwork provided by the partner under licence")
    deep_link = models.URLField()
    age_rating = models.CharField(max_length=10, blank=True)
    is_family_friendly = models.BooleanField(default=False)
    is_featured = models.BooleanField(default=False)
    tags = models.JSONField(default=list, blank=True)
    available_from = models.DateTimeField(null=True, blank=True)
    available_until = models.DateTimeField(null=True, blank=True)


class WatchlistEntry(TimeStampedModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="watchlist")
    item = models.ForeignKey(CatalogItem, on_delete=models.CASCADE)
    is_favorite = models.BooleanField(default=False)

    class Meta:
        unique_together = ("user", "item")


class PartnerAccountLink(TimeStampedModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="partner_links")
    partner = models.ForeignKey(ContentPartner, on_delete=models.CASCADE)
    status = models.CharField(max_length=15, default="unknown", choices=[("unknown", "Unknown (not supported)"), ("active", "Active"),
                                                                         ("inactive", "Inactive"), ("pending", "Pending")])
    last_checked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ("user", "partner")


class ReferralClick(models.Model):
    partner = models.ForeignKey(ContentPartner, on_delete=models.CASCADE, related_name="clicks")
    item = models.ForeignKey(CatalogItem, on_delete=models.SET_NULL, null=True, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    source = models.CharField(max_length=30, default="discovery")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)


class PromotionalPackage(TimeStampedModel):
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    partners = models.ManyToManyField(ContentPartner)
    bundle = models.ForeignKey("catalog.Bundle", on_delete=models.SET_NULL, null=True, blank=True)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    is_active = models.BooleanField(default=True)
