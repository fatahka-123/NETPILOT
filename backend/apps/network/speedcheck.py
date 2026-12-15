"""Check a home customer's speed from the router side, without the customer doing anything.

Three readings, each from the MikroTik that serves the customer:
- live speed: the current rate of the customer's queue (what they are using right now), download and upload;
- speed limit: the max-limit the router actually applies, compared with the plan they pay for;
- line quality: ping from the router to the customer's router (latency and loss on the last mile).

Routers reached directly answer at once. Routers behind Starlink answer through the site agent within about a
minute: until then the reading comes back as pending and the page asks again.
"""
import re
from decimal import Decimal

from django.core.cache import cache
from django.utils import timezone

from apps.core.exceptions import IntegrationError

from . import mikrotik

WATCH_KEY = "speedcheck:watch:{router}"  # extra addresses the site agent pings for speed checks (10 minutes)


def _mbps(value):
    """RouterOS rates: '10M', '512k', '2500000', '1.5G' → Mbps."""
    s = str(value or "").strip()
    if not s:
        return None
    m = re.fullmatch(r"([\d.]+)\s*([kKmMgG]?)", s)
    if not m:
        return None
    n = float(m.group(1))
    unit = m.group(2).lower()
    return round(n / 1_000_000 if not unit else n / 1000 if unit == "k" else n if unit == "m" else n * 1000, 2)


def _pair(value):
    """'upload/download' as RouterOS writes it for a customer's queue (target's upload first)."""
    parts = str(value or "").split(" ")[0].split("/")
    if len(parts) != 2:
        return None, None
    return _mbps(parts[1]), _mbps(parts[0])


def watch_addresses(router_id):
    return list(cache.get(WATCH_KEY.format(router=router_id)) or [])


def _ask_agent_to_ping(router_id, address):
    key = WATCH_KEY.format(router=router_id)
    current = set(cache.get(key) or [])
    current.add(str(address))
    cache.set(key, sorted(current)[:50], 600)


def _find_queue(rows, username, address):
    for r in rows or []:
        name = str(r.get("name") or "")
        target = str(r.get("target") or "")
        if username and (name == f"<pppoe-{username}>" or name == username or username in name):
            return r
        if address and target.split("/")[0] == str(address):
            return r
    return None


def customer_speed(customer, ping=True):
    from apps.subscriptions.models import Subscription

    sub = (Subscription.objects.filter(customer=customer).exclude(status="cancelled")
           .select_related("package__internet", "router", "pppoe__router").order_by("-starts_at", "-pk").first())
    out = {"customer": {"id": customer.pk, "name": str(customer), "account_number": getattr(customer, "account_number", "")},
           "checked_at": timezone.now(), "verdict": []}
    if not sub:
        out["problem"] = "This customer has no internet plan yet."
        return out
    pkg = getattr(sub.package, "internet", None)
    if not pkg:
        out["problem"] = "This plan isn't an internet plan, so there's no speed to check."
        return out
    out["plan"] = {"name": sub.package.name, "download_mbps": float(pkg.download_mbps or 0), "upload_mbps": float(pkg.upload_mbps or 0),
                   "status": sub.status, "fair_usage_slowed": sub.fup_applied}
    acct = getattr(sub, "pppoe", None)
    router = (acct.router if acct and acct.router_id else None) or sub.router
    if not acct:
        out["problem"] = "This plan has no home internet login (PPPoE) on a router, so there's nothing to measure."
        return out
    if not router:
        out["problem"] = "This customer's login isn't linked to a router yet."
        return out
    client = mikrotik.client_for(router)
    mode = "agent" if router.management == "agent" else ("demo" if getattr(client, "simulated", False) else "direct")
    out["router"] = {"id": router.pk, "name": router.name, "status": router.status, "mode": mode,
                     "updates": "about every minute (site agent)" if mode == "agent" else "live"}
    out["login"] = {"username": acct.username}
    simulated = mode == "demo"

    # 1. Is the customer connected right now?
    session = None
    try:
        session = next((s for s in client.active_ppp() if str(s.get("name")) == acct.username), None)
    except IntegrationError as e:
        out["session"] = {"error": str(e)}
    if "session" not in out:
        out["session"] = ({"online": True, "address": session.get("address"), "uptime": session.get("uptime"),
                           "device": session.get("caller_id") or session.get("caller-id") or ""}
                          if session else {"online": False})
    address = (session or {}).get("address") or acct.remote_address

    # 2. Live speed and the limit the router applies (the customer's queue).
    expected_down, expected_up = _pair(acct.applied_rate) if acct.applied_rate else (None, None)
    plan_down = float(pkg.fup_download_mbps if sub.fup_applied and pkg.fup_download_mbps else pkg.download_mbps or 0)
    plan_up = float(pkg.fup_upload_mbps if sub.fup_applied and pkg.fup_upload_mbps else pkg.upload_mbps or 0)
    try:
        queue = _find_queue(client.read_path("queue/simple"), acct.username, address)
        if queue:
            down, up = _pair(queue.get("rate"))
            lim_down, lim_up = _pair(queue.get("max-limit") or queue.get("max_limit"))
            out["live"] = {"download_mbps": down or 0.0, "upload_mbps": up or 0.0}
            out["limit"] = {"download_mbps": lim_down, "upload_mbps": lim_up, "source": "router",
                            "matches_plan": (lim_down is not None and abs(lim_down - plan_down) <= max(0.5, plan_down * 0.05)
                                             and (lim_up is None or abs(lim_up - plan_up) <= max(0.5, plan_up * 0.05)))}
        else:
            out["live"] = {"download_mbps": 0.0, "upload_mbps": 0.0, "note": "No speed queue for this login on the router."
                           if out["session"].get("online") else "Not connected, so no traffic right now."}
            out["limit"] = {"download_mbps": expected_down, "upload_mbps": expected_up, "source": "saved", "matches_plan": None}
    except IntegrationError as e:
        pending = getattr(e, "retryable", False) and mode == "agent"
        out["live"] = {"pending": pending, "error": None if pending else str(e)}
        out["limit"] = {"download_mbps": expected_down, "upload_mbps": expected_up, "source": "saved", "matches_plan": None}

    # 3. Line quality: ping the customer's router from the MikroTik.
    if ping and address and out["session"].get("online"):
        try:
            if mode == "agent":
                _ask_agent_to_ping(router.pk, address)
            p = client.ping(address, count=5)
            out["line"] = {"avg_ms": p.get("avg_ms"), "jitter_ms": p.get("jitter_ms"), "loss_percent": p.get("loss_percent"),
                           "address": address}
        except IntegrationError as e:
            pending = getattr(e, "retryable", False) and mode == "agent"
            out["line"] = {"pending": pending, "error": None if pending else str(e), "address": address}
    elif ping:
        out["line"] = {"skipped": "The customer isn't connected, so their router can't be reached."}

    out["simulated"] = simulated
    out["device_tests"] = device_tests(customer)
    out["verdict"] = _verdict(out, plan_down)
    return out


def _verdict(o, plan_down):
    v = []
    s, live, limit, line = o.get("session") or {}, o.get("live") or {}, o.get("limit") or {}, o.get("line") or {}
    if o.get("plan", {}).get("status") not in ("active", "grace"):
        v.append(("warning", f"The plan is {o['plan']['status'].replace('_', ' ')}, so the router doesn't give full service."))
    if s.get("error"):
        v.append(("warning", "The router couldn't be reached: " + s["error"]))
    elif not s.get("online"):
        v.append(("warning", "The customer isn't connected right now: their router is off, unplugged or can't log in."))
    if o.get("plan", {}).get("fair_usage_slowed"):
        v.append(("info", "Fair-usage limit reached: the customer is on the reduced speed until the period resets."))
    if limit.get("matches_plan") is False:
        v.append(("error", f"The router limits this customer to {limit.get('download_mbps')} Mbps down, but the plan is "
                           f"{plan_down:g} Mbps. Press Sync on the customer's page to fix it."))
    elif limit.get("matches_plan"):
        v.append(("ok", f"The router applies the right speed for the plan ({limit.get('download_mbps'):g} Mbps down)."))
    if live.get("download_mbps") is not None and plan_down and s.get("online"):
        used = live["download_mbps"] / plan_down
        if used >= 0.9:
            v.append(("info", "The customer is using almost all of their speed right now (downloads or streaming)."))
    if line.get("loss_percent") is not None:
        if line["loss_percent"] >= 20:
            v.append(("error", f"{line['loss_percent']:g}% of test packets were lost to the customer's router: check the cable, "
                               "the radio link or the customer's router."))
        elif line.get("avg_ms") is not None and line["avg_ms"] > 50:
            v.append(("warning", f"The link to the customer is slow to respond ({line['avg_ms']:g} ms): check the radio signal or cabling."))
        elif line.get("avg_ms") is not None:
            v.append(("ok", f"The line to the customer is healthy ({line['avg_ms']:g} ms, {line['loss_percent']:g}% loss)."))
    return [{"tone": t, "text": x} for t, x in v]


# ------------------------------------------------------------------------------------------------ fast live reading
LIVE_KEY = "speedcheck:live:{customer}"  # which login/router to read, so each live tick only asks the router once


def live_rate(customer):
    """Just the customer's current download/upload, read from their queue: for the moving needle (several times a second)."""
    from apps.network.models import Router
    from apps.subscriptions.models import Subscription

    key = LIVE_KEY.format(customer=customer.pk)
    found = cache.get(key)
    if found is None:
        sub = (Subscription.objects.filter(customer=customer).exclude(status="cancelled")
               .select_related("pppoe__router", "router").order_by("-starts_at", "-pk").first())
        acct = getattr(sub, "pppoe", None) if sub else None
        router = ((acct.router if acct and acct.router_id else None) or (sub.router if sub else None)) if acct else None
        found = {"router": router.pk, "username": acct.username, "address": acct.remote_address} if router else {}
        cache.set(key, found, 60)
    if not found:
        return {"error": "Nothing to measure for this customer."}
    router = Router.objects.filter(pk=found["router"]).first()
    if not router:
        cache.delete(key)
        return {"error": "The router was removed."}
    client = mikrotik.client_for(router)
    try:
        queue = _find_queue(client.read_path("queue/simple"), found["username"], found["address"])
    except IntegrationError as e:
        return {"pending": bool(getattr(e, "retryable", False)), "error": None if getattr(e, "retryable", False) else str(e)}
    down, up = _pair(queue.get("rate")) if queue else (0.0, 0.0)
    return {"download_mbps": down or 0.0, "upload_mbps": up or 0.0, "at": timezone.now()}


# ------------------------------------------------------------------------------------------------ the customer's own tests
def device_tests(customer, limit=5):
    """Speed tests the customer ran on their own phone or computer (portal): their real top speed, Ookla-style."""
    from apps.quality.models import SpeedTest

    rows = (SpeedTest.objects.filter(subscription__customer=customer).order_by("-created_at")
            .values("id", "created_at", "download_mbps", "upload_mbps", "latency_ms", "jitter_ms", "connection_type",
                    "package_download_mbps", "source", "note")[:limit])
    out = []
    for r in rows:
        plan = r.pop("package_download_mbps")
        r["percent_of_plan"] = round(100 * r["download_mbps"] / plan) if plan else None
        r["plan_download_mbps"] = plan
        out.append(r)
    return out
