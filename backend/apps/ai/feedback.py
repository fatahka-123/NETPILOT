"""Customer feedback intelligence: themes and dissatisfaction signals from tickets and ratings."""
import re
from collections import Counter
from datetime import timedelta

from django.db.models import Avg, Count
from django.utils import timezone

NEGATIVE = {"slow", "down", "poor", "bad", "terrible", "worst", "disconnect", "disconnecting", "unreliable", "expensive",
            "rude", "delay", "waiting", "angry", "frustrated", "refund", "cancel", "useless", "drops", "dropping", "never"}
POSITIVE = {"good", "great", "fast", "thanks", "thank", "excellent", "happy", "resolved", "quick", "helpful", "asante"}
THEMES = {
    "speed": {"slow", "speed", "buffering", "lag", "polepole"},
    "outages": {"down", "offline", "outage", "disconnect", "disconnecting", "drops", "dropping", "no", "internet"},
    "billing": {"charged", "payment", "mpesa", "bill", "refund", "expensive", "price", "deducted"},
    "installation": {"install", "installation", "technician", "visit", "appointment"},
    "wifi": {"wifi", "router", "signal", "range", "password"},
    "support": {"rude", "waiting", "response", "agent", "call"},
}


def sentiment(text):
    words = set(re.findall(r"[a-z]+", (text or "").lower()))
    s = len(words & POSITIVE) - len(words & NEGATIVE)
    return "positive" if s > 0 else "negative" if s < 0 else "neutral"


def feedback_insights(days=30):
    from apps.support.models import Ticket

    since = timezone.now() - timedelta(days=days)
    tickets = Ticket.objects.filter(created_at__gte=since)
    theme_counts, sentiments = Counter(), Counter()
    for t in tickets.only("subject", "description", "satisfaction_comment", "sentiment"):
        text = f"{t.subject} {t.description} {t.satisfaction_comment}"
        words = set(re.findall(r"[a-z]+", text.lower()))
        for theme, kw in THEMES.items():
            if words & kw:
                theme_counts[theme] += 1
        s = t.sentiment or sentiment(text)
        sentiments[s] += 1
        if not t.sentiment:
            Ticket.objects.filter(pk=t.pk).update(sentiment=s)
    low = tickets.filter(satisfaction_rating__lte=2)
    return {"period_days": days, "tickets": tickets.count(), "themes": theme_counts.most_common(),
            "sentiment": dict(sentiments), "avg_csat": tickets.exclude(satisfaction_rating=None).aggregate(a=Avg("satisfaction_rating"))["a"],
            "low_rated_categories": list(low.values("category").annotate(n=Count("id")).order_by("-n")),
            "method": "Keyword theme matching and lexicon sentiment (English/Kiswahili keywords)."}
