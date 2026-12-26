#!/usr/bin/env python3
"""NetPilot edge agent — NetPilot's hands and eyes at a site behind Starlink.

Starlink doesn't give a site its own public address, so the NetPilot server can't reach the site's routers. This
small program runs at the site (inside a RouterOS 7 container on the MikroTik itself, or on a Raspberry Pi / mini-PC
on the same network) and calls OUT to NetPilot every minute:

  * heartbeat — "this site is alive" (if it stops, NetPilot alerts the owner within ~5 minutes);
  * Starlink — dish status from its local gRPC API (192.168.100.1:9200, `starlink-grpc-tools`); only real readings;
  * routers — health, who is online (PPPoE + Wi-Fi), which home logins exist, and per-customer data usage;
  * instructions — NetPilot's reply carries changes to apply (block/unblock a customer, change speed, add or remove
    a Wi-Fi code, sign a device out, update RouterOS, send a settings template). The agent applies them to the router
    and reports each result;
  * site jobs (2.6) — run command lines on the OLT over Telnet/SSH (authorise / remove / restart a fibre box, read its
    signal, find new boxes) and restart or stow the Starlink dish;
  * SNMP (2.6) — reads the wireless links, switches and UPS NetPilot lists (read-only) and sends the readings.

The agent only runs the instructions on its allow-list, only on the routers configured here, and only for the site its
token belongs to.

Configuration (environment variables):
  NETPILOT_API          e.g. https://netpilot-ssoe.onrender.com/api/v1
  NETPILOT_AGENT_TOKEN  token from NOC → Agent tokens (shown once)
  STARLINK_TERMINAL_ID  NetPilot id of the dish at this site (optional)
  STARLINK_DISH         dish gRPC address (default 192.168.100.1:9200)
  MIKROTIK_ROUTERS      JSON list of routers at this site, each {"id": <NetPilot router id>, "host": "...",
                        "user": "...", "password": "...", "port": 8729, "ssl": true}
     or, for one router: NETPILOT_ROUTER_ID + MIKROTIK_HOST / MIKROTIK_USER / MIKROTIK_PASSWORD / MIKROTIK_PORT / MIKROTIK_SSL
  INTERVAL_SECONDS      report interval (default 60)
"""
import json
import logging
import os
import re
import ssl
import sys
import time
import urllib.request
from datetime import datetime, timezone

log = logging.getLogger("netpilot-agent")
logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(message)s")

API = os.environ.get("NETPILOT_API", "").rstrip("/")
TOKEN = os.environ.get("NETPILOT_AGENT_TOKEN", "")
INTERVAL = int(os.environ.get("INTERVAL_SECONDS", "60"))


def collect_starlink():
    terminal = os.environ.get("STARLINK_TERMINAL_ID")
    if not terminal:
        return []
    try:
        import starlink_grpc  # pip install starlink-grpc-tools
    except ImportError:
        log.warning("starlink-grpc-tools not installed; skipping Starlink collection")
        return []
    ctx = starlink_grpc.ChannelContext(target=os.environ.get("STARLINK_DISH", "192.168.100.1:9200"))
    try:
        status, obstruction, _alerts = starlink_grpc.status_data(ctx)
    except starlink_grpc.GrpcError as exc:
        log.error("Starlink dish unreachable: %s", exc)
        return [{"terminal_id": int(terminal), "metrics": {"state": "UNREACHABLE"}}]
    finally:
        ctx.close()
    metrics = {
        "state": status.get("state"),
        "latency_ms": status.get("pop_ping_latency_ms"),
        "packet_loss_percent": round(100 * status["pop_ping_drop_rate"], 2) if status.get("pop_ping_drop_rate") is not None else None,
        "downlink_throughput_bps": status.get("downlink_throughput_bps"),
        "uplink_throughput_bps": status.get("uplink_throughput_bps"),
        "obstruction_percent": round(100 * obstruction["fraction_obstructed"], 2) if obstruction.get("fraction_obstructed") is not None else None,
        "uptime_seconds": status.get("uptime"),
        "snr": status.get("snr"),
    }
    return [{"terminal_id": int(terminal), "metrics": {k: v for k, v in metrics.items() if v is not None}}]


VERSION = "2.9"
ALLOWED = {"upsert_ppp_secret", "set_ppp_secret_disabled", "remove_ppp_secret", "kick_active_session", "ensure_ppp_profile",
           "ensure_hotspot_profile", "upsert_hotspot_user", "remove_hotspot_user", "kick_hotspot_device",
           "replace_policy_rules", "poe_cycle", "add_ip_binding", "remove_ip_binding", "set_hotspot_enabled", "reboot",
           "read_path", "lb_apply", "lb_remove", "apply_tagged", "remove_walled_garden", "replace_dns_rules", "lb_port_setup", "lb_port_restore", "lb_keep", "run_script", "check_update",
           "install_update", "routerboard_upgrade"}
SITE_ALLOWED = {"olt_cli", "starlink_reboot", "starlink_stow", "starlink_unstow"}
READABLE = {"ip/pool", "ip/address", "ip/dhcp-server/lease", "ip/arp", "ip/route", "ip/neighbor", "ip/firewall/nat",
            "ppp/active", "ppp/secret", "ppp/profile", "ip/hotspot", "ip/hotspot/active", "ip/hotspot/user",
            "ip/hotspot/ip-binding", "ip/hotspot/host", "queue/simple", "queue/tree", "interface", "interface/bridge",
            "interface/bridge/port", "interface/wireless", "interface/wifi", "file", "user", "log", "system/resource",
            "system/routerboard", "system/health", "ip/dns", "radius"}
WATCH = {}  # router id -> access point addresses NetPilot asked us to ping (from its last reply)


def router_configs():
    raw = os.environ.get("MIKROTIK_ROUTERS")
    if raw:
        return [r for r in json.loads(raw) if r.get("id") and r.get("host")]
    if os.environ.get("MIKROTIK_HOST") and os.environ.get("NETPILOT_ROUTER_ID"):
        return [{"id": int(os.environ["NETPILOT_ROUTER_ID"]), "host": os.environ["MIKROTIK_HOST"],
                 "user": os.environ.get("MIKROTIK_USER", ""), "password": os.environ.get("MIKROTIK_PASSWORD", ""),
                 "port": int(os.environ.get("MIKROTIK_PORT", "8729")),
                 "ssl": os.environ.get("MIKROTIK_SSL", "true").lower() == "true"}]
    return []


class Router:
    """The same RouterOS calls NetPilot uses when it can reach a router directly."""

    def __init__(self, cfg):
        from librouteros import connect

        kwargs = {"host": cfg["host"], "username": cfg.get("user", ""), "password": cfg.get("password", ""),
                  "port": int(cfg.get("port", 8729)), "timeout": 10}
        if cfg.get("ssl", True):
            c = ssl.create_default_context()
            if not cfg.get("ssl_verify", False):  # RouterOS normally uses a self-signed certificate on the LAN
                c.check_hostname, c.verify_mode = False, ssl.CERT_NONE
            kwargs["ssl_wrapper"] = lambda sock: c.wrap_socket(sock, server_hostname=cfg["host"])
        self.api = connect(**kwargs)

    def close(self):
        try:
            self.api.close()
        except Exception:  # noqa: BLE001
            pass

    def p(self, *parts):
        return self.api.path(*parts)

    @staticmethod
    def find(path, **match):
        for row in path:
            if all(str(row.get(k)) == str(v) for k, v in match.items()):
                return row
        return None

    # ---- report
    def snapshot(self):
        res = next(iter(self.p("system", "resource")))
        total, free = int(res.get("total-memory", 0)), int(res.get("free-memory", 0))
        return {
            "identity": next(iter(self.p("system", "identity")))["name"],
            "resources": {"cpu_load": float(res.get("cpu-load", 0)), "uptime": res.get("uptime"), "version": res.get("version"),
                          "memory_used_percent": round(100 * (total - free) / total, 1) if total else None,
                          "board": res.get("board-name")},
            "interfaces": [{"name": i.get("name"), "type": i.get("type"), "running": bool(i.get("running")),
                            "disabled": bool(i.get("disabled")), "rx_bytes": int(i.get("rx-byte", 0)),
                            "tx_bytes": int(i.get("tx-byte", 0))} for i in self.p("interface")],
            "ppp_active": [{"name": a.get("name"), "address": a.get("address"), "caller_id": a.get("caller-id"),
                            "uptime": a.get("uptime")} for a in self.p("ppp", "active")],
            "ppp_secrets": {s.get("name"): {"profile": s.get("profile"),
                                            "disabled": str(s.get("disabled")).lower() in ("true", "yes")}
                            for s in self.p("ppp", "secret")},
            "hotspot_active": self._hotspot_active(),
            "hotspot_free": self._hotspot_free(),
            "hotspot_guard": self._hotspot_guard(),
            "wifi_clients": self._wifi_clients(),
            "pings": self._pings(WATCH.get(str(self.cfg["id"]), [])),
            "lb": self._lb(),
        }

    def _lb(self):
        try:
            port_status = {}
            for d in self.p("ip", "dhcp-client"):
                if str(d.get("comment") or "") == PORT_TAG and d.get("interface"):
                    port_status[d["interface"]] = routeros_port_status(self.p, d["interface"])
            return {"ports": routeros_ports(self.p), "port_status": port_status, "version": 3,
                    "status": routeros_status(self.p, ping=self._lb_ping)}
        except Exception as exc:  # noqa: BLE001 — never lose the whole report over this
            log.warning("load-balance reading failed: %s", exc)
            return {"ports": [], "status": {"installed": False, "tables": {}, "pings": {}}, "error": str(exc)[:200]}

    def _lb_ping(self, address):
        r = self._pings([address]).get(address)
        if r is None:
            raise ValueError("no reply")
        return r

    def lb_port_setup(self, port):
        check = routeros_port_check(self.p, port)  # checked again here, on the router, before changing anything
        if not check.get("ok"):
            raise RuntimeError(check.get("reason") or "This port can't be set up.")
        routeros_port_setup(self.p, port)
        return f"{port} taken off {check.get('bridge') or 'its bridge'}; asking the modem for an address"

    def lb_port_restore(self, port, previous):
        routeros_port_restore(self.p, port, previous)
        return f"{port} restored"

    def lb_apply(self, plan):
        return f"{routeros_apply(self.p, plan)} load-balance entries"

    def lb_remove(self):
        return f"{routeros_remove(self.p)} load-balance entries removed"

    def lb_keep(self):
        return f"{routeros_keep(self.p)} safe-mode timer removed"

    def apply_tagged(self, tag, plan):
        return f"{routeros_apply_tagged(self.p, tag, plan)} {tag} entries"

    def _wifi_clients(self):
        rows = []
        for path in (("interface", "wifi", "registration-table"), ("caps-man", "registration-table")):
            try:
                rows += [{"interface": r.get("interface", ""), "mac": r.get("mac-address", ""),
                          "signal": r.get("signal") or r.get("rx-signal")} for r in self.p(*path)]
            except Exception:  # noqa: BLE001 — that Wi-Fi package isn't on this router
                continue
        return rows

    def _pings(self, addresses):
        """Access points NetPilot asked us to watch: can this router reach them, and how fast."""
        out = {}
        for ip in addresses[:100]:
            try:
                rows = list(self.api("/ping", address=ip, count="2"))
                got = [r for r in rows if r.get("time") or r.get("received")]
                times = [float(str(r.get("time", "0ms")).split("ms")[0] or 0) for r in rows if r.get("time")]
                out[ip] = {"sent": 2, "received": len(got), "loss_percent": round(100 * (2 - len(got)) / 2, 1),
                           "avg_ms": round(sum(times) / len(times), 1) if times else None}
            except Exception as exc:  # noqa: BLE001
                out[ip] = {"sent": 2, "received": 0, "loss_percent": 100.0, "avg_ms": None, "error": str(exc)[:80]}
        return out

    def _hotspot_active(self):
        try:
            return [{"user": a.get("user"), "address": a.get("address"), "mac": a.get("mac-address"), "uptime": a.get("uptime"),
                     "bytes_in": int(a.get("bytes-in", 0)), "bytes_out": int(a.get("bytes-out", 0))}
                    for a in self.p("ip", "hotspot", "active")]
        except Exception:  # noqa: BLE001 — router without a hotspot
            return []

    def _hotspot_free(self):
        """Devices bypassed on the hotspot and logins NetPilot didn't make: NetPilot flags anything not approved."""
        out = {"bypassed": [], "local_users": []}
        try:
            out["bypassed"] = [{"mac": str(b.get("mac-address") or "").upper(), "address": b.get("address") or "",
                                "comment": b.get("comment") or ""}
                               for b in self.p("ip", "hotspot", "ip-binding") if b.get("type") == "bypassed"
                               and str(b.get("disabled")).lower() not in ("true", "yes")]
            out["local_users"] = [u.get("name") for u in self.p("ip", "hotspot", "user")
                                  if u.get("name") and u.get("name") != "default-trial"
                                  and not str(u.get("comment") or "").startswith("NetPilot")]
        except Exception:  # noqa: BLE001 — router without a hotspot
            pass
        return out

    def _hotspot_guard(self):
        """The hotspot setup as it is now: sign-in page on or off, free websites, address (DHCP) servers.
        NetPilot uses it to spot free-internet holes and a router that was reset."""
        def rows(*p):
            try:
                return list(self.p(*p))
            except Exception:  # noqa: BLE001
                return None

        def off(r):
            return str(r.get("disabled")).lower() in ("true", "yes")

        ident = rows("system", "identity")
        servers, walled, walled_ip, dhcp = (rows("ip", "hotspot"), rows("ip", "hotspot", "walled-garden"),
                                            rows("ip", "hotspot", "walled-garden", "ip"), rows("ip", "dhcp-server"))
        out = {"identity": (ident[0].get("name") if ident else "") or "",
               "servers": None if servers is None else [{"name": r.get("name") or "", "interface": r.get("interface") or "",
                                                         "disabled": off(r)} for r in servers],
               "walled": None if walled is None and walled_ip is None else [],
               "dhcp": None if dhcp is None else [{"name": r.get("name") or "", "interface": r.get("interface") or "",
                                                   "disabled": off(r)} for r in dhcp]}
        for kind, rs in (("web", walled), ("ip", walled_ip)):
            for r in rs or []:
                if off(r) or str(r.get("action") or "allow").lower() in ("deny", "reject", "drop"):
                    continue
                host = r.get("dst-host") or r.get("dst-address") or ""
                if host:
                    out["walled"].append({"host": str(host), "kind": kind, "comment": r.get("comment") or ""})
        return out

    def remove_walled_garden(self, hosts):
        drop = {str(h).lower() for h in hosts}
        n = 0
        for parts in (("ip", "hotspot", "walled-garden"), ("ip", "hotspot", "walled-garden", "ip")):
            try:
                path = self.p(*parts)
                for r in list(path):
                    if str(r.get("dst-host") or r.get("dst-address") or "").lower() in drop:
                        path.remove(r[".id"])
                        n += 1
            except Exception:  # noqa: BLE001
                continue
        return f"{n} removed"

    def usage(self, rid, last, now):
        out = []
        active = {a["name"] for a in self.p("ppp", "active")}
        for iface in self.p("interface"):
            name = iface.get("name", "")
            if not name.startswith("<pppoe-"):
                continue
            user = name[len("<pppoe-"):-1]
            if user not in active:
                continue
            # RouterOS counts from the router's side: rx = customer upload, tx = customer download.
            rx, tx = int(iface.get("rx-byte", 0)), int(iface.get("tx-byte", 0))
            prev = _counters.get((rid, user))
            _counters[(rid, user)] = (rx, tx)
            if prev and last and rx >= prev[0] and tx >= prev[1]:
                out.append({"username": user, "period_start": last.isoformat(), "period_end": now.isoformat(),
                            "bytes_in": tx - prev[1], "bytes_out": rx - prev[0]})
        return out

    # ---- instructions
    def ensure_ppp_profile(self, name, rate_limit, local_address=None, remote_pool=None):
        path, data = self.p("ppp", "profile"), {"rate-limit": rate_limit, "only-one": "yes"}  # one connection per login
        if local_address:
            data["local-address"] = local_address
        if remote_pool:
            data["remote-address"] = remote_pool
        row = self.find(path, name=name)
        path.update(**{".id": row[".id"], **data}) if row else path.add(name=name, **data)
        return "profile ready"

    def upsert_ppp_secret(self, username, password, profile, remote_address=None, disabled=False, comment=""):
        path = self.p("ppp", "secret")
        data = {"password": password, "profile": profile, "service": "pppoe", "disabled": "yes" if disabled else "no",
                "comment": (comment or "")[:200]}
        if remote_address:
            data["remote-address"] = remote_address
        row = self.find(path, name=username)
        path.update(**{".id": row[".id"], **data}) if row else path.add(name=username, **data)
        return "login saved"

    def set_ppp_secret_disabled(self, username, disabled):
        path = self.p("ppp", "secret")
        row = self.find(path, name=username)
        if not row:
            raise RuntimeError(f"login {username} not found on the router")
        path.update(**{".id": row[".id"], "disabled": "yes" if disabled else "no"})
        return "blocked" if disabled else "unblocked"

    def remove_ppp_secret(self, username):
        path = self.p("ppp", "secret")
        row = self.find(path, name=username)
        if row:
            path.remove(row[".id"])
        return "removed"

    def kick_active_session(self, username):
        path = self.p("ppp", "active")
        row = self.find(path, name=username)
        if row:
            path.remove(row[".id"])
        return "signed out" if row else "not online"

    def ensure_hotspot_profile(self, name, rate_limit, shared_users=1, address_list=None):
        path = self.p("ip", "hotspot", "user", "profile")
        data = {"rate-limit": rate_limit, "shared-users": str(shared_users)}
        if address_list:
            data["address-list"] = address_list
        row = self.find(path, name=name)
        path.update(**{".id": row[".id"], **data}) if row else path.add(name=name, **data)
        return "profile ready"

    def upsert_hotspot_user(self, username, password, profile, limit_uptime=None, comment="", limit_bytes=None):
        path = self.p("ip", "hotspot", "user")
        data = {"password": password, "profile": profile, "comment": (comment or "")[:200]}
        if limit_uptime:
            data["limit-uptime"] = limit_uptime
        if limit_bytes:
            data["limit-bytes-total"] = str(int(limit_bytes))
        row = self.find(path, name=username)
        path.update(**{".id": row[".id"], **data}) if row else path.add(name=username, **data)
        return "code saved"

    def remove_hotspot_user(self, username):
        path = self.p("ip", "hotspot", "user")
        row = self.find(path, name=username)
        if row:
            path.remove(row[".id"])
        active = self.p("ip", "hotspot", "active")
        for a in list(active):
            if a.get("user") == username:
                active.remove(a[".id"])
        return "removed"

    def kick_hotspot_device(self, mac):
        active, n = self.p("ip", "hotspot", "active"), 0
        for a in list(active):
            if str(a.get("mac-address", "")).upper() == str(mac).upper():
                active.remove(a[".id"])
                n += 1
        return f"{n} device(s) signed out"

    def add_ip_binding(self, mac, comment=""):
        path, mac = self.p("ip", "hotspot", "ip-binding"), str(mac).upper()
        row = self.find(path, **{"mac-address": mac})
        data = {"type": "bypassed", "comment": (comment or "NetPilot device pass")[:200], "disabled": "no"}
        path.update(**{".id": row[".id"], **data}) if row else path.add(**{"mac-address": mac, **data})
        return "device pass on"

    def remove_ip_binding(self, mac):
        path, n = self.p("ip", "hotspot", "ip-binding"), 0
        for b in list(path):
            if str(b.get("mac-address", "")).upper() == str(mac).upper():
                path.remove(b[".id"])
                n += 1
        return f"{n} removed"

    def set_hotspot_enabled(self, enabled):
        path = self.p("ip", "hotspot")
        for h in list(path):
            path.update(**{".id": h[".id"], "disabled": "no" if enabled else "yes"})
        return "hotspot on" if enabled else "hotspot off"

    def reboot(self):
        try:
            tuple(self.api("/system/reboot"))
        except Exception:  # noqa: BLE001 — the connection drops while it restarts
            pass
        return "rebooting"

    def read_path(self, path):
        """Read-only view NetPilot asked for (passwords and keys are blanked before sending)."""
        path = str(path).strip("/")
        if path not in READABLE:
            raise ValueError("not readable")
        rows = []
        for r in list(self.p(*path.split("/")))[:500]:
            rows.append({k: ("****" if any(x in k for x in ("password", "secret", "passphrase", "key", "pre-shared")) else v)
                         for k, v in dict(r).items() if not k.startswith(".")})
        return json.dumps(rows, default=str)

    # ---- upkeep: the same RouterOS steps as NetPilot's apps/network/routeros_jobs.py (keep them in step)
    def run_script(self, job_id, source):
        name = f"netpilot-job-{job_id}"
        wrapped = [":local npFailed 0"]
        for line in str(source).splitlines():
            s = line.strip()
            if s and not s.startswith("#"):
                wrapped.append(":do {" + s + "} on-error={:set npFailed ($npFailed + 1)}")
        wrapped.append(':log info ("NetPilot job ' + str(job_id) + ' finished, failed lines: " . $npFailed)')
        scripts = self.p("system", "script")
        for old in list(scripts):
            if old.get("name") == name:
                scripts.remove(old[".id"])
        scripts.add(name=name, source="\n".join(wrapped), policy="read,write,test")
        try:
            row = next(r for r in scripts if r.get("name") == name)
            tuple(self.api("/system/script/run", **{".id": row[".id"]}))
        finally:
            for old in list(scripts):
                if old.get("name") == name:
                    scripts.remove(old[".id"])
        return f"{len(wrapped) - 2} line(s) sent; see the router's log for any that failed"

    def check_update(self, channel="stable"):
        upd = self.p("system", "package", "update")
        row = next(iter(upd), {})
        if row.get("channel") != channel:
            upd.update(channel=channel)
        try:
            tuple(self.api("/system/package/update/check-for-updates"))
        except Exception:  # noqa: BLE001
            pass
        row = next(iter(self.p("system", "package", "update")), {})
        rb = next(iter(self.p("system", "routerboard")), {})
        return json.dumps({"installed": row.get("installed-version"), "latest": row.get("latest-version"), "status": row.get("status"),
                           "channel": row.get("channel"), "firmware": rb.get("current-firmware"),
                           "firmware_latest": rb.get("upgrade-firmware")})

    def install_update(self):
        try:
            tuple(self.api("/system/package/update/install"))
        except Exception:  # noqa: BLE001 — the router restarts
            pass
        return "installing; the router restarts by itself (2-5 minutes)"

    def routerboard_upgrade(self):
        tuple(self.api("/system/routerboard/upgrade"))
        try:
            tuple(self.api("/system/reboot"))
        except Exception:  # noqa: BLE001
            pass
        return "firmware upgraded; restarting to finish"

    def poe_cycle(self, port):
        """Restart the device this PoE port powers (an access point): power off 5 s, then back on."""
        eth = self.p("interface", "ethernet")
        row = next((r for r in eth if r.get("name") == port), None)
        if row is None:
            raise ValueError(f"port {port} not found")
        eth.update(**{".id": row[".id"], "poe-out": "off"})
        time.sleep(5)
        eth.update(**{".id": row[".id"], "poe-out": "auto-on"})
        return f"{port} power-cycled"

    def replace_dns_rules(self, tag, rules):
        """Family content filter: the listed devices' DNS lookups go to a family-safe resolver."""
        path = self.p("ip", "firewall", "nat")
        for row in list(path):
            if str(row.get("comment", "")).startswith(tag):
                path.remove(row[".id"])
        for r in rules:
            for proto in ("udp", "tcp"):
                path.add(chain="dstnat", **{"src-mac-address": r["mac"], "protocol": proto, "dst-port": "53",
                                            "action": "dst-nat", "to-addresses": r["dns"], "to-ports": "53",
                                            "comment": f"{tag} {r.get('comment', '')}"[:200]})
        return f"{len(rules)} device(s)"

    def replace_policy_rules(self, tag, rules):
        path = self.p("ip", "firewall", "filter")
        for row in list(path):
            if str(row.get("comment", "")).startswith(tag):
                path.remove(row[".id"])
        for r in rules:
            data = {"chain": "forward", "src-mac-address": r["mac"], "action": "drop", "comment": f"{tag} {r.get('comment', '')}"[:200]}
            if r.get("time"):
                data["time"] = r["time"]
            path.add(**data)
        return f"{len(rules)} rule(s)"



# ---- load balancing: the same RouterOS steps as NetPilot's apps/network/loadbalance.py (keep them in step)
LB_TAG = "NetPilot LB"
LB_PATHS = ["system/scheduler", "ip/route", "ip/firewall/mangle", "ip/firewall/nat", "ip/firewall/address-list", "interface/list/member",
            "interface/list", "routing/table"]
LB_WAN_TYPES = {"ether", "vlan", "pppoe-out", "lte", "sfp", "l2tp-out", "sstp-out", "ovpn-out", "wg"}


def _truthy(v):
    return v is True or str(v).lower() in ("true", "yes")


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
        if kind not in LB_WAN_TYPES or not name:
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
    for path in LB_PATHS:
        rows = p(*path.split("/"))
        for row in list(rows):
            if str(row.get("comment") or "") == LB_TAG and not _truthy(row.get("dynamic")):
                rows.remove(row[".id"])
                n += 1
    return n


def routeros_keep(p):
    """Kept: remove only the router-side safe-mode timer."""
    rows, n = p("system", "scheduler"), 0
    for row in list(rows):
        if str(row.get("comment") or "") == LB_TAG:
            rows.remove(row[".id"])
            n += 1
    return n


def routeros_apply(p, plan):
    """Replace NetPilot's load-balance entries with ``plan``. On any error, what was added is removed again."""
    if any(row["path"] not in LB_PATHS for row in plan):
        raise ValueError("NetPilot only changes routes, marks, NAT and lists for load balancing.")
    routeros_remove(p)
    try:
        for row in plan:
            p(*row["path"].split("/")).add(**row["data"])
    except Exception:
        routeros_remove(p)
        raise
    return len(plan)


# ---- 'Set up this port' (same steps as NetPilot's loadbalance.py)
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


def routeros_status(p, ping=None):
    """Which link each table is using right now, from the router's own route checks, plus a ping through each link."""
    routes = [r for r in p("ip", "route") if str(r.get("comment") or "") == LB_TAG and r.get("dst-address") == "0.0.0.0/0"]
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



# ---- app-only / social rules: the same steps as NetPilot's apps/network/tagged.py (keep them in step)
TAGGED_ALLOWED = ("ip/firewall/address-list", "ip/firewall/filter")


def routeros_remove_tagged(p, tag):
    n = 0
    for path in TAGGED_ALLOWED:
        rows = p(*path.split("/"))
        for row in list(rows):
            if str(row.get("comment") or "").startswith(tag) and not _truthy(row.get("dynamic")):
                rows.remove(row[".id"])
                n += 1
    return n


def routeros_apply_tagged(p, tag, plan):
    """Replace every entry whose comment starts with ``tag`` by ``plan`` ([{path, data, top?}]). Filter rules marked
    ``top`` go above the router's own forward rules, so an earlier "accept" can't let traffic past them."""
    if any(r["path"] not in TAGGED_ALLOWED for r in plan):
        raise ValueError("NetPilot only changes address lists and filter rules here.")
    routeros_remove_tagged(p, tag)
    try:
        for row in plan:
            data = dict(row["data"])
            data["comment"] = f"{tag} {data.get('comment', '')}".strip()[:200]
            path = p(*row["path"].split("/"))
            if row.get("top"):
                first = next((r for r in path if r.get("chain") == data.get("chain") and not _truthy(r.get("dynamic"))
                              and not str(r.get("comment") or "").startswith(tag)), None)
                if first is not None:
                    data["place-before"] = first[".id"]
            path.add(**data)
    except Exception:
        routeros_remove_tagged(p, tag)
        raise
    return len(plan)


_counters = {}
_last_poll = None


def survey():
    """Read every router at the site. Returns (router reports, usage, errors)."""
    global _last_poll
    now = datetime.now(timezone.utc)
    reports, usage, errors = [], [], []
    for cfg in router_configs():
        try:
            r = Router(cfg)
            try:
                reports.append({"router_id": cfg["id"], "ok": True, **r.snapshot()})
                usage += r.usage(cfg["id"], _last_poll, now)
            finally:
                r.close()
        except Exception as exc:  # noqa: BLE001
            log.error("router %s unreachable: %s", cfg.get("host"), exc)
            reports.append({"router_id": cfg["id"], "ok": False, "error": str(exc)[:200]})
            errors.append(f"router {cfg['id']}: {exc}"[:200])
    _last_poll = now
    return reports, usage, errors


def apply(commands):
    """Run NetPilot's instructions on the right router; one result per instruction."""
    cfgs = {c["id"]: c for c in router_configs()}
    results, open_routers = [], {}
    try:
        for cmd in commands:
            rid, action = cmd.get("router_id"), cmd.get("action")
            if action not in ALLOWED:
                results.append({"id": cmd.get("id"), "ok": False, "error": f"action {action} not allowed"})
                continue
            if rid not in cfgs:
                results.append({"id": cmd.get("id"), "ok": False, "error": f"router {rid} isn't configured on this agent"})
                continue
            try:
                if rid not in open_routers:
                    open_routers[rid] = Router(cfgs[rid])
                detail = getattr(open_routers[rid], action)(*cmd.get("args", []), **cmd.get("kwargs", {}))
                results.append({"id": cmd["id"], "ok": True, "detail": str(detail)})
            except Exception as exc:  # noqa: BLE001
                results.append({"id": cmd["id"], "ok": False, "error": str(exc)[:200]})
    finally:
        for r in open_routers.values():
            r.close()
    return results


# ---- jobs for the site itself (not a router): OLT command lines and the Starlink dish
def olt_cli(args):
    from clirun import run

    ok, out = run(args["host"], args.get("port", 23), args.get("protocol", "telnet"), args.get("username", ""),
                  args.get("password", ""), args.get("lines") or [], enable_password=args.get("enable_password", ""))
    return ok, out


def starlink_job(action, args):
    """Restart / stow / unstow through the dish's local gRPC API (as starlink-grpc-tools' dish_control.py does)."""
    import grpc
    from yagrc import reflector as yagrc_reflector  # installed with starlink-grpc-tools

    reflector = yagrc_reflector.GrpcReflectionClient()
    with grpc.insecure_channel(f"{args.get('dish') or '192.168.100.1'}:9200") as channel:
        reflector.load_protocols(channel, symbols=["SpaceX.API.Device.Device"])
        stub = reflector.service_stub_class("SpaceX.API.Device.Device")(channel)
        request_class = reflector.message_class("SpaceX.API.Device.Request")
        if action == "starlink_reboot":
            stub.Handle(request_class(reboot={}), timeout=10)
            return True, "dish restarting (back in 2-5 minutes)"
        unstow = action == "starlink_unstow"
        stub.Handle(request_class(dish_stow={"unstow": True} if unstow else {}), timeout=10)
        return True, "dish unstowed (back to work)" if unstow else "dish stowing (lying flat)"


def apply_site(commands):
    results = []
    for cmd in commands:
        action, args = cmd.get("action"), cmd.get("args") or {}
        if action not in SITE_ALLOWED:
            results.append({"id": cmd.get("id"), "ok": False, "error": f"action {action} not allowed"})
            continue
        try:
            ok, detail = olt_cli(args) if action == "olt_cli" else starlink_job(action, args)
            results.append({"id": cmd["id"], "ok": bool(ok), "detail": str(detail)[-15000:]})
        except Exception as exc:  # noqa: BLE001
            results.append({"id": cmd["id"], "ok": False, "error": str(exc)[:300]})
    return results


SNMP_WATCH = []  # devices NetPilot asked us to read (wireless links, switches, UPS), from its last reply


def read_snmp():
    """Read every device on the watch list (read-only SNMP v2c)."""
    from snmp import SnmpClient

    out = []
    for d in SNMP_WATCH[:100]:
        try:
            c = SnmpClient(d["host"], d.get("port", 161), d.get("community", "public"), timeout=2)
            got = {}
            names = list((d.get("get") or {}).items())
            for i in range(0, len(names), 10):
                chunk = names[i:i + 10]
                try:
                    ans = c.get(*[o for _, o in chunk])
                except Exception:  # noqa: BLE001 — some devices refuse a request with an unknown OID: ask one by one
                    ans = {}
                    for _, o in chunk:
                        try:
                            ans.update(c.get(o))
                        except Exception:  # noqa: BLE001
                            pass
                got.update({n: ans[o] for n, o in chunk if ans.get(o) is not None})
            if not got:
                raise ValueError("no answer (check the SNMP community / that SNMP is on)")
            walks = {n: [v for _, v in c.walk(o, limit=512)] for n, o in (d.get("walk") or {}).items()}
            out.append({"id": d["id"], "ok": True, "get": got, "walk": walks})
        except Exception as exc:  # noqa: BLE001
            out.append({"id": d.get("id"), "ok": False, "error": str(exc)[:200]})
    return out


def push(payload):
    req = urllib.request.Request(f"{API}/network/ingest/", data=json.dumps(payload).encode(), method="POST",
                                 headers={"Authorization": f"Agent {TOKEN}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def main():
    if not API or not TOKEN:
        sys.exit("NETPILOT_API and NETPILOT_AGENT_TOKEN are required")
    import socket

    log.info("NetPilot edge agent %s started; reporting to %s every %ss", VERSION, API, INTERVAL)
    results, site_results = [], []
    while True:
        reports, usage, errors = survey()
        payload = {"heartbeat": {"version": VERSION, "host": socket.gethostname(), "errors": errors},
                   "starlink": collect_starlink(), "usage": usage, "routers": reports, "results": results,
                   "site_results": site_results, "snmp": read_snmp()}
        try:
            reply = push(payload)
            results, site_results = [], []
            WATCH.clear()
            WATCH.update({str(k): [str(a) for a in v][:100] for k, v in (reply.get("watch") or {}).items()})
            SNMP_WATCH[:] = [d for d in (reply.get("snmp_watch") or []) if isinstance(d, dict) and d.get("host")]
            commands, site = reply.get("commands") or [], reply.get("site_commands") or []
            # Apply instructions straight away and report back at once, so a block or reconnection takes seconds.
            while commands or site:
                log.info("applying %d instruction(s), %d site job(s)", len(commands), len(site))
                done, site_done = apply(commands), apply_site(site)
                reply = push({"heartbeat": payload["heartbeat"], "results": done, "site_results": site_done})
                commands, site = reply.get("commands") or [], reply.get("site_commands") or []
        except Exception as exc:  # noqa: BLE001 — no internet: keep results and try again next cycle
            log.error("report failed (will retry): %s", exc)
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
