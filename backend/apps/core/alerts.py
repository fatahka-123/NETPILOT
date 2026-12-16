"""Phone alerts to the owner (ntfy app, the same topic the outage watchdog uses). Sent in the background so a slow
alert service never slows down a sign-in. Nothing is sent when NETPILOT_ALERT_TOPIC isn't set."""
import logging
import threading

import requests
from django.conf import settings

logger = logging.getLogger(__name__)


def _send(topic, title, message, priority, tags):
    try:
        requests.post(f"{settings.ALERT_URL.rstrip('/')}/{topic}", data=message.encode(), timeout=8,
                      headers={"Title": title.encode("ascii", "ignore").decode(), "Priority": priority, "Tags": tags})
    except requests.RequestException as exc:
        logger.warning("owner alert not sent (%s): %s", title, exc)


def notify_owner(title, message, priority="high", tags="warning", wait=False):
    topic = getattr(settings, "ALERT_TOPIC", "")
    if not topic:
        return False
    if wait:
        _send(topic, title, message, priority, tags)
    else:
        threading.Thread(target=_send, args=(topic, title, message, priority, tags), daemon=True).start()
    return True
