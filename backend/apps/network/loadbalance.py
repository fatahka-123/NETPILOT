"""Load balancing: use two or more internet links on one MikroTik (RouterOS 7).

Two ways to use the links:
  * share  - new connections are spread over the links by weight (PCC). A customer's connections to one website stay on
             one link, so banking and video sites don't see their address jump. If a link fails its share moves to the
             others; when it recovers it takes its share back.
  * backup - everything uses the main link; the others take over only while it is down and hand back when it recovers.

Better than a plain gateway check: each link is checked by pinging a public address *through that link* (recursive
routes), so a Starlink router that is up but has no sky connection still counts as down.

Everything NetPilot adds carries the comment TAG, so turning it off removes exactly what was added and nothing else.
After turning it on, staff have TRIAL_MINUTES to confirm customers can browse; if nobody does, NetPilot turns it off
again by itself (the same idea as MikroTik's Safe Mode), so a wrong setting can't leave customers offline.

The RouterOS steps are plain functions of ``p(*path)`` (a librouteros path opener) so the site agent runs the very same
code for routers behind Starlink.
"""

import re

TAG = "NetPilot LB"
TRIAL_MINUTES = 10
MAX_LINKS = 6
# Each link is checked by pinging one of these through it, and the router sends that address over that link only.
# So they must not be addresses anyone uses for DNS: these are internet root name servers (A, C, D, E, F, I), which
# answer pings worldwide but are never set as anyone's DNS. (1.1.1.1 / 8.8.8.8 were used before: while that link was
# down, the router's and customers' DNS to it failed too — the outage you wanted load balancing for.)
PROBES = ["198.41.0.4", "192.33.4.12", "199.7.91.13", "192.203.230.10", "192.5.5.241", "192.36.148.17"]
OLD_PROBES = ["1.1.1.1", "8.8.8.8", "9.9.9.9", "208.67.222.222", "1.0.0.1", "8.8.4.4"]  # set-ups made before Dec 2026
LOCAL_NETS = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10"]
WAN_TYPES = {"ether", "vlan", "pppoe-out", "lte", "sfp", "l2tp-out", "sstp-out", "ovpn-out", "wg"}
# Removed in this order (users of a thing before the thing), added in the reverse order.
PATHS = ["system/scheduler", "ip/route", "ip/firewall/mangle", "ip/firewall/nat", "ip/firewall/address-list", "interface/list/member",
         "interface/list", "routing/table"]
WAN_LIST = "np-lb-wan"
LOCAL_LIST = "np-lb-local"
# Safe mode on the router itself: a timer NetPilot adds first and removes when you keep the settings. If nobody keeps
# them (or the router can't reach NetPilot any more to be told to undo them) the router removes everything NetPilot
# added by itself after about FAILSAFE_MINUTES, so a bad setting can never leave customers offline for long.
FAILSAFE_NAME = "np-lb-failsafe"
FAILSAFE_MINUTES = TRIAL_MINUTES + 2


def failsafe_script():
    undo = "; ".join(f'/{p.replace("/", " ")} remove [find comment="{TAG}"]' for p in PATHS[1:] + PATHS[:1])
    return (f':if ([/system scheduler get [find name="{FAILSAFE_NAME}"] run-count] >= {FAILSAFE_MINUTES}) do={{ '
            f':log warning "NetPilot: load balancing was not confirmed, undoing it"; {undo} }}')


def _safe(port):
    return re.sub(r"[^A-Za-z0-9_-]", "-", str(port))[:40]


def table_for(port):
    return f"np-lb-{_safe(port)}"


def conn_mark(port):
    return f"np-c-{_safe(port)}"


def _truthy(v):
    return v is True or str(v).lower() in ("true", "yes")


# --------------------------------------------------------------------------------------------- the plan
def build_plan(links, mode, main=None, failsafe=False):
    """The RouterOS entries for these links, in the order they are added. links: [{port, gateway, weight}].
    failsafe: start with the router-side safe-mode timer (while the settings are waiting to be kept)."""
    links = [dict(l) for l in links]
    for i, l in enumerate(links):
        l["probe"] = l.get("probe") or PROBES[i]
    if mode == "backup":
        main = main or links[0]["port"]
        links.sort(key=lambda l: 0 if l["port"] == main else 1)
    plan = []
    add = lambda path, **data: plan.append({"path": path, "data": {**data, "comment": TAG}})  # noqa: E731

    if failsafe:  # first, so even a change cut off halfway is undone by the router itself
        add("system/scheduler", name=FAILSAFE_NAME, interval="1m", **{"on-event": failsafe_script()})
    for l in links:
        add("routing/table", name=table_for(l["port"]), fib="yes")
    add("interface/list", name=WAN_LIST)
    for l in links:
        add("interface/list/member", list=WAN_LIST, interface=l["port"])
    for net in LOCAL_NETS:
        add("ip/firewall/address-list", list=LOCAL_LIST, address=net)
    for l in links:
        add("ip/firewall/nat", chain="srcnat", **{"out-interface": l["port"]}, action="masquerade")

    # Traffic between customers and to private networks keeps using the normal routes.
    add("ip/firewall/mangle", chain="prerouting", **{"dst-address-list": LOCAL_LIST}, action="accept")
    # Only NEW connections are given a link: calls, downloads and payments already running when this is turned on keep
    # going the way they were, so nobody is cut off mid-session.
    # Connections that arrive on a link answer back on the same link.
    for l in links:
        add("ip/firewall/mangle", chain="prerouting", **{"in-interface": l["port"], "connection-state": "new",
                                                          "connection-mark": "no-mark"},
            action="mark-connection", **{"new-connection-mark": conn_mark(l["port"]), "passthrough": "yes"})
    new = {"in-interface-list": f"!{WAN_LIST}", "dst-address-type": "!local", "connection-state": "new",
           "connection-mark": "no-mark"}
    if mode == "backup":
        add("ip/firewall/mangle", chain="prerouting", **new, action="mark-connection",
            **{"new-connection-mark": conn_mark(links[0]["port"]), "passthrough": "yes"})
    else:
        total, slot = sum(int(l.get("weight") or 1) for l in links), 0
        for l in links:
            for _ in range(int(l.get("weight") or 1)):
                add("ip/firewall/mangle", chain="prerouting", **new,
                    **{"per-connection-classifier": f"both-addresses:{total}/{slot}"}, action="mark-connection",
                    **{"new-connection-mark": conn_mark(l["port"]), "passthrough": "yes"})
                slot += 1
    # The router's own internet traffic (the DNS it answers customers with, hotspot logins, its link to NetPilot) uses
    # the main link's table too, so it fails over with everyone else instead of dying with the main link.
    first = links[0] if mode == "backup" else min(links, key=lambda l: -int(l.get("weight") or 1))
    add("ip/firewall/mangle", chain="output", **{"dst-address-list": f"!{LOCAL_LIST}", "dst-address-type": "!local",
                                                 "connection-state": "new", "connection-mark": "no-mark"},
        action="mark-connection", **{"new-connection-mark": conn_mark(first["port"]), "passthrough": "yes"})
    for l in links:
        add("ip/firewall/mangle", chain="prerouting",
            **{"in-interface-list": f"!{WAN_LIST}", "connection-mark": conn_mark(l["port"])}, action="mark-routing",
            **{"new-routing-mark": table_for(l["port"]), "passthrough": "no"})
        add("ip/firewall/mangle", chain="output", **{"connection-mark": conn_mark(l["port"])}, action="mark-routing",
            **{"new-routing-mark": table_for(l["port"]), "passthrough": "no"})

    # Each link's own table: its own link first, the others as backups. The check pings a public address through
    # the link (recursive route), not just the next router.
    for l in links:
        add("ip/route", **{"dst-address": f"{l['probe']}/32"}, gateway=l["gateway"], scope="10")
    for own in links:
        order = [own] + [l for l in links if l is not own]
        for rank, l in enumerate(order, start=1):
            add("ip/route", **{"dst-address": f"{l['probe']}/32", "routing-table": table_for(own["port"])},
                gateway=l["gateway"], scope="10")
            add("ip/route", **{"dst-address": "0.0.0.0/0", "routing-table": table_for(own["port"])}, gateway=l["probe"],
                distance=str(rank), **{"target-scope": "11", "check-gateway": "ping"})
    return plan


def plan_script(plan):
    """The same changes as RouterOS terminal commands (to read, or to paste on a router NetPilot can't reach)."""
    lines = [f"# {TAG}: made by NetPilot. Remove everything with: "
             + "; ".join(f'/{p.replace("/", " ")} remove [find comment="{TAG}"]' for p in PATHS)]
    for row in plan:
        args = " ".join(f'{k}={v}' if re.fullmatch(r"[\w./:!%-]+", str(v)) else
                        '{}="{}"'.format(k, str(v).replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$"))
                        for k, v in row["data"].items())
        lines.append(f"/{row['path'].replace('/', ' ')} add {args}")
    return "\n".join(lines)


def validate(links, mode, main, ports=None):
    """Raise ValueError with a plain reason when the settings can't work."""
    if mode not in ("share", "backup"):
        raise ValueError("Choose how to use the links: share the load or backup only.")
    if not 2 <= len(links) <= MAX_LINKS:
        raise ValueError(f"Tick at least two ports that have an internet link plugged in (at most {MAX_LINKS}).")
    seen, gateways = set(), {}
    known = {p["name"]: p for p in (ports or [])}
    for l in links:
        port, gw = str(l.get("port") or "").strip(), str(l.get("gateway") or "").strip()
        if not port or port in seen:
            raise ValueError("Each port can be used once.")
        seen.add(port)
        # Two identical modems (e.g. two Starlink kits on factory settings) both use 192.168.1.1: the router can't tell
        # them apart, so all traffic would leave through one of them and switching over would not work.
        if gw and gw.split("%")[0] in gateways:
            raise ValueError(f"{gateways[gw.split('%')[0]]} and {port} both use the gateway {gw.split('%')[0]}, so the "
                             f"router can't tell the two lines apart. Give one modem a different network (for Starlink: "
                             f"turn on Bypass mode in the Starlink app, or put a small router between the kit and this "
                             f"port), then click Refresh ports.")
        gateways[gw.split("%")[0]] = port
        if not re.fullmatch(r"[A-Za-z0-9_.@<>-]{1,60}", port):
            raise ValueError(f"'{port}' isn't a port name.")
        if not gw or not re.fullmatch(r"[A-Za-z0-9_.:%-]{1,60}", gw):
            raise ValueError(f"Enter the gateway (the next router's address) for {port}.")
        try:
            w = int(l.get("weight") or 1)
        except (TypeError, ValueError):
            w = 0
        if not 1 <= w <= 10:
            raise ValueError("Share must be between 1 and 10.")
        p = known.get(port)
        if ports is not None and p is None:
            raise ValueError(f"{port} isn't on this router.")
        if p and p.get("bridge"):
            raise ValueError(f"{port} is part of the customer bridge ({p['bridge']}). Take it out of the bridge first.")
    if mode == "backup" and main and main not in seen:
        raise ValueError("The main link must be one of the ticked ports.")


# ------------------------------------------------------------------------------------- RouterOS steps
def routeros_ports(p):
    """The router's ports that could carry an internet link, with their address and gateway."""
    addrs = [a for a in p("ip", "address") if not _truthy(a.get("disabled"))]
    try:
        dhcp = list(p("ip", "dhcp-client"))
    except Exception:  # noqa: BLE001
        dhcp = []
    bridged = {b.get("interface"): b.get("bridge") for b in p("interface", "bridge", "port")}
    gw_by_port = {}
    for r in p("ip", "route"):
        if r.get("dst-address") == "0.0.0.0/0" and str(r.get("routing-table", "main")) == "main":
            m = re.match(r"([\d.]+)%(.+)", str(r.get("immediate-gw") or ""))
            if m:
                gw_by_port.setdefault(m.group(2), m.group(1))
    out = []
    for i in p("interface"):
        name, kind = i.get("name"), str(i.get("type") or "")
        if kind not in WAN_TYPES or not name:
            continue
        dc = next((d for d in dhcp if d.get("interface") == name and not _truthy(d.get("disabled"))), None)
        gw = (dc or {}).get("gateway") or gw_by_port.get(name) or ""
        if kind in ("pppoe-out", "lte", "l2tp-out", "sstp-out", "ovpn-out") and not gw:
            gw = name  # point-to-point links: the port itself is the way out
        out.append({"name": name, "type": kind, "running": _truthy(i.get("running")), "disabled": _truthy(i.get("disabled")),
                    "address": ", ".join(a.get("address", "") for a in addrs if a.get("interface") == name),
                    "gateway": gw, "source": "dhcp" if dc else ("static" if any(a.get("interface") == name for a in addrs) else ""),
                    "bridge": bridged.get(name) or "", "comment": i.get("comment") or "",
                    "rx_bytes": int(i.get("rx-byte") or 0), "tx_bytes": int(i.get("tx-byte") or 0)})
    return out


def routeros_remove(p):
    n = 0
    for path in PATHS:
        rows = p(*path.split("/"))
        for row in list(rows):
            if str(row.get("comment") or "") == TAG and not _truthy(row.get("dynamic")):
                rows.remove(row[".id"])
                n += 1
    return n


def routeros_apply(p, plan):
    """Replace NetPilot's load-balance entries with ``plan``. On any error, what was added is removed again."""
    if any(row["path"] not in PATHS for row in plan):
        raise ValueError("NetPilot only changes routes, marks, NAT and lists for load balancing.")
    routeros_remove(p)
    try:
        for row in plan:
            p(*row["path"].split("/")).add(**row["data"])
    except Exception:
        routeros_remove(p)
        raise
    return len(plan)


def routeros_keep(p):
    """Kept: remove only the router-side safe-mode timer."""
    rows, n = p("system", "scheduler"), 0
    for row in list(rows):
        if str(row.get("comment") or "") == TAG:
            rows.remove(row[".id"])
            n += 1
    return n


def routeros_status(p, ping=None):
    """Which link each table is using right now, from the router's own route checks, plus a ping through each link."""
    routes = [r for r in p("ip", "route") if str(r.get("comment") or "") == TAG and r.get("dst-address") == "0.0.0.0/0"]
    tables = {}
    for r in routes:
        tables.setdefault(r.get("routing-table"), []).append({"via": r.get("gateway"), "distance": int(r.get("distance") or 1),
                                                              "active": _truthy(r.get("active"))})
    pings = {}
    if ping:
        for probe in {r.get("gateway") for r in routes}:
            try:
                pings[probe] = ping(probe)
            except Exception as exc:  # noqa: BLE001
                pings[probe] = {"error": str(exc)[:120]}
    return {"installed": bool(routes), "tables": tables, "pings": pings}


# --------------------------------------------------------------------------- "Set up this port" (RouterOS)
# A second internet line plugged into a port that is still on the customer bridge: take that port off the bridge and
# let it get its address from the modem by DHCP. Nothing else changes (no default route, no DNS from the modem, so the
# router's current internet is untouched). Safe mode: undone by itself unless kept within TRIAL_MINUTES.
PORT_TAG = "NetPilot LB port"


def _net(cidr):
    import ipaddress

    try:
        return ipaddress.ip_interface(str(cidr).strip()).network
    except ValueError:
        return None


def routeros_port_check(p, port):
    """What setting up ``port`` would change, and whether it is safe."""
    bports = [b for b in p("interface", "bridge", "port") if b.get("interface") == port and not _truthy(b.get("dynamic"))]
    bridge = bports[0].get("bridge") if bports else ""
    ifaces = {i.get("name"): i for i in p("interface")}
    if port not in ifaces:
        return {"ok": False, "reason": f"{port} isn't on this router."}
    kind = str(ifaces[port].get("type") or "")
    if kind not in ("ether", "sfp", "vlan"):
        return {"ok": False, "reason": f"{port} isn't an Ethernet or SFP port."}
    # Does the router's current internet come in through this very port? Then taking it off the bridge cuts it.
    carries = False
    gws = [r for r in p("ip", "route") if r.get("dst-address") == "0.0.0.0/0" and _truthy(r.get("active"))
           and str(r.get("routing-table", "main")) == "main"]
    gw_ip = next((re.match(r"([\d.]+)", str(r.get("immediate-gw") or r.get("gateway") or "")) for r in gws), None)
    if gw_ip and bridge:
        mac = next((a.get("mac-address") for a in p("ip", "arp") if a.get("address") == gw_ip.group(1)), None)
        if mac:
            carries = any(h.get("mac-address") == mac and h.get("on-interface") == port for h in p("interface", "bridge", "host"))
    customer_nets = [a.get("address") for a in p("ip", "address") if bridge and a.get("interface") == bridge
                     and not _truthy(a.get("disabled"))]
    if carries:
        return {"ok": False, "bridge": bridge, "reason": f"Your current internet comes in through {port}. Plug the second line "
                "into a free port instead (taking this one off the bridge would cut the router off)."}
    if not bridge and any(d.get("interface") == port for d in p("ip", "dhcp-client")):
        return {"ok": False, "bridge": "", "reason": f"{port} is already set up for an internet line. Tick it in the list."}
    return {"ok": True, "bridge": bridge, "customer_nets": customer_nets, "running": _truthy(ifaces[port].get("running"))}


def routeros_port_setup(p, port):
    """Take ``port`` off its bridge and ask the modem for an address. Returns what was there before (for undo)."""
    previous = {"bridge": "", "pvid": "", "comment": ""}
    ports = p("interface", "bridge", "port")
    for b in list(ports):
        if b.get("interface") == port and not _truthy(b.get("dynamic")):
            previous = {"bridge": b.get("bridge") or "", "pvid": str(b.get("pvid") or ""), "comment": b.get("comment") or ""}
            ports.remove(b[".id"])
    dhcp = p("ip", "dhcp-client")
    if not any(d.get("interface") == port for d in dhcp):
        dhcp.add(interface=port, **{"add-default-route": "no", "use-peer-dns": "no", "use-peer-ntp": "no"}, comment=PORT_TAG)
    return {"previous": previous}


def routeros_port_status(p, port):
    """The port's DHCP result, and whether the modem's network clashes with the customer networks."""
    dc = next((d for d in p("ip", "dhcp-client") if d.get("interface") == port), None)
    if not dc:
        return {"status": "missing"}
    addr, gw = str(dc.get("address") or ""), str(dc.get("gateway") or "")
    clash = []
    mine = _net(addr)
    if mine:
        for a in p("ip", "address"):
            other = _net(a.get("address"))
            if other and a.get("interface") != port and not _truthy(a.get("dynamic")) and mine.overlaps(other):
                clash.append(f"{a.get('address')} on {a.get('interface')}")
    return {"status": str(dc.get("status") or ""), "address": addr, "gateway": gw, "clash": clash}


def routeros_port_restore(p, port, previous):
    """Put the port back exactly as it was: remove NetPilot's DHCP client, put it back on its bridge."""
    dhcp = p("ip", "dhcp-client")
    for d in list(dhcp):
        if d.get("interface") == port and str(d.get("comment") or "") == PORT_TAG:
            dhcp.remove(d[".id"])
    bridge = (previous or {}).get("bridge")
    if bridge and not any(b.get("interface") == port for b in p("interface", "bridge", "port")):
        data = {"bridge": bridge, "interface": port}
        if (previous or {}).get("pvid"):
            data["pvid"] = previous["pvid"]
        if (previous or {}).get("comment"):
            data["comment"] = previous["comment"]
        p("interface", "bridge", "port").add(**data)
    return {"restored": port}


# -------------------------------------------------------------------------------------- what staff see
def link_health(links, status, mode, main=None):
    """Per link: up/down from the router's check, the ping through it, and whether it is carrying traffic."""
    def probe(i, l):
        return l.get("probe") or OLD_PROBES[i]  # links saved before probes were stored used the old addresses

    by_probe = {}
    for i, l in enumerate(links):
        by_probe[probe(i, l)] = l["port"]
    tables, pings = (status or {}).get("tables") or {}, (status or {}).get("pings") or {}
    out = []
    for i, l in enumerate(links):
        own = tables.get(table_for(l["port"])) or []
        first = next((r for r in own if r["distance"] == 1), None)
        using = next((r for r in sorted(own, key=lambda r: r["distance"]) if r["active"]), None)
        p = pings.get(probe(i, l)) or {}
        up = bool(first and first["active"]) if own else None
        if mode == "backup":
            role = "main" if l["port"] == (main or links[0]["port"]) else "backup"
        else:
            role = "sharing"
        out.append({"port": l["port"], "gateway": l["gateway"], "weight": int(l.get("weight") or 1), "role": role,
                    "probe": probe(i, l), "up": up, "ping_ms": p.get("avg_ms"), "loss_percent": p.get("loss_percent"),
                    "ping_error": p.get("error"), "carried_by": by_probe.get((using or {}).get("via")) if own else None})
    return out


# ------------------------------------------------------------------------------------------ NetPilot side
def _get(router):
    from .models import LoadBalance

    return LoadBalance.objects.filter(router=router).first() or LoadBalance(router=router)


def _call(router, method, *args):
    from . import mikrotik

    return mikrotik.call(router, method, *args)


def _failsafe_ok(router):
    """Can this router run its own safe-mode timer? (Routers behind Starlink need site agent 2.8.)"""
    try:
        return bool((_call(router, "lb_failsafe_ok") or {}).get("ok"))
    except Exception:  # noqa: BLE001
        return False


STATUS_SECONDS = 20  # pinging through every link takes a few seconds; the page asks every 10 s


def _status_key(router):
    return f"np:lb-status:{router.pk}"


def _forget_status(router):
    from django.core.cache import cache

    cache.delete(_status_key(router))


def _status(router, fresh=False):
    """The router's link checks, re-read at most every STATUS_SECONDS (fresh=True: "Check links now")."""
    from django.core.cache import cache

    if not fresh:
        hit = cache.get(_status_key(router))
        if hit is not None:
            return hit
    st = _call(router, "lb_status")
    cache.set(_status_key(router), st, STATUS_SECONDS)
    return st


def overview(router, with_status=True, can_change=True, fresh=False):
    from django.utils import timezone

    lb = _get(router)
    out = {"router": {"id": router.pk, "name": router.name, "management": getattr(router, "management", "direct"),
                      "demo": bool(getattr(router, "is_demo", False))},
           "mode": lb.mode, "links": lb.links, "main_port": lb.main_port, "state": lb.state,
           "state_label": lb.get_state_display(), "turned_on_at": lb.turned_on_at, "confirmed_at": lb.confirmed_at,
           "confirm_by": lb.confirm_by, "seconds_left": None, "note": lb.last_note,
           "changed_by": (lb.changed_by.get_full_name() or lb.changed_by.username) if lb.changed_by_id else "",
           "ports": [], "ports_error": "", "health": [], "status_error": "", "installed": None, "trial_minutes": TRIAL_MINUTES,
           "script": plan_script(build_plan(lb.links, lb.mode, lb.main_port, failsafe=lb.state == "trial" and _failsafe_ok(router)))
           if len(lb.links) >= 2 else "",
           "can_change": can_change, "port_setup": _port_view(lb)}
    if lb.state == "trial" and lb.confirm_by:
        out["seconds_left"] = max(0, int((lb.confirm_by - timezone.now()).total_seconds()))
    try:
        out["ports"] = _call(router, "lb_ports")
    except Exception as exc:  # noqa: BLE001 — offline router, old agent...: say why
        out["ports_error"] = str(exc)[:300]
    if with_status and not out["ports_error"]:
        try:
            st = _status(router, fresh=fresh)
            out["installed"] = st.get("installed")
            if lb.links:
                out["health"] = link_health(lb.links, st, lb.mode, lb.main_port)
        except Exception as exc:  # noqa: BLE001
            out["status_error"] = str(exc)[:300]
    return out


def _port_view(lb):
    from django.utils import timezone
    from django.utils.dateparse import parse_datetime

    ps = dict(lb.port_setup or {})
    if not ps.get("port"):
        return None
    left = None
    if ps.get("state") == "trial" and ps.get("expires_at"):
        exp = parse_datetime(ps["expires_at"])
        left = max(0, int((exp - timezone.now()).total_seconds())) if exp else None
    return {"port": ps["port"], "state": ps.get("state"), "bridge": (ps.get("previous") or {}).get("bridge", ""),
            "seconds_left": left, "note": ps.get("note", "")}


def clean_links(raw):
    links = []
    for l in raw or []:
        if not isinstance(l, dict):
            continue
        try:
            weight = int(l.get("weight") or 1)
        except (TypeError, ValueError):
            weight = 0
        links.append({"port": str(l.get("port") or "").strip(), "gateway": str(l.get("gateway") or "").strip(), "weight": weight})
    return links


def turn_on(router, user, mode, links, main=""):
    from django.utils import timezone

    from apps.core.audit import audit

    links = clean_links(links)
    ports = _call(router, "lb_ports")
    validate(links, mode, main, ports)
    main = main if mode == "backup" else ""
    for i, l in enumerate(links):
        l["probe"] = PROBES[i]  # remembered, so the health view and later re-applies use the same addresses
    plan = build_plan(links, mode, main, failsafe=_failsafe_ok(router))
    _call(router, "lb_apply", plan)
    _forget_status(router)
    lb = _get(router)
    now = timezone.now()
    lb.mode, lb.links, lb.main_port, lb.state = mode, links, main, "trial"
    lb.turned_on_at, lb.confirm_by, lb.confirmed_at, lb.changed_by = now, now + timezone.timedelta(minutes=TRIAL_MINUTES), None, user
    lb.last_note = ("Waiting for the site agent to apply it (within a minute). " if router.management == "agent" else "") + \
        f"Check customers can browse, then keep the settings within {TRIAL_MINUTES} minutes or NetPilot turns it off again."
    lb.save()
    audit("network.load_balance_on", category="network", target=router, actor=user,
          metadata={"mode": mode, "links": links, "main": main, "entries": len(plan)})
    return overview(router)


def keep(router, user):
    from django.utils import timezone

    from apps.core.audit import audit

    lb = _get(router)
    if lb.state != "trial":
        raise ValueError("There's nothing waiting for confirmation.")
    try:
        installed = _call(router, "lb_status").get("installed")
    except Exception:  # noqa: BLE001
        installed = None
    if installed is False:
        raise ValueError("The router hasn't applied it yet" + (" (the site agent picks it up within a minute)"
                         if getattr(router, "management", "") == "agent" else "") + ", so there's nothing to confirm. Try again shortly.")
    if _failsafe_ok(router):
        try:
            _call(router, "lb_keep")  # stop the router's own undo timer
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"Couldn't reach the router to keep the settings ({str(exc)[:120]}). Try again; if the "
                             f"router stays unreachable it undoes them by itself.") from exc
    lb.state, lb.confirmed_at, lb.confirm_by, lb.changed_by = "on", timezone.now(), None, user
    lb.last_note = "Confirmed: customers can browse."
    lb.save()
    audit("network.load_balance_kept", category="network", target=router, actor=user)
    return overview(router)


def turn_off(router, user=None, reason=""):
    from apps.core.audit import audit

    _call(router, "lb_remove")
    _forget_status(router)
    lb = _get(router)
    if lb.pk:
        lb.state, lb.confirm_by, lb.changed_by = "off", None, user
        lb.last_note = reason or "Turned off: the router uses its normal internet route again."
        lb.save()
    audit("network.load_balance_off", category="network", target=router, actor=user, metadata={"reason": reason})
    return overview(router)


def follow_gateways():
    """A link that gets its address by DHCP can be given a new gateway (new lease, provider change). The routes
    NetPilot added still point at the old one, so that link would look down for good. Every few minutes: if a
    DHCP link's gateway changed, apply the same settings again with the new gateway."""
    from apps.core.audit import audit

    from .models import LoadBalance

    changed = 0
    for lb in LoadBalance.objects.select_related("router").filter(state__in=["on", "trial"]):
        try:
            ports = {p["name"]: p for p in _call(lb.router, "lb_ports")}
        except Exception:  # noqa: BLE001 — offline: next time
            continue
        links, moved = [dict(l) for l in lb.links], []
        for l in links:
            p = ports.get(l["port"]) or {}
            if p.get("source") == "dhcp" and p.get("gateway") and p["gateway"] != l["gateway"]:
                moved.append(f"{l['port']}: {l['gateway']} → {p['gateway']}")
                l["gateway"] = p["gateway"]
        if not moved:
            continue
        try:
            _call(lb.router, "lb_apply", build_plan(links, lb.mode, lb.main_port,
                                                    failsafe=lb.state == "trial" and _failsafe_ok(lb.router)))
        except Exception:  # noqa: BLE001
            continue
        _forget_status(lb.router)
        lb.links = links
        lb.last_note = f"Gateway changed ({'; '.join(moved)}): NetPilot updated the routes."
        lb.save(update_fields=["links", "last_note", "updated_at"] if hasattr(lb, "updated_at") else ["links", "last_note"])
        audit("network.load_balance_gateway", category="network", target=lb.router, metadata={"changes": moved})
        changed += 1
    return {"updated": changed}


PORT_STEPS = ("lb_port_check", "lb_port_setup", "lb_port_status", "lb_port_restore")


def port_setup(router, user, port):
    """Owner: set up ``port`` for a second internet line (safe mode, like turning load balancing on)."""
    from django.utils import timezone

    from apps.core.audit import audit

    lb = _get(router)
    ps = dict(lb.port_setup or {})
    if ps.get("state") == "trial":
        raise ValueError(f"{ps.get('port')} is still being set up. Keep it or restore it first.")
    port = str(port or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.@<>-]{1,60}", port):
        raise ValueError("Choose the port with the internet cable.")
    if any(l["port"] == port for l in lb.links) and lb.state != "off":
        raise ValueError(f"{port} is already in use for load balancing.")
    check = _call(router, "lb_port_check", port)
    if not check.get("ok"):
        raise ValueError(check.get("reason") or "This port can't be set up.")
    done = _call(router, "lb_port_setup", port)
    now = timezone.now()
    lb.port_setup = {"port": port, "state": "trial", "previous": (done or {}).get("previous") or {"bridge": check.get("bridge", "")},
                     "started_at": now.isoformat(), "expires_at": (now + timezone.timedelta(minutes=TRIAL_MINUTES)).isoformat(),
                     "by": user.pk if user else None, "note": ""}
    lb.save()
    _forget_status(router)
    audit("network.lb_port_setup", category="network", target=router, actor=user, metadata={"port": port, "bridge": check.get("bridge")})
    return overview(router)


def port_status(router):
    """Check the port being set up: did the modem give it an address, and does it clash with the customers?"""
    lb = _get(router)
    ps = dict(lb.port_setup or {})
    if not ps.get("port"):
        return {"status": "none"}
    st = _call(router, "lb_port_status", ps["port"]) or {}
    if st.get("clash"):
        st["advice"] = (f"The modem on {ps['port']} gives out the same addresses as your customer network ({', '.join(st['clash'])}). "
                        "Change the modem's own network (for example to 192.168.8.1) or restore and use another modem.")
    elif st.get("status") == "bound":
        st["advice"] = f"{ps['port']} got {st.get('address')} from the modem (gateway {st.get('gateway')}). Keep the port setup, then tick it."
    else:
        st["advice"] = f"No address from the modem on {ps['port']} yet. Check the cable is plugged into {ps['port']} and the modem is on."
    return st


def port_keep(router, user):
    from apps.core.audit import audit

    lb = _get(router)
    ps = dict(lb.port_setup or {})
    if ps.get("state") != "trial":
        raise ValueError("No port setup is waiting for confirmation.")
    st = port_status(router)
    if st.get("clash"):
        raise ValueError(st["advice"])
    ps.update(state="kept", note="Port setup kept.")
    lb.port_setup = ps
    lb.save()
    audit("network.lb_port_kept", category="network", target=router, actor=user, metadata={"port": ps["port"]})
    return overview(router)


def port_restore(router, user=None, reason=""):
    from apps.core.audit import audit

    lb = _get(router)
    ps = dict(lb.port_setup or {})
    if not ps.get("port"):
        raise ValueError("There's no port setup to restore.")
    if lb.state != "off" and any(l["port"] == ps["port"] for l in lb.links):
        raise ValueError(f"{ps['port']} is in use for load balancing. Turn load balancing off first.")
    _call(router, "lb_port_restore", ps["port"], ps.get("previous") or {})
    ps.update(state="restored", note=reason or "Previous port settings restored.")
    lb.port_setup = ps
    lb.save()
    _forget_status(router)
    audit("network.lb_port_restored", category="network", target=router, actor=user, metadata={"port": ps["port"], "reason": reason})
    return overview(router)


def undo_unconfirmed():
    """Scheduler: turn off load balancing nobody confirmed in time (the Safe Mode promise)."""
    from django.utils import timezone

    from apps.core.alerts import notify_owner

    from .models import LoadBalance

    done = 0
    for lb in LoadBalance.objects.select_related("router").exclude(port_setup={}):
        ps = lb.port_setup or {}
        if ps.get("state") == "trial" and ps.get("expires_at") and ps["expires_at"] < timezone.now().isoformat():
            try:
                port_restore(lb.router, None, f"Restored by itself: nobody kept the port setup within {TRIAL_MINUTES} minutes.")
                notify_owner(f"Port setup undone on {lb.router.name}",
                             f"Nobody kept the setup of {ps.get('port')} within {TRIAL_MINUTES} minutes, so NetPilot put it back on the customer network.",
                             tags="arrows_counterclockwise")
                done += 1
            except Exception as exc:  # noqa: BLE001
                ps["note"] = f"Couldn't restore yet ({str(exc)[:150]}); trying again every minute."
                LoadBalance.objects.filter(pk=lb.pk).update(port_setup=ps)
    for lb in LoadBalance.objects.select_related("router").filter(state="trial", confirm_by__lt=timezone.now()):
        try:
            turn_off(lb.router, None, f"Turned off by itself: nobody confirmed customers could browse within {TRIAL_MINUTES} minutes.")
            notify_owner(f"Load balancing undone on {lb.router.name}",
                         "Nobody confirmed it within 10 minutes, so NetPilot put the router back on its normal internet route.",
                         tags="arrows_counterclockwise")
            done += 1
        except Exception as exc:  # noqa: BLE001 — router unreachable: try again next minute
            LoadBalance.objects.filter(pk=lb.pk).update(last_note=f"Couldn't undo yet ({str(exc)[:200]}); trying again every minute.")
    return {"undone": done}
