"""Automatic troubleshooting workflow (spec §23.4).

Checks, in order: upstream (Starlink) → serving router → subscriber authentication →
latency/packet loss → interface errors → access point. Each check returns pass/warn/fail
with an explanation. Unresolved failures can be escalated to a support ticket.
"""
from django.utils import timezone

from apps.core.exceptions import IntegrationError

from . import mikrotik
from .models import NetworkIncident, StarlinkTerminal


def _check(name, status, detail, fix=""):
    return {"check": name, "status": status, "detail": detail, "recommendation": fix}


def run_diagnostics(subscription):
    results, simulated = [], False
    acct = getattr(subscription, "pppoe", None)
    router = (acct.router if acct else None) or subscription.router

    # 0. Account state
    if subscription.status not in ("active", "grace"):
        results.append(_check("subscription", "fail", f"Subscription is {subscription.status}.",
                              "Renew or reactivate the subscription to restore service."))
        return _summary(subscription, results, simulated)
    results.append(_check("subscription", "pass", f"Subscription active until {subscription.expires_at:%d %b %Y %H:%M}."))

    # 1. Known incidents
    loc = subscription.customer.primary_location
    open_inc = NetworkIncident.objects.exclude(status="resolved").filter(
        affected_zones=getattr(loc, "coverage_zone", None)).first() if loc and loc.coverage_zone_id else None
    if open_inc:
        results.append(_check("known_outage", "fail", f"Ongoing incident {open_inc.reference}: {open_inc.title}",
                              "No action needed — our team is working on it. You'll be notified on restoration."))

    # 2. Upstream
    up = StarlinkTerminal.objects.filter(is_primary_uplink=True).first()
    if up:
        m = up.latest_metrics or {}
        simulated |= bool(m.get("simulated"))
        status = {"online": "pass", "degraded": "warn"}.get(up.status, "fail")
        results.append(_check("upstream", status, f"Upstream {up.name}: {up.status}, latency {m.get('latency_ms', 'n/a')} ms",
                              "" if status == "pass" else "Upstream issue — NOC has been alerted."))
    # 3. Router
    if not router:
        results.append(_check("router", "warn", "No serving router recorded for this subscriber.",
                              "A technician should link the customer to their access point/router."))
        return _summary(subscription, results, simulated)
    try:
        client = mikrotik.client_for(router)
        simulated |= client.simulated
        res = client.resources()
        results.append(_check("router", "pass" if res.get("cpu_load", 0) < 90 else "warn",
                              f"{router.name} reachable, CPU {res.get('cpu_load')}%"))
        # 4. Authentication
        active = {a["name"]: a for a in client.active_ppp()}
        if acct and acct.username in active:
            results.append(_check("authentication", "pass", f"PPPoE session up (IP {active[acct.username].get('address')})."))
            target = active[acct.username].get("address")
        else:
            target = None
            results.append(_check("authentication", "fail", "No active PPPoE session for this account.",
                                  "Restart your router (unplug 30 seconds). If it persists, check the WAN cable/CPE power."))
        # 5. Latency & loss to the subscriber
        if target:
            p = client.ping(target, count=5)
            st = "pass" if p["loss_percent"] < 2 and (p["avg_ms"] or 0) < 50 else ("warn" if p["loss_percent"] < 10 else "fail")
            results.append(_check("latency_packet_loss", st, f"Ping to CPE: {p['avg_ms']} ms avg, {p['loss_percent']}% loss",
                                  "" if st == "pass" else "Possible radio link issue — check alignment/obstructions."))
        # 6. Interface errors
        errs = [i for i in client.interfaces() if i["rx_errors"] + i["tx_errors"] > 1000]
        results.append(_check("interface_errors", "warn" if errs else "pass",
                              f"{len(errs)} interface(s) with high error counts" if errs else "No significant interface errors.",
                              "Inspect cabling / SFP modules on flagged interfaces." if errs else ""))
        if hasattr(client, "close"):
            client.close()
    except IntegrationError as exc:
        results.append(_check("router", "fail", f"Serving router unreachable: {exc}", "NOC alerted; a technician may be dispatched."))

    # 7. Access point
    if loc and loc.access_point:
        ap = loc.access_point
        load = ap.connected_clients / ap.max_clients if ap.max_clients else 0
        results.append(_check("access_point", "warn" if load > 0.9 or ap.status != "online" else "pass",
                              f"AP {ap.name}: {ap.status}, {ap.connected_clients}/{ap.max_clients} clients"))
    else:
        results.append(_check("access_point", "skip", "Access point metrics not available for this location."))
    return _summary(subscription, results, simulated)


def _summary(subscription, results, simulated):
    fails = [r for r in results if r["status"] == "fail"]
    warns = [r for r in results if r["status"] == "warn"]
    overall = "fail" if fails else ("warn" if warns else "pass")
    from apps.quality.models import DiagnosticReport

    report = DiagnosticReport.objects.create(subscription=subscription, overall=overall, results=results,
                                             is_simulated=simulated)
    return {"report_id": report.id, "overall": overall, "checks": results, "simulated": simulated,
            "escalate": bool(fails), "ran_at": timezone.now()}
