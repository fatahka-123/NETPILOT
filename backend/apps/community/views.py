import secrets

from django.db.models import Avg, Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.text import slugify
from rest_framework import decorators, response
from rest_framework.exceptions import ValidationError

from apps.core.api import NetPilotViewSet
from apps.core.audit import audit
from apps.core.numbers import to_int

from .models import (
    BusinessReview,
    Comment,
    CommunityFeedback,
    CommunityListing,
    ContentFlag,
    Event,
    EventRegistration,
    LocalBusiness,
    Poll,
    PollOption,
    PollVote,
    Post,
)
from .moderation import apply_flag, check_content
from .serializers import (
    BusinessReviewSerializer,
    CommentSerializer,
    CommunityFeedbackSerializer,
    CommunityListingSerializer,
    ContentFlagSerializer,
    EventRegistrationSerializer,
    EventSerializer,
    LocalBusinessSerializer,
    PollSerializer,
    PostSerializer,
)


class CommunityViewSet(NetPilotViewSet):
    """Readable by everyone (published only); signed-in users post; authors edit their own; moderators everything."""

    module = "community"
    view_code = "community.moderate"
    manage_code = "community.moderate"
    author_field = "author"
    public_actions = {"list", "retrieve"}
    daily_limit = 10

    def get_queryset(self):
        u = self.request.user
        qs = self.queryset.all()
        params = self.request.query_params
        if u.is_authenticated and params.get("mine"):
            return qs.filter(**{self.author_field: u})
        if not (u.is_authenticated and u.has_code("community.moderate")):
            q = Q(status="published") if any(f.name == "status" for f in self.queryset.model._meta.fields) else Q()
            if u.is_authenticated:
                q |= Q(**{self.author_field: u})
            qs = qs.filter(q)
        zone = params.get("zone")
        if zone and any(f.name == "zone" for f in self.queryset.model._meta.fields):
            qs = qs.filter(zone=zone)
        kind = params.get("kind")
        if kind and any(f.name == "kind" for f in self.queryset.model._meta.fields):
            qs = qs.filter(kind=kind)
        return qs

    def is_allowed(self, action, user):
        if action in ("list", "retrieve"):
            return True
        return user.is_authenticated

    def is_allowed_object(self, action, user, obj):
        if action in ("list", "retrieve"):
            return True
        if user.has_code("community.moderate"):
            return True
        if action in ("update", "partial_update", "destroy"):
            return getattr(obj, f"{self.author_field}_id") == user.pk
        return True

    def perform_create(self, serializer):
        text = " ".join(str(serializer.validated_data.get(f, "")) for f in ("title", "body", "description", "question"))
        status = check_content(self.request.user, text, self.queryset.model, self.daily_limit) \
            if not self.request.user.has_code("community.moderate") else "published"
        extra = {self.author_field: self.request.user}
        if "status" in [f.name for f in self.queryset.model._meta.fields]:
            extra["status"] = status
        serializer.save(**extra)

    def perform_destroy(self, instance):
        instance.status = "removed"
        instance.save(update_fields=["status"])
        audit("community.removed", target=instance)

    @decorators.action(detail=True, methods=["post"])
    def moderate(self, request, pk=None):
        self.require("community.moderate")
        obj = self.get_object()
        obj.status = request.data.get("status", "published")
        obj.save(update_fields=["status"])
        audit("community.moderated", target=obj, metadata={"status": obj.status})
        return response.Response({"status": obj.status})


class PostViewSet(CommunityViewSet):
    queryset = Post.objects.select_related("author", "zone").annotate(comment_count=Count("comments"))
    serializer_class = PostSerializer
    filterset_fields = ["kind", "zone", "is_official"]
    search_fields = ["title", "body"]
    ordering = ["-is_pinned", "-created_at"]

    def perform_create(self, serializer):
        kind = serializer.validated_data.get("kind", "discussion")
        if kind in ("announcement", "notice") and not self.request.user.has_code("community.moderate"):
            serializer.validated_data["kind"] = "discussion"
        super().perform_create(serializer)
        if self.request.user.has_code("community.moderate"):
            serializer.instance.is_official = True
            serializer.instance.save(update_fields=["is_official"])


class CommunityListingViewSet(CommunityViewSet):
    queryset = CommunityListing.objects.select_related("author", "business")
    serializer_class = CommunityListingSerializer
    filterset_fields = ["kind", "zone", "business", "is_promoted"]
    search_fields = ["title", "description"]
    daily_limit = 5

    def get_queryset(self):
        return super().get_queryset().filter(Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()))

    @decorators.action(detail=True, methods=["post"])
    def contact(self, request, pk=None):
        """Message the seller through the platform (phone numbers stay private)."""
        l = self.get_object()
        body = request.data.get("message", "")[:1000]
        if not body:
            raise ValidationError({"message": "Required."})
        from apps.notifications.services import notify

        notify(l.author, "generic", {"title": f"Message about '{l.title}'",
                                     "body": f"{request.user.first_name}: {body} (reply: {request.user.email})"}, channels=["in_app", "email"])
        return response.Response({"sent": True})


class EventViewSet(CommunityViewSet):
    queryset = Event.objects.select_related("organiser").annotate(registered=Count("registrations"))
    serializer_class = EventSerializer
    author_field = "organiser"
    filterset_fields = ["zone", "is_sponsored"]
    daily_limit = 3

    @decorators.action(detail=True, methods=["post"])
    def register(self, request, pk=None):
        e = self.get_object()
        n = to_int(request.data.get("attendees"), 1)
        total = sum(e.registrations.values_list("attendees", flat=True))
        if e.capacity and total + n > e.capacity:
            raise ValidationError("Event is full.")
        reg, _ = EventRegistration.objects.update_or_create(event=e, user=request.user, defaults={"attendees": n})
        return response.Response(EventRegistrationSerializer(reg).data, status=201)

    @decorators.action(detail=True, methods=["post"])
    def unregister(self, request, pk=None):
        EventRegistration.objects.filter(event=self.get_object(), user=request.user).delete()
        return response.Response(status=204)


class PollViewSet(CommunityViewSet):
    queryset = Poll.objects.prefetch_related("options")
    serializer_class = PollSerializer
    daily_limit = 2

    @decorators.action(detail=True, methods=["post"])
    def vote(self, request, pk=None):
        p = self.get_object()
        if p.closes_at and p.closes_at < timezone.now():
            raise ValidationError("Poll closed.")
        opt = get_object_or_404(PollOption, pk=request.data.get("option"), poll=p)
        PollVote.objects.update_or_create(poll=p, user=request.user, defaults={"option": opt})
        return response.Response(PollSerializer(p).data)


class CommentViewSet(CommunityViewSet):
    queryset = Comment.objects.select_related("author")
    serializer_class = CommentSerializer
    filterset_fields = ["post", "listing", "event"]
    daily_limit = 50


class LocalBusinessViewSet(CommunityViewSet):
    queryset = LocalBusiness.objects.select_related("owner", "zone")
    serializer_class = LocalBusinessSerializer
    author_field = "owner"
    filterset_fields = ["category", "zone", "is_verified", "subscription_tier"]
    search_fields = ["name", "category", "description"]
    daily_limit = 2
    lookup_field = "pk"

    def get_queryset(self):
        u = self.request.user
        qs = LocalBusiness.objects.select_related("owner", "zone")
        if u.is_authenticated and self.request.query_params.get("mine"):
            return qs.filter(owner=u)
        return qs  # business directory is public; unverified ones are labelled

    def perform_create(self, serializer):
        slug = slugify(serializer.validated_data["name"])[:200] or secrets.token_hex(3)
        if LocalBusiness.objects.filter(slug=slug).exists():
            slug = f"{slug}-{secrets.token_hex(2)}"
        serializer.save(owner=self.request.user, slug=slug)

    def perform_destroy(self, instance):
        instance.delete()

    @decorators.action(detail=True, methods=["post"])
    def verify(self, request, pk=None):
        self.require("community.moderate")
        b = self.get_object()
        b.is_verified, b.verified_at = True, timezone.now()
        b.save(update_fields=["is_verified", "verified_at"])
        audit("community.business_verified", target=b)
        return response.Response(LocalBusinessSerializer(b).data)


class BusinessReviewViewSet(CommunityViewSet):
    queryset = BusinessReview.objects.select_related("author", "business")
    serializer_class = BusinessReviewSerializer
    filterset_fields = ["business"]

    def perform_create(self, serializer):
        if not 1 <= serializer.validated_data["rating"] <= 5:
            raise ValidationError({"rating": "1–5"})
        if serializer.validated_data["business"].owner_id == self.request.user.pk:
            raise ValidationError("You can't review your own business.")
        super().perform_create(serializer)
        b = serializer.instance.business
        agg = b.reviews.filter(status="published").aggregate(a=Avg("rating"), n=Count("id"))
        b.rating, b.review_count = round(agg["a"] or 0, 2), agg["n"]
        b.save(update_fields=["rating", "review_count"])


class CommunityFeedbackViewSet(NetPilotViewSet):
    queryset = CommunityFeedback.objects.all()
    serializer_class = CommunityFeedbackSerializer
    module = "community"
    view_code = "community.moderate"
    owner_field = "author"
    owner_create = True

    def set_owner(self, serializer):
        return {"author": self.request.user}


class ContentFlagViewSet(NetPilotViewSet):
    queryset = ContentFlag.objects.all()
    serializer_class = ContentFlagSerializer
    module = "community"
    view_code = "community.moderate"
    manage_code = "community.moderate"
    owner_field = "reporter"
    owner_create = True
    filterset_fields = ["status", "content_type", "reason"]

    def set_owner(self, serializer):
        return {"reporter": self.request.user}

    def perform_create(self, serializer):
        flag = serializer.save(reporter=self.request.user)
        apply_flag(flag)

    @decorators.action(detail=True, methods=["post"])
    def handle(self, request, pk=None):
        self.require("community.moderate")
        f = self.get_object()
        f.status, f.handled_by = request.data.get("status", "actioned"), request.user
        f.save()
        if f.status == "actioned":
            from django.apps import apps

            model = {"post": "community.Post", "listing": "community.CommunityListing", "event": "community.Event",
                     "comment": "community.Comment", "review": "community.BusinessReview", "poll": "community.Poll"}[f.content_type]
            apps.get_model(model).objects.filter(pk=f.object_id).update(status="removed")
        return response.Response(ContentFlagSerializer(f).data)
