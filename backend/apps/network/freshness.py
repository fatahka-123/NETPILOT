"""How long each kind of device may stay quiet before "online" can't be trusted any more.

Each kind is checked on its own schedule (routers and dishes every minute, access points every 2 minutes, OLTs and
SNMP devices every 5 minutes, TR-069 routers whenever they check in). If NetPilot has heard nothing for several of
those rounds, the last "online" is old news: the device, its site agent, or NetPilot's own checks may have stopped.
"""
from django.utils import timezone

QUIET_AFTER = {  # seconds
    "router": 10 * 60, "starlink": 10 * 60, "access_point": 15 * 60, "olt": 20 * 60, "controller": 30 * 60,
    "wireless_link": 20 * 60, "switch": 20 * 60, "ups": 20 * 60, "tr069": 30 * 60,
    "onu": 6 * 3600,  # fibre boxes are only re-read when someone checks them or the OLT reports a change
}


def _span(s):
    s = int(s)
    if s < 3600:
        return f"{s // 60} min"
    if s < 86400:
        return f"{s // 3600} h"
    return f"{s // 86400} days" if s >= 2 * 86400 else "1 day"


def quiet_for(kind, last_seen, now=None):
    """Seconds since the device was last heard from, if that's longer than allowed for its kind; else None."""
    limit = QUIET_AFTER.get(kind)
    if not limit or not last_seen:
        return None
    gap = ((now or timezone.now()) - last_seen).total_seconds()
    return gap if gap > limit else None


def quiet_text(kind, last_seen, now=None):
    gap = quiet_for(kind, last_seen, now)
    return f"No report for {_span(gap)} — status may be out of date" if gap else ""


def live_status(kind, status, last_seen, now=None):
    """The saved status, except "online" turns into "unknown" once the device has gone quiet."""
    return "unknown" if status in ("online", "active", "degraded") and quiet_for(kind, last_seen, now) else status
