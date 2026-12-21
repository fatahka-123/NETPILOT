"""The two-way conversation with on-site edge agents (routers behind Starlink can't be reached from the server).

Every minute the agent sends: a heartbeat, a report per router (health, who is online, which logins exist) and the
results of the instructions it applied. The reply carries the next instructions. Router passwords inside an
instruction are wiped from NetPilot's copy as soon as it is finished or replaced.
"""
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import Router, RouterCommand, SiteCommand

MAX_ATTEMPTS = 5
RESEND_AFTER_SECONDS = 120
SECRET_ARG = {"upsert_ppp_secret": 1, "upsert_hotspot_user": 1}


def _scrub(cmd):
    i = SECRET_ARG.get(cmd.action)
    if i is not None and len(cmd.args) > i and cmd.args[i] not in ("", "***"):
        cmd.args = [*cmd.args[:i], "***", *cmd.args[i + 1:]]
        return True
    return False


def _clean_snapshot(rep):
    def rows(items, keys, cap):
        out = []
        for r in (items or [])[:cap]:
            if isinstance(r, dict):
                out.append({k: r.get(k) for k in keys if r.get(k) is not None})
        return out

    secrets = {}
    for name, v in list((rep.get("ppp_secrets") or {}).items())[:20000]:
        if isinstance(v, dict):
            secrets[str(name)[:64]] = {"profile": str(v.get("profile") or "")[:64], "disabled": bool(v.get("disabled"))}
    return {
        "identity": str(rep.get("identity") or "")[:100],
        "resources": {k: v for k, v in (rep.get("resources") or {}).items() if isinstance(v, (int, float, str))},
        "interfaces": rows(rep.get("interfaces"), ("name", "type", "running", "disabled", "rx_bytes", "tx_bytes"), 128),
        "ppp_active": rows(rep.get("ppp_active"), ("name", "address", "caller_id", "uptime"), 20000),
        "ppp_secrets": secrets,
        "hotspot_active": rows(rep.get("hotspot_active"), ("user", "mac", "address", "uptime", "bytes_in", "bytes_out"), 5000),
        "wifi_clients": rows(rep.get("wifi_clients"), ("interface", "mac", "signal"), 5000),
        "pings": {str(ip)[:45]: {k: v.get(k) for k in ("sent", "received", "avg_ms", "loss_percent")}
                  for ip, v in list((rep.get("pings") or {}).items())[:200] if isinstance(v, dict)},
        **({"lb": _clean_lb(rep["lb"])} if isinstance(rep.get("lb"), dict) else {}),
        **({"hotspot_free": _clean_free(rep["hotspot_free"])} if isinstance(rep.get("hotspot_free"), dict) else {}),
        **({"hotspot_guard": _clean_guard(rep["hotspot_guard"])} if isinstance(rep.get("hotspot_guard"), dict) else {}),
    }


def _clean_free(f):
    by = [{k: str(b.get(k) or "")[:120] for k in ("mac", "address", "comment")} for b in (f.get("bypassed") or [])[:500] if isinstance(b, dict)]
    return {"bypassed": by, "local_users": [str(u)[:64] for u in (f.get("local_users") or [])[:2000] if u]}


def _clean_guard(g):
    def lst(key, keys, cap):
        v = g.get(key)
        if v is None:
            return None
        return [{k: (bool(r.get(k)) if k == "disabled" else str(r.get(k) or "")[:120]) for k in keys}
                for r in v[:cap] if isinstance(r, dict)]

    return {"identity": str(g.get("identity") or "")[:100],
            "servers": lst("servers", ("name", "interface", "disabled"), 20),
            "walled": lst("walled", ("host", "kind", "comment"), 500),
            "dhcp": lst("dhcp", ("name", "interface", "disabled"), 50)}


def _clean_lb(lb):
    """Load balancing as the agent reads it: the router's possible internet ports and how each link is doing."""
    st = lb.get("status") if isinstance(lb.get("status"), dict) else {}
    tables = {}
    for name, routes in list((st.get("tables") or {}).items())[:12]:
        if isinstance(routes, list):
            tables[str(name)[:60]] = [{"via": str(r.get("via") or "")[:60], "distance": int(r.get("distance") or 1),
                                       "active": bool(r.get("active"))} for r in routes[:12] if isinstance(r, dict)]
    ports = []
    for p in (lb.get("ports") or [])[:64]:
        if isinstance(p, dict):
            ports.append({k: (p.get(k) if isinstance(p.get(k), (bool, int)) else str(p.get(k) or "")[:120])
                          for k in ("name", "type", "running", "disabled", "address", "gateway", "source", "bridge",
                                    "comment", "rx_bytes", "tx_bytes")})
    port_status = {}
    for name, ps in list((lb.get("port_status") or {}).items())[:8] if isinstance(lb.get("port_status"), dict) else []:
        if isinstance(ps, dict):
            port_status[str(name)[:60]] = {"status": str(ps.get("status") or "")[:30], "address": str(ps.get("address") or "")[:60],
                                           "gateway": str(ps.get("gateway") or "")[:60],
                                           "clash": [str(c)[:120] for c in (ps.get("clash") or [])[:6]]}
    return {"ports": ports, "port_status": port_status, "version": int(lb.get("version") or 1), "status": {"installed": bool(st.get("installed")), "tables": tables,
                                       "pings": {str(ip)[:45]: {k: v.get(k) for k in ("sent", "received", "avg_ms", "loss_percent", "error")}
                                                 for ip, v in list((st.get("pings") or {}).items())[:12] if isinstance(v, dict)}}}


def handle_report(tok, data):
    now = timezone.now()
    routers = Router.objects.filter(management="agent", node_id=tok.node_id)
    by_id = {r.pk: r for r in routers}
    hb = data.get("heartbeat") or {}
    tok.last_heartbeat = {"version": str(hb.get("version", ""))[:20], "host": str(hb.get("host", ""))[:80],
                          "errors": [str(e)[:200] for e in (hb.get("errors") or [])][:10], "at": now.isoformat()}
    tok.save(update_fields=["last_heartbeat"])

    # 1. results of instructions applied by the agent
    applied = failed = 0
    for res in (data.get("results") or [])[:1000]:
        cmd = RouterCommand.objects.filter(pk=res.get("id"), router__in=list(by_id)).first()
        if not cmd or cmd.status not in ("sent", "queued"):
            continue
        if res.get("ok"):
            cmd.status, cmd.done_at = "done", now
            applied += 1
        else:
            cmd.status = "queued" if cmd.attempts < MAX_ATTEMPTS else "failed"
            failed += cmd.status == "failed"
        keep = 200000 if cmd.action == "read_path" else 300  # a router table someone asked to see
        cmd.result = {"ok": bool(res.get("ok")), "detail": str(res.get("detail") or res.get("error") or "")[:keep]}
        if cmd.status in ("done", "failed"):
            _scrub(cmd)
        cmd.save()

    # 2. what each router looks like now
    for rep in (data.get("routers") or [])[:50]:
        r = by_id.get(rep.get("router_id"))
        if not r:
            continue
        if rep.get("ok"):
            r.agent_snapshot = _clean_snapshot(rep)
            r.agent_reported_at = now
            r.last_seen_at = now
            r.status = "online"
            r.last_poll_error = ""
            fields = ["agent_snapshot", "agent_reported_at", "last_seen_at", "status", "last_poll_error"]
            if r.agent_snapshot.get("identity") and r.identity != r.agent_snapshot["identity"]:
                r.identity = r.agent_snapshot["identity"]
                fields.append("identity")
            r.save(update_fields=fields)  # identity change triggers re-sending Wi-Fi codes (venue lock)
        else:
            r.last_poll_error = f"Agent can't reach the router: {str(rep.get('error') or '')[:200]}"
            r.save(update_fields=["last_poll_error"])

    # 3. the next instructions
    out = []
    resend_before = now - timezone.timedelta(seconds=RESEND_AFTER_SECONDS)
    with transaction.atomic():
        due = (RouterCommand.objects.select_for_update(skip_locked=True).filter(router__in=list(by_id))
               .filter(Q(status="queued") | Q(status="sent", sent_at__lt=resend_before)))
        for cmd in due.order_by("id")[:300]:
            if cmd.attempts >= MAX_ATTEMPTS:
                cmd.status = "failed"
                cmd.result = {"ok": False, "detail": "No answer from the site agent after several tries."}
                _scrub(cmd)
                cmd.save()
                continue
            cmd.status, cmd.sent_at, cmd.attempts = "sent", now, cmd.attempts + 1
            cmd.save(update_fields=["status", "sent_at", "attempts", "updated_at"])
            out.append({"id": cmd.pk, "router_id": cmd.router_id, "action": cmd.action, "args": cmd.args,
                        "kwargs": cmd.kwargs})
        # replaced instructions never keep a password
        for cmd in RouterCommand.objects.filter(router__in=list(by_id), status="superseded", action__in=list(SECRET_ARG)):
            if _scrub(cmd):
                cmd.save(update_fields=["args"])
    from .models import AccessPoint

    watch = {}
    for ap in AccessPoint.objects.filter(router__in=list(by_id), monitoring_enabled=True).exclude(ip_address=None):
        watch.setdefault(str(ap.router_id), []).append(ap.ip_address)
    from .speedcheck import watch_addresses  # customers someone is checking the speed of (for 10 minutes)

    for rid in by_id:
        for ip in watch_addresses(rid):
            if ip not in watch.setdefault(str(rid), []):
                watch[str(rid)].append(ip)
    site = _site_jobs(tok, data, now)
    from .snmp_devices import ingest, watch_list

    snmp_seen = ingest(tok.node_id, data.get("snmp"))
    return {"commands": out, "applied": applied, "failed": failed, "watch": watch,
            "routers": [{"id": r.pk, "name": r.name, "host": r.host} for r in routers],
            "site_commands": site, "snmp_watch": watch_list(tok.node_id), "snmp_accepted": snmp_seen}


SITE_SECRETS = ("password", "enable_password")


def _scrub_site(cmd):
    if any(cmd.args.get(k) not in (None, "", "***") for k in SITE_SECRETS):
        cmd.args = {**cmd.args, **{k: "***" for k in SITE_SECRETS if k in cmd.args}}
        return True
    return False


def _site_finished(cmd, ok, detail):
    if cmd.action == "olt_cli":
        from apps.ops.onu_jobs import on_agent_result

        on_agent_result(cmd, ok, detail)
    elif cmd.action.startswith("starlink_"):
        from .devices_extra import starlink_job_done

        starlink_job_done(cmd, ok, detail)


def _site_jobs(tok, data, now):
    """Jobs for the site itself (OLT command lines, the Starlink dish): results in, next jobs out."""
    mine = SiteCommand.objects.filter(node_id=tok.node_id)
    for res in (data.get("site_results") or [])[:200]:
        cmd = mine.filter(pk=res.get("id")).first()
        if not cmd or cmd.status not in ("sent", "queued"):
            continue
        ok = bool(res.get("ok"))
        detail = str(res.get("detail") or res.get("error") or "")[:20000]
        cmd.status = "done" if ok else ("queued" if cmd.attempts < MAX_ATTEMPTS and res.get("retry") else "failed")
        cmd.done_at = now if cmd.status in ("done", "failed") else None
        cmd.result = {"ok": ok, "detail": detail[-4000:]}
        if cmd.status in ("done", "failed"):
            _scrub_site(cmd)
        cmd.save()
        if cmd.status in ("done", "failed"):
            try:
                _site_finished(cmd, ok, detail)
            except Exception:  # noqa: BLE001 — a bad result never stops the agent conversation
                import logging

                logging.getLogger("netpilot.agent").exception("site job %s result", cmd.pk)
    out = []
    if _old_agent(tok):
        for cmd in mine.filter(status__in=("queued", "sent")):
            cmd.status, cmd.done_at = "failed", now
            cmd.result = {"ok": False, "detail": "The site agent is older than version 2.6: update it (docker pull netpilot/edge-agent) and try again."}
            _scrub_site(cmd)
            cmd.save()
            _site_finished(cmd, False, cmd.result["detail"])
        return out
    resend_before = now - timezone.timedelta(seconds=RESEND_AFTER_SECONDS)
    with transaction.atomic():
        due = (SiteCommand.objects.select_for_update(skip_locked=True).filter(node_id=tok.node_id)
               .filter(Q(status="queued") | Q(status="sent", sent_at__lt=resend_before)))
        for cmd in due.order_by("id")[:50]:
            if cmd.attempts >= MAX_ATTEMPTS:
                cmd.status, cmd.done_at = "failed", now
                cmd.result = {"ok": False, "detail": "No answer from the site agent after several tries."}
                _scrub_site(cmd)
                cmd.save()
                _site_finished(cmd, False, cmd.result["detail"])
                continue
            cmd.status, cmd.sent_at, cmd.attempts = "sent", now, cmd.attempts + 1
            cmd.save(update_fields=["status", "sent_at", "attempts", "updated_at"])
            out.append({"id": cmd.pk, "action": cmd.action, "args": cmd.args})
        for cmd in SiteCommand.objects.filter(node_id=tok.node_id, status="superseded"):
            if _scrub_site(cmd):
                cmd.save(update_fields=["args"])
    return out


def _old_agent(tok):
    v = str((tok.last_heartbeat or {}).get("version") or "")
    try:
        parts = tuple(int(x) for x in v.split(".")[:2])
    except ValueError:
        return False
    return bool(v) and parts < (2, 6)
