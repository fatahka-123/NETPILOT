"""Network care: outage messages that wait out short blips, planned-maintenance warnings, IP address conflicts,
PPPoE reconnects and the weekly network summary.

Nothing here changes a router. Customer messages go only for real outages (still down after the hold time) and for
planned work, by WhatsApp + app; anyone allowed can press Hold to stop them for one incident.
"""
import logging
import re
from collections import defaultdict
from datetime import timedelta

from django.utils import timezone

from apps.core.audit import audit

logger = logging.getLogger(__name__)
OPEN = ("investigating", "identified", "monitoring")


def _cfg():
    from apps.ops.device_care import settings_get

    return settings_get()


# ------------------------------------------------------------------------------------------------ 1. outage messages
def audience(incident):
    """How many different customers an incident's messages would reach."""
    from .monitoring import affected_subscriptions

    subs = affected_subscriptions(routers=list(incident.affected_routers.all()), nodes=list(incident.affected_nodes.all()),
                                  zones=list(incident.affected_zones.all()))
    return subs.values("customer_id").distinct().count()


def schedule_outage_messages(incident, now=None):
    """An outage NetPilot noticed by itself: wait the hold time before telling customers (a 2-minute blip shouldn't
    send everyone a WhatsApp), and tell the owner now how many customers will be told and when."""
    from apps.core.alerts import notify_owner

    from .monitoring import notify_incident

    now, hold = now or timezone.now(), int(_cfg()["outage_hold_minutes"])
    if hold <= 0:
        return notify_incident(incident, "service_interruption")
    incident.notify_at = now + timedelta(minutes=hold)
    incident.save(update_fields=["notify_at"])
    n = audience(incident)
    notify_owner(f"Outage: {incident.title}",
                 f"{n} customer{'' if n == 1 else 's'} will get a WhatsApp at {timezone.localtime(incident.notify_at):%H:%M} "
                 f"unless it's back first. To stop the messages: Network → Incidents → Hold.", priority="high", tags="warning")
    return 0


def send_due_outage_messages(now=None):
    """Every minute: outages still going on after the hold time get their customer messages."""
    from .models import NetworkIncident
    from .monitoring import notify_incident

    now = now or timezone.now()
    sent = 0
    for inc in NetworkIncident.objects.filter(status__in=OPEN, is_planned=False, customers_notified_at__isnull=True,
                                              messages_held=False, notify_at__isnull=False, notify_at__lte=now):
        try:
            sent += notify_incident(inc, "service_interruption")
        except Exception:  # noqa: BLE001 — one incident failing mustn't stop the rest
            logger.exception("outage messages for %s failed", inc.reference)
    return sent


def hold(incident, held, by):
    incident.messages_held = bool(held)
    incident.save(update_fields=["messages_held"])
    audit("network.incident_hold" if held else "network.incident_release", category="network", target=incident, actor=by)
    return incident


# ------------------------------------------------------------------------------------------------ 2. planned work
def prewarn_planned(now=None):
    """Planned maintenance starting within 24 hours: warn the affected customers once (WhatsApp + app)."""
    from .models import NetworkIncident
    from .monitoring import notify_incident

    now = now or timezone.now()
    if not _cfg()["planned_warn"]:
        return 0
    sent = 0
    for inc in NetworkIncident.objects.filter(is_planned=True, prewarned_at__isnull=True, messages_held=False,
                                              started_at__gt=now, started_at__lte=now + timedelta(hours=24)).exclude(status="resolved"):
        try:
            sent += notify_incident(inc, "maintenance_scheduled",
                                    extra={"when": timezone.localtime(inc.started_at).strftime("%a %d %b, %H:%M")})
        except Exception:  # noqa: BLE001
            logger.exception("maintenance warning for %s failed", inc.reference)
    return sent


def calendar(days=60):
    """Planned work from a week ago to ``days`` ahead, by day."""
    from .models import NetworkIncident

    now = timezone.now()
    rows = []
    for inc in (NetworkIncident.objects.filter(is_planned=True, started_at__gte=now - timedelta(days=7), started_at__lte=now + timedelta(days=days))
                .prefetch_related("affected_routers", "affected_nodes", "affected_zones").order_by("started_at")):
        where = [r.name for r in inc.affected_routers.all()] + [n.name for n in inc.affected_nodes.all()] + [z.name for z in inc.affected_zones.all()]
        rows.append({"id": inc.pk, "reference": inc.reference, "title": inc.title, "starts": inc.started_at, "ends": inc.expected_resolution_at,
                     "day": timezone.localtime(inc.started_at).date(), "status": inc.status, "where": where, "customers": audience(inc),
                     "warned_at": inc.prewarned_at, "held": inc.messages_held, "past": inc.started_at < now,
                     "warn_at": inc.started_at - timedelta(hours=24)})
    return {"rows": rows, "upcoming": sum(1 for r in rows if not r["past"])}


# ------------------------------------------------------------------------------------------------ 3. IP conflicts
def ip_conflicts(router):
    """The same IP address used by more than one device on this router (ARP table, DHCP leases, router addresses)."""
    from . import mikrotik

    seen = defaultdict(dict)  # ip -> mac -> details
    problems = []
    try:
        arp = mikrotik.call(router, "read_path", "ip/arp") or []
        leases = mikrotik.call(router, "read_path", "ip/dhcp-server/lease") or []
        addrs = mikrotik.call(router, "read_path", "ip/address") or []
    except Exception as exc:  # noqa: BLE001 — offline router, agent still answering…
        return {"error": str(exc)[:300], "rows": [], "checked": 0}
    for a in arp:
        ip, mac = a.get("address"), (a.get("mac-address") or "").upper()
        if ip and mac:
            seen[ip].setdefault(mac, {"mac": mac, "seen_in": [], "name": "", "port": a.get("interface", "")})["seen_in"].append("in use now")
    for le in leases:
        ip = le.get("address") or le.get("active-address")
        for mac in {(le.get("mac-address") or "").upper(), (le.get("active-mac-address") or "").upper()} - {""}:
            if ip:
                d = seen[ip].setdefault(mac, {"mac": mac, "seen_in": [], "name": "", "port": ""})
                d["seen_in"].append("fixed (static) lease" if str(le.get("dynamic", "")).lower() in ("false", "no") else "handed out")
                d["name"] = d["name"] or le.get("host-name", "") or le.get("comment", "")
    for ip, macs in seen.items():
        if len(macs) > 1:
            problems.append({"ip": ip, "kind": "Two devices, one address", "devices": list(macs.values()),
                             "fix": "Give one of them a different address (or remove the old fixed lease)."})
    mine = defaultdict(list)
    for a in addrs:
        ip = (a.get("address") or "").split("/")[0]
        if ip:
            mine[ip].append(a.get("interface", ""))
    for ip, ports in mine.items():
        if len(ports) > 1:
            problems.append({"ip": ip, "kind": "Router has this address twice", "devices": [{"mac": "", "seen_in": ["router address"], "name": p, "port": p} for p in ports],
                             "fix": "Remove the address from one of the ports (IP → Addresses)."})
        others = [m for m in seen.get(ip, {}).values()]
        if others:
            problems.append({"ip": ip, "kind": "A device is using the router's own address", "devices": others,
                             "fix": "That device has a wrong fixed address — change it, or its lease."})
    return {"rows": sorted(problems, key=lambda p: [int(x) if x.isdigit() else 0 for x in p["ip"].split(".")]),
            "checked": len(seen), "router": router.name}


# ------------------------------------------------------------------------------------------------ 4. PPPoE reconnects
_UP = re.compile(r"(\d+)([wdhms])")


def uptime_seconds(text):
    """RouterOS uptime like '1w2d3h4m5s' or '00:12:05' → seconds."""
    t = str(text or "").strip()
    if not t:
        return None
    if ":" in t:
        parts = [int(x) for x in t.split(":") if x.isdigit()]
        return sum(v * 60 ** i for i, v in enumerate(reversed(parts))) if parts else None
    mult = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}
    found = _UP.findall(t)
    return sum(int(n) * mult[u] for n, u in found) if found else None


def record_sessions(router, sessions, now=None):
    """From the router's list of online PPPoE logins: note when each connection started, and a reconnect whenever a
    login's connection is newer than the one we saw before. Sample routers are skipped (their numbers are made up)."""
    from .models import PPPoEAccount, PPPoEReconnect

    if router.is_demo:
        return 0
    now = now or timezone.now()
    ref = router.agent_reported_at if router.management == "agent" and router.agent_reported_at else now
    starts = {}
    for s in sessions or []:
        up = uptime_seconds(s.get("uptime"))
        if s.get("name") and up is not None:
            starts[s["name"]] = ref - timedelta(seconds=up)
    made = 0
    for acc in PPPoEAccount.objects.filter(username__in=list(starts)):
        start = starts[acc.username]
        if acc.session_started_at and start > acc.session_started_at + timedelta(minutes=2):
            PPPoEReconnect.objects.create(account=acc, router=router, at=start,
                                          was_up_seconds=max(0, int((start - acc.session_started_at).total_seconds())))
            made += 1
        if not acc.session_started_at or abs((start - acc.session_started_at).total_seconds()) > 120:
            PPPoEAccount.objects.filter(pk=acc.pk).update(session_started_at=start)
    return made


def reconnect_health(days=7, min_day=4):
    """Home customers whose router keeps reconnecting: usually a loose/bad cable, a weak signal or power cuts."""
    from django.db.models import Count, Max, Q

    from .models import PPPoEReconnect

    now = timezone.now()
    rows = []
    for r in (PPPoEReconnect.objects.filter(at__gte=now - timedelta(days=days))
              .values("account_id", "account__username", "account__subscription__customer__account_number",
                      "account__subscription__customer__user__first_name", "account__subscription__customer__user__last_name",
                      "router__name")
              .annotate(week=Count("id"), day=Count("id", filter=Q(at__gte=now - timedelta(days=1))), last=Max("at"))
              .order_by("-day", "-week")):
        if r["day"] < min_day and r["week"] < min_day * 3:
            continue
        name = " ".join(x for x in (r["account__subscription__customer__user__first_name"], r["account__subscription__customer__user__last_name"]) if x)
        rows.append({"account_id": r["account_id"], "login": r["account__username"], "customer": name,
                     "account": r["account__subscription__customer__account_number"] or "", "router": r["router__name"] or "",
                     "today": r["day"], "week": r["week"], "last": r["last"],
                     "hint": "Many times a day — check the cable/connector and the router's power" if r["day"] >= 10
                     else "Several times a day — keep an eye on it"})
    return {"rows": rows, "days": days, "tracked": PPPoEReconnect.objects.filter(at__gte=now - timedelta(days=days)).count()}


# ------------------------------------------------------------------------------------------------ 5. weekly summary
def weekly_summary(now=None, force=False):
    """Monday morning: uptime, outages, busiest hour and the weakest site of the past week — to the owner's phone."""
    from apps.core.alerts import notify_owner
    from apps.ops.device_care import uptime
    from apps.ops.extras import once
    from apps.ops.usage_insights import busy_hours

    from .models import NetworkIncident

    now = now or timezone.now()
    local = timezone.localtime(now)
    if not force and (not _cfg()["weekly_summary"] or local.weekday() != 0 or local.hour < 8 or not once(f"net_summary:{local:%G-W%V}")):
        return None
    up = uptime(7, now)
    real = [r for r in up["rows"] if not r["sample"] and r["uptime"] is not None]
    worst = min(real, key=lambda r: r["uptime"]) if real else None
    outages = sum(r["outages"] for r in real)
    incidents = NetworkIncident.objects.filter(started_at__gte=now - timedelta(days=7), is_planned=False).count()
    busy = busy_hours(7)
    lines = [f"Uptime {up['average']}% across {len(real)} router/dish{'es' if len(real) != 1 else ''}" if real else "No uptime data yet",
             f"{outages} outage{'s' if outages != 1 else ''} ({incidents} customer incident{'s' if incidents != 1 else ''})",
             f"Busiest hour: {busy['peak']}" if busy.get("peak") else "",
             f"Weakest: {worst['name']}{' (' + worst['site'] + ')' if worst['site'] else ''} at {worst['uptime']}%" if worst and worst["uptime"] < 100 else ""]
    body = ". ".join(x for x in lines if x) + "."
    notify_owner("NetPilot weekly network summary", body, priority="default", tags="bar_chart")
    return {"body": body, "average": up["average"], "outages": outages, "worst": worst["name"] if worst else None}
