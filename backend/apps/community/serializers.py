from rest_framework import serializers

from apps.core.api import model_serializer

from .models import (BusinessReview, Comment, CommunityFeedback, CommunityListing, ContentFlag, Event, EventRegistration,
                     LocalBusiness, Poll, PollOption, Post)


class AuthorMixin(serializers.Serializer):
    author_display = serializers.SerializerMethodField()

    def get_author_display(self, obj):
        # Privacy: first name + initial only.
        u = getattr(obj, "author", None) or getattr(obj, "organiser", None) or getattr(obj, "owner", None)
        return f"{u.first_name} {u.last_name[:1]}." if u and u.first_name else "Neighbour"


def _ser(model, ro=()):
    base = model_serializer(model, read_only=("author", "status") + tuple(ro))
    return type(f"{model.__name__}Ser", (AuthorMixin, base), {})


PostSerializer = _ser(Post, ("is_pinned", "is_official"))
CommunityListingSerializer = _ser(CommunityListing, ("is_promoted", "promoted_until"))
CommentSerializer = _ser(Comment)
BusinessReviewSerializer = _ser(BusinessReview)
EventSerializer = type("EventSer", (AuthorMixin, model_serializer(Event, read_only=("organiser", "status", "is_sponsored"))), {})
LocalBusinessSerializer = type("LBSer", (AuthorMixin, model_serializer(LocalBusiness, read_only=("owner", "slug", "is_verified", "verified_at",
                                                                                                   "rating", "review_count"))), {})
EventRegistrationSerializer = model_serializer(EventRegistration, read_only=("user",))
CommunityFeedbackSerializer = model_serializer(CommunityFeedback, read_only=("author",))
ContentFlagSerializer = model_serializer(ContentFlag, read_only=("reporter", "status", "handled_by"))
PollOptionSerializer = model_serializer(PollOption, read_only=("poll",))


class PollSerializer(AuthorMixin, serializers.ModelSerializer):
    options = PollOptionSerializer(many=True, read_only=True)
    option_texts = serializers.ListField(child=serializers.CharField(max_length=150), write_only=True, min_length=2, max_length=8)
    results = serializers.SerializerMethodField()

    class Meta:
        model = Poll
        fields = "__all__"
        read_only_fields = ["author", "status", "public_id", "is_demo"]

    def get_results(self, obj):
        from django.db.models import Count

        return {r["option"]: r["n"] for r in obj.votes.values("option").annotate(n=Count("id"))}

    def create(self, data):
        texts = data.pop("option_texts")
        poll = Poll.objects.create(**data)
        for t in texts:
            PollOption.objects.create(poll=poll, text=t)
        return poll
