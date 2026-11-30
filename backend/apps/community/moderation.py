"""Anti-spam and auto-moderation for community content."""
import re
from datetime import timedelta

from django.utils import timezone
from rest_framework.exceptions import Throttled, ValidationError

BLOCKED = re.compile(r"(send money first|guaranteed returns|double your money|fuliza loan offer|whatsapp me for job fee)", re.I)
URL = re.compile(r"https?://", re.I)
AUTO_HIDE_FLAGS = 3


def check_content(user, text, model, daily_limit=10):
    since = timezone.now() - timedelta(days=1)
    author_field = "organiser" if model.__name__ == "Event" else "author"
    if model.objects.filter(**{author_field: user, "created_at__gte": since}).count() >= daily_limit:
        raise Throttled(detail="Daily posting limit reached. Try again tomorrow.")
    if BLOCKED.search(text or ""):
        raise ValidationError("This content looks like a scam and can't be posted.")
    account_age = timezone.now() - user.date_joined
    if len(URL.findall(text or "")) > 2 or (URL.search(text or "") and account_age < timedelta(days=3)):
        return "pending"  # needs moderator approval
    return "published"


def apply_flag(flag):
    from django.apps import apps

    model = {"post": "community.Post", "listing": "community.CommunityListing", "event": "community.Event",
             "comment": "community.Comment", "review": "community.BusinessReview", "poll": "community.Poll"}[flag.content_type]
    from .models import ContentFlag

    if ContentFlag.objects.filter(content_type=flag.content_type, object_id=flag.object_id, status="open").count() >= AUTO_HIDE_FLAGS or \
            flag.reason == "fraud":
        apps.get_model(model).objects.filter(pk=flag.object_id).update(status="hidden")
