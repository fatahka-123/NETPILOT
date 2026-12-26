"""
MikroTik RouterOS API integration.

RouterOSClient talks to real routers over the RouterOS API (TLS on 8729 by default)
using librouteros. DemoRouterClient is used when MIKROTIK mode is "demo": it keeps
state in the database, returns plausible values and marks everything ``simulated``
so the UI never presents it as real network data.

Router-side prerequisites (documented in docs/NETWORK_INTEGRATION.md):
  /ip service set api-ssl disabled=no certificate=<cert>
  /user group add name=netpilot policy=read,write,api,!ftp,!ssh,!telnet,!winbox,!web,!sniff,!sensitive
  /user add name=netpilot group=netpilot password=<strong secret>
"""
import hashlib
import math
import ssl
import time

from django.conf import settings

from apps.core.exceptions import IntegrationError
from apps.core.integrations import integration_mode, logged_call


class BaseRouterClient:
    simulated = False

    def __init__(self, router):
        self.router = router

    # interface for provisioning & monitoring --------------------------------
    def identity(self): ...
    def resources(self): ...
    def interfaces(self): ...
    def active_ppp(self): ...
    def ensure_ppp_profile(self, name, rate_limit, local_address=None, remote_pool=None): ...
    def upsert_ppp_secret(self, username, password, profile, remote_address=None, disabled=False, comment=""): ...
    def set_ppp_secret_disabled(self, username, disabled): ...
    def remove_ppp_secret(self, username): ...
    def get_ppp_secret(self, username): ...
    def kick_active_session(self, username): ...
    def ensure_hotspot_profile(self, name, rate_limit, shared_users=1, address_list=None): ...
    def upsert_hotspot_user(self, username, password, profile, limit_uptime=None, comment="", limit_bytes=None): ...
    def remove_hotspot_user(self, username): ...
    def active_hotspot(self): ...
    def kick_hotspot_device(self, mac): ...
    def hotspot_free_access(self): ...
    def ping(self, address, count=4): ...
    def dhcp_leases(self): ...
    def wifi_clients(self): ...
    def poe_cycle(self, port): ...
    def add_ip_binding(self, mac, comment=""): ...
    def remove_ip_binding(self, mac): ...
    def set_hotspot_enabled(self, enabled): ...
    def hotspot_guard_state(self): ...
    def remove_walled_garden(self, hosts): ...
    def reboot(self): ...
    def read_path(self, path): ...
    def replace_policy_rules(self, tag, rules): ...
    def replace_dns_rules(self, tag, rules): ...
    def ensure_nat_forward(self, comment, dst_port, to_address, to_port, protocol="udp"): ...
    def lb_ports(self): ...
    def lb_apply(self, plan): ...
    def lb_remove(self): ...
    def lb_keep(self): ...
    def lb_failsafe_ok(self): return {"ok": False}
    def lb_status(self): ...
    def lb_port_check(self, port): ...
    def lb_port_setup(self, port): ...
    def lb_port_status(self, port): ...
    def lb_port_restore(self, port, previous): ...
    def apply_tagged(self, tag, plan): ...
    def run_script(self, job_id, source): ...
    def check_update(self, channel="stable"): ...
    def install_update(self): ...
    def routerboard_upgrade(self): ...


class RouterOSClient(BaseRouterClient):
    def __init__(self, router, host=None, username=None, password=None, port=None, use_ssl=None):
        super().__init__(router)
        self.host = host or router.host
        self.username = username or router.api_username
        self.password = password if password is not None else router.api_password
        self.port = port or router.api_port
        self.use_ssl = router.use_ssl if use_ssl is None else use_ssl
        self._api = None

    def _connect(self):
        if self._api is not None:
            return self._api
        try:
            from librouteros import connect

            kwargs = {"host": self.host, "username": self.username, "password": self.password, "port": self.port,
                      "timeout": settings.MIKROTIK["TIMEOUT"]}
            if self.use_ssl:
                ctx = ssl.create_default_context()
                # RouterOS commonly uses self-signed certs; pin via CA file if provided.
                ca = getattr(settings, "MIKROTIK_CA_FILE", None)
                if ca:
                    ctx.load_verify_locations(ca)
                else:
                    ctx.check_hostname = False
                    ctx.verify_mode = ssl.CERT_NONE
                kwargs["ssl_wrapper"] = lambda sock: ctx.wrap_socket(sock, server_hostname=self.host)
            self._api = connect(**kwargs)
            return self._api
        except Exception as exc:  # noqa: BLE001
            raise IntegrationError(f"Cannot connect to router {self.router}: {exc}", kind="mikrotik") from exc

    def _path(self, *parts):
        return self._connect().path(*parts)

    def _find(self, path, **match):
        for row in path:
            if all(str(row.get(k)) == str(v) for k, v in match.items()):
                return row
        return None

    def close(self):
        if self._api is not None:
            try:
                self._api.close()
            finally:
                self._api = None

    def identity(self):
        return next(iter(self._path("system", "identity")))["name"]

    def resources(self):
        r = next(iter(self._path("system", "resource")))
        total, free = int(r.get("total-memory", 0)), int(r.get("free-memory", 0))
        return {"cpu_load": float(r.get("cpu-load", 0)), "memory_used_percent": round(100 * (total - free) / total, 1) if total else None,
                "uptime": r.get("uptime"), "version": r.get("version"), "board": r.get("board-name"), "simulated": False}

    def interfaces(self):
        return [{"name": i.get("name"), "type": i.get("type"), "mac": i.get("mac-address", ""),
                 "running": bool(i.get("running")), "disabled": bool(i.get("disabled")),
                 "rx_bytes": int(i.get("rx-byte", 0)), "tx_bytes": int(i.get("tx-byte", 0)),
                 "rx_errors": int(i.get("rx-error", 0)), "tx_errors": int(i.get("tx-error", 0))}
                for i in self._path("interface")]

    def active_ppp(self):
        return [{"name": a.get("name"), "address": a.get("address"), "caller_id": a.get("caller-id"),
                 "uptime": a.get("uptime")} for a in self._path("ppp", "active")]

    def ensure_ppp_profile(self, name, rate_limit, local_address=None, remote_pool=None):
        path = self._path("ppp", "profile")
        existing = self._find(path, name=name)
        data = {"rate-limit": rate_limit, "only-one": "yes"}  # one connection per home login: no sharing with neighbours
        if local_address:
            data["local-address"] = local_address
        if remote_pool:
            data["remote-address"] = remote_pool
        if existing:
            path.update(**{".id": existing[".id"], **data})
            return {"updated": name}
        path.add(name=name, **data)
        return {"created": name}

    def upsert_ppp_secret(self, username, password, profile, remote_address=None, disabled=False, comment=""):
        path = self._path("ppp", "secret")
        data = {"password": password, "profile": profile, "service": "pppoe", "disabled": "yes" if disabled else "no",
                "comment": comment[:200]}
        if remote_address:
            data["remote-address"] = remote_address
        existing = self._find(path, name=username)
        if existing:
            path.update(**{".id": existing[".id"], **data})
            return {"updated": username}
        path.add(name=username, **data)
        return {"created": username}

    def set_ppp_secret_disabled(self, username, disabled):
        path = self._path("ppp", "secret")
        existing = self._find(path, name=username)
        if not existing:
            raise IntegrationError(f"PPP secret {username} not found on {self.router}", kind="mikrotik", retryable=False)
        path.update(**{".id": existing[".id"], "disabled": "yes" if disabled else "no"})
        return {"disabled": disabled}

    def remove_ppp_secret(self, username):
        path = self._path("ppp", "secret")
        existing = self._find(path, name=username)
        if existing:
            path.remove(existing[".id"])
        return {"removed": bool(existing)}

    def get_ppp_secret(self, username):
        row = self._find(self._path("ppp", "secret"), name=username)
        if not row:
            return None
        return {"profile": row.get("profile"), "disabled": str(row.get("disabled")).lower() in ("true", "yes"),
                "remote_address": row.get("remote-address")}

    def kick_active_session(self, username):
        path = self._path("ppp", "active")
        existing = self._find(path, name=username)
        if existing:
            path.remove(existing[".id"])
        return {"kicked": bool(existing)}

    def ensure_hotspot_profile(self, name, rate_limit, shared_users=1, address_list=None):
        path = self._path("ip", "hotspot", "user", "profile")
        existing = self._find(path, name=name)
        data = {"rate-limit": rate_limit, "shared-users": str(shared_users)}
        if address_list:
            data["address-list"] = address_list
        if existing:
            path.update(**{".id": existing[".id"], **data})
        else:
            path.add(name=name, **data)
        return {"profile": name}

    def upsert_hotspot_user(self, username, password, profile, limit_uptime=None, comment="", limit_bytes=None):
        path = self._path("ip", "hotspot", "user")
        data = {"password": password, "profile": profile, "comment": comment[:200]}
        if limit_uptime:
            data["limit-uptime"] = limit_uptime
        if limit_bytes:
            data["limit-bytes-total"] = str(int(limit_bytes))
        existing = self._find(path, name=username)
        if existing:
            path.update(**{".id": existing[".id"], **data})
        else:
            path.add(name=username, **data)
        return {"user": username}

    def remove_hotspot_user(self, username):
        path = self._path("ip", "hotspot", "user")
        existing = self._find(path, name=username)
        if existing:
            path.remove(existing[".id"])
        active = self._path("ip", "hotspot", "active")
        for a in list(active):
            if a.get("user") == username:
                active.remove(a[".id"])
        return {"removed": bool(existing)}

    def active_hotspot(self):
        return [{"user": a.get("user"), "address": a.get("address"), "mac": a.get("mac-address"),
                 "uptime": a.get("uptime"), "bytes_in": int(a.get("bytes-in", 0)), "bytes_out": int(a.get("bytes-out", 0))}
                for a in self._path("ip", "hotspot", "active")]

    def kick_hotspot_device(self, mac):
        """Sign one device out (e.g. one too many on a shared code), leaving the others online."""
        active = self._path("ip", "hotspot", "active")
        n = 0
        for a in list(active):
            if str(a.get("mac-address", "")).upper() == str(mac).upper():
                active.remove(a[".id"])
                n += 1
        return {"kicked": n}

    def hotspot_free_access(self):
        """Ways onto the Wi-Fi that skip paying: devices set to "bypassed" on the router, and hotspot logins
        NetPilot didn't make (NetPilot's logins carry a "NetPilot voucher" comment)."""
        out = {"bypassed": [], "local_users": []}
        try:
            out["bypassed"] = [{"mac": str(b.get("mac-address") or "").upper(), "address": b.get("address") or "",
                                "comment": b.get("comment") or ""}
                               for b in self._path("ip", "hotspot", "ip-binding") if b.get("type") == "bypassed"
                               and str(b.get("disabled")).lower() not in ("true", "yes")]
            out["local_users"] = [u.get("name") for u in self._path("ip", "hotspot", "user")
                                  if u.get("name") and u.get("name") != "default-trial"
                                  and not str(u.get("comment") or "").startswith("NetPilot")]
        except Exception:  # noqa: BLE001 — router without a hotspot
            pass
        return out

    def ping(self, address, count=4):
        rows = list(self._connect()("/ping", address=address, count=str(count)))
        received = sum(1 for r in rows if r.get("received") or r.get("time"))
        times = [float(str(r.get("time", "0ms")).rstrip("ms").split("ms")[0] or 0) for r in rows if r.get("time")]
        return {"sent": count, "received": received, "loss_percent": round(100 * (count - received) / count, 1),
                "avg_ms": round(sum(times) / len(times), 1) if times else None, "jitter_ms": _jitter(times), "simulated": False}

    def dhcp_leases(self):
        return [{"address": l.get("address"), "mac": l.get("mac-address"), "host": l.get("host-name", ""),
                 "status": l.get("status")} for l in self._path("ip", "dhcp-server", "lease")]

    def wifi_clients(self):
        """Devices connected to MikroTik access points managed by this router (new wifi + legacy CAPsMAN)."""
        rows = []
        for path in (("interface", "wifi", "registration-table"), ("caps-man", "registration-table")):
            try:
                rows += [{"interface": r.get("interface", ""), "mac": r.get("mac-address", ""),
                          "signal": r.get("signal") or r.get("rx-signal")} for r in self._path(*path)]
            except Exception:  # noqa: BLE001 — that Wi-Fi package isn't installed on this router
                continue
        return rows

    def poe_cycle(self, port):
        """Restart whatever this PoE port powers: power off for 5 seconds, then back on."""
        import time

        eth = self._path("interface", "ethernet")
        row = next((r for r in eth if r.get("name") == port), None)
        if row is None:
            raise IntegrationError(f"Port {port} not found on {self.router}", kind="mikrotik", retryable=False)
        eth.update(**{".id": row[".id"], "poe-out": "off"})
        time.sleep(5)
        eth.update(**{".id": row[".id"], "poe-out": "auto-on"})
        return {"port": port, "cycled": True}

    def add_ip_binding(self, mac, comment=""):
        """Let one paid device (TV, decoder) through the hotspot without signing in."""
        path = self._path("ip", "hotspot", "ip-binding")
        mac = str(mac).upper()
        row = self._find(path, **{"mac-address": mac})
        data = {"type": "bypassed", "comment": (comment or "NetPilot device pass")[:200], "disabled": "no"}
        path.update(**{".id": row[".id"], **data}) if row else path.add(**{"mac-address": mac, **data})
        return {"bound": mac}

    def ensure_nat_forward(self, comment, dst_port, to_address, to_port, protocol="udp"):
        """One dst-nat rule, identified by its comment: created or updated (used to reach an OLT's SNMP)."""
        path = self._path("ip", "firewall", "nat")
        row = self._find(path, comment=comment)
        data = {"chain": "dstnat", "protocol": protocol, "dst-port": str(dst_port), "action": "dst-nat",
                "to-addresses": str(to_address), "to-ports": str(to_port), "disabled": "no"}
        path.update(**{".id": row[".id"], **data}) if row else path.add(comment=comment, **data)
        return {"forwarded": dst_port}

    def remove_ip_binding(self, mac):
        path = self._path("ip", "hotspot", "ip-binding")
        n = 0
        for b in list(path):
            if str(b.get("mac-address", "")).upper() == str(mac).upper():
                path.remove(b[".id"])
                n += 1
        return {"removed": n}

    def set_hotspot_enabled(self, enabled):
        path = self._path("ip", "hotspot")
        for h in list(path):
            path.update(**{".id": h[".id"], "disabled": "no" if enabled else "yes"})
        return {"hotspot_enabled": bool(enabled)}

    def hotspot_guard_state(self):
        """What the router's hotspot setup looks like now (see apps/core/operations.audit_hotspot_setup)."""
        return hotspot_guard_from(lambda *p: list(self._path(*p)))

    def remove_walled_garden(self, hosts):
        """Take websites off the 'free before paying' list (both the web and the IP lists)."""
        return {"removed": walled_garden_remove(self._path, hosts)}

    def reboot(self):
        try:
            tuple(self._connect()("/system/reboot"))
        except Exception:  # noqa: BLE001 — the router drops the connection while restarting
            pass
        return {"rebooting": True}

    def read_path(self, path):
        return clean_rows(self._path(*check_readable(path).split("/")))

    def apply_tagged(self, tag, plan):
        from .tagged import routeros_apply_tagged

        return {"entries": routeros_apply_tagged(self._path, tag, plan)}

    # ---- load balancing (see loadbalance.py)
    def lb_ports(self):
        from . import loadbalance

        return loadbalance.routeros_ports(self._path)

    def lb_apply(self, plan):
        from . import loadbalance

        return {"added": loadbalance.routeros_apply(self._path, plan)}

    def lb_remove(self):
        from . import loadbalance

        return {"removed": loadbalance.routeros_remove(self._path)}

    def lb_keep(self):
        from . import loadbalance

        return {"removed": loadbalance.routeros_keep(self._path)}

    def lb_failsafe_ok(self):
        return {"ok": True}

    def lb_status(self):
        from . import loadbalance

        return loadbalance.routeros_status(self._path, ping=lambda a: self.ping(a, count=2))

    def lb_port_check(self, port):
        from . import loadbalance

        return loadbalance.routeros_port_check(self._path, port)

    def lb_port_setup(self, port):
        from . import loadbalance

        return loadbalance.routeros_port_setup(self._path, port)

    def lb_port_status(self, port):
        from . import loadbalance

        return loadbalance.routeros_port_status(self._path, port)

    def lb_port_restore(self, port, previous):
        from . import loadbalance

        return loadbalance.routeros_port_restore(self._path, port, previous)



def _routeros_policy_rules(client, tag, rules):
    """Replace all forward-chain filter rules commented with ``tag`` by ``rules``.

    rules: [{"mac": "AA:BB:..", "time": "22:00:00-06:00:00,mon,tue" | None, "comment": str}]
    """
    path = client._path("ip", "firewall", "filter")
    for row in list(path):
        if str(row.get("comment", "")).startswith(tag):
            path.remove(row[".id"])
    for r in rules:
        data = {"chain": "forward", "src-mac-address": r["mac"], "action": "drop", "comment": f"{tag} {r.get('comment', '')}"[:200]}
        if r.get("time"):
            data["time"] = r["time"]
        path.add(**data)
    return {"rules": len(rules)}


RouterOSClient.replace_policy_rules = _routeros_policy_rules


def routeros_dns_rules(path_of, tag, rules):
    """Family content filter: send the listed devices' DNS lookups to a family-safe resolver.
    rules: [{"mac": "AA:..", "dns": "1.1.1.3", "comment": str}] — every NAT rule commented ``tag`` is replaced."""
    path = path_of("ip", "firewall", "nat")
    for row in list(path):
        if str(row.get("comment", "")).startswith(tag):
            path.remove(row[".id"])
    for r in rules:
        for proto in ("udp", "tcp"):
            path.add(chain="dstnat", **{"src-mac-address": r["mac"], "protocol": proto, "dst-port": "53", "action": "dst-nat",
                                        "to-addresses": r["dns"], "to-ports": "53",
                                        "comment": f"{tag} {r.get('comment', '')}"[:200]})
    return {"rules": len(rules)}


RouterOSClient.replace_dns_rules = lambda self, tag, rules: routeros_dns_rules(self._path, tag, rules)


def _ros_job(name):
    def call(self, *args, **kwargs):
        from . import routeros_jobs

        return getattr(routeros_jobs, name)(self._connect(), *args, **kwargs)

    call.__name__ = name
    return call


for _n in ("run_script", "check_update", "install_update", "routerboard_upgrade"):
    setattr(RouterOSClient, _n, _ros_job(_n))


class DemoRouterClient(BaseRouterClient):
    """Simulated router. Every response carries simulated=True."""

    simulated = True

    # The pretend router's settings live in the database, not the in-memory cache: the website and the background
    # scheduler are separate processes, and both must see the same router (e.g. the scheduler's safe-mode undo).
    def _state(self):
        from apps.core.models import SystemSetting

        row = SystemSetting.objects.filter(key=f"demo-router:{self.router.pk}").values_list("value", flat=True).first()
        return row if isinstance(row, dict) and row else {"ppp_secrets": {}, "ppp_profiles": {}, "hotspot_users": {},
                                                           "hotspot_profiles": {}}

    def _save(self, state):
        from apps.core.models import SystemSetting

        SystemSetting.objects.update_or_create(key=f"demo-router:{self.router.pk}",
                                               defaults={"value": state, "category": "network"})

    def _wave(self, base, amp, period=600, salt=0):
        seed = int(hashlib.md5(f"{self.router.pk}-{salt}".encode()).hexdigest()[:6], 16) % 1000
        return max(0.0, base + amp * math.sin((time.time() + seed) / period))

    def identity(self):
        return f"{self.router.name} (demo)"

    def run_script(self, job_id, source):
        n = len([x for x in str(source).splitlines() if x.strip() and not x.strip().startswith("#")])
        return {"detail": f"{n} line(s) sent (demo — no router was changed)", "simulated": True}

    def check_update(self, channel="stable"):
        return {"installed": "7.16", "latest": "7.18.2", "status": "New version is available (demo)", "channel": channel,
                "firmware": "7.16", "firmware_latest": "7.16", "simulated": True}

    def install_update(self):
        return {"detail": "Installing (demo — nothing changed)", "simulated": True}

    def routerboard_upgrade(self):
        return {"detail": "Firmware upgraded (demo — nothing changed)", "simulated": True}

    def resources(self):
        return {"cpu_load": round(self._wave(28, 18, salt=1), 1), "memory_used_percent": round(self._wave(46, 8, salt=2), 1),
                "uptime": "12d04h33m", "version": "7.16 (demo)", "board": self.router.model or "CCR2004 (demo)", "simulated": True}

    def interfaces(self):
        t = int(time.time())
        return [{"name": n, "type": "ether", "mac": "", "running": True, "disabled": False,
                 "rx_bytes": t * (i + 1) * 9000, "tx_bytes": t * (i + 1) * 3000, "rx_errors": 0, "tx_errors": 0,
                 "simulated": True} for i, n in enumerate(["ether1-starlink", "ether2-dist", "sfp1-backhaul", "bridge-customers"])]

    def active_ppp(self):
        names = [u for u, s in self._state()["ppp_secrets"].items() if not s.get("disabled")]
        # The pretend router forgets its logins when the server restarts: paying customers on it still count as online.
        from .models import PPPoEAccount

        for u in (PPPoEAccount.objects.filter(router=self.router, is_enabled=True, subscription__status__in=("active", "grace"))
                  .values_list("username", flat=True)):
            if u not in names:
                names.append(u)
        return [{"name": u, "address": f"10.20.{i // 250}.{i % 250 + 2}", "caller_id": "", "uptime": "3h12m", "simulated": True}
                for i, u in enumerate(names)]

    def ensure_ppp_profile(self, name, rate_limit, local_address=None, remote_pool=None):
        st = self._state()
        st["ppp_profiles"][name] = {"rate_limit": rate_limit}
        self._save(st)
        return {"profile": name, "simulated": True}

    def upsert_ppp_secret(self, username, password, profile, remote_address=None, disabled=False, comment=""):
        st = self._state()
        st["ppp_secrets"][username] = {"profile": profile, "disabled": disabled, "remote_address": remote_address}
        self._save(st)
        return {"user": username, "simulated": True}

    def set_ppp_secret_disabled(self, username, disabled):
        st = self._state()
        if username not in st["ppp_secrets"]:
            raise IntegrationError(f"PPP secret {username} not found (demo)", kind="mikrotik", retryable=False)
        st["ppp_secrets"][username]["disabled"] = disabled
        self._save(st)
        return {"disabled": disabled, "simulated": True}

    def remove_ppp_secret(self, username):
        st = self._state()
        removed = st["ppp_secrets"].pop(username, None) is not None
        self._save(st)
        return {"removed": removed, "simulated": True}

    def get_ppp_secret(self, username):
        row = self._state()["ppp_secrets"].get(username)
        return {**row, "simulated": True} if row else None

    def kick_active_session(self, username):
        return {"kicked": True, "simulated": True}

    def ensure_hotspot_profile(self, name, rate_limit, shared_users=1, address_list=None):
        st = self._state()
        st["hotspot_profiles"][name] = {"rate_limit": rate_limit, "shared_users": shared_users, "address_list": address_list}
        self._save(st)
        return {"profile": name, "simulated": True}

    def upsert_hotspot_user(self, username, password, profile, limit_uptime=None, comment="", limit_bytes=None):
        st = self._state()
        st["hotspot_users"][username] = {"profile": profile, "limit_uptime": limit_uptime, "limit_bytes": limit_bytes}
        self._save(st)
        return {"user": username, "simulated": True}

    def remove_hotspot_user(self, username):
        st = self._state()
        removed = st["hotspot_users"].pop(username, None) is not None
        st["hotspot_active"] = [a for a in st.get("hotspot_active", []) if a["user"] != username]
        self._save(st)
        return {"removed": removed, "simulated": True}

    def active_hotspot(self):
        # Demo routers only show devices that "signed in" (see simulate_hotspot_login), like a real router would.
        return [{**a, "uptime": a.get("uptime", "0s"), "bytes_in": a.get("bytes_in", 0), "bytes_out": a.get("bytes_out", 0),
                 "simulated": True} for a in self._state().get("hotspot_active", [])]

    def simulate_hotspot_login(self, username, mac, address="10.5.50.20", bytes_in=0, bytes_out=0):
        """Demo/test helper: a guest typed the code straight into the router's sign-in page."""
        st = self._state()
        st.setdefault("hotspot_active", []).append({"user": username, "mac": mac, "address": address,
                                                    "bytes_in": bytes_in, "bytes_out": bytes_out})
        self._save(st)
        return {"user": username, "simulated": True}

    def kick_hotspot_device(self, mac):
        st = self._state()
        before = len(st.get("hotspot_active", []))
        st["hotspot_active"] = [a for a in st.get("hotspot_active", []) if a["mac"].upper() != mac.upper()]
        self._save(st)
        return {"kicked": before - len(st["hotspot_active"]), "simulated": True}

    def hotspot_free_access(self):
        st = self._state()
        return {"bypassed": list(st.get("hotspot_bypassed", [])), "local_users": list(st.get("hotspot_local_users", []))}

    def ping(self, address, count=4):
        return {"sent": count, "received": count, "loss_percent": 0.0, "avg_ms": round(self._wave(38, 6, salt=3), 1),
                "jitter_ms": round(self._wave(3, 1.5, salt=5), 1), "simulated": True}

    def dhcp_leases(self):
        return [{"address": "192.168.88.10", "mac": "3C:22:FB:00:00:01", "host": "living-room-tv", "status": "bound", "simulated": True},
                {"address": "192.168.88.11", "mac": "A4:83:E7:00:00:02", "host": "dads-phone", "status": "bound", "simulated": True},
                {"address": "192.168.88.12", "mac": "F0:18:98:00:00:03", "host": "kids-tablet", "status": "bound", "simulated": True}]

    def wifi_clients(self):
        n = int(self._wave(14, 6, salt=7))
        return [{"interface": f"cap-{i % 2}", "mac": f"02:00:00:00:{i // 256:02X}:{i % 256:02X}", "signal": -60 - i % 15,
                 "simulated": True} for i in range(max(n, 0))]

    def poe_cycle(self, port):
        return {"port": port, "cycled": True, "simulated": True}

    def add_ip_binding(self, mac, comment=""):
        st = self._state()
        bl = [b for b in st.get("ip_bindings", []) if b["mac"] != str(mac).upper()]
        bl.append({"mac": str(mac).upper(), "comment": comment, "type": "bypassed"})
        st["ip_bindings"] = bl
        self._save(st)
        return {"bound": str(mac).upper(), "simulated": True}

    def remove_ip_binding(self, mac):
        st = self._state()
        before = len(st.get("ip_bindings", []))
        st["ip_bindings"] = [b for b in st.get("ip_bindings", []) if b["mac"] != str(mac).upper()]
        self._save(st)
        return {"removed": before - len(st["ip_bindings"]), "simulated": True}

    def set_hotspot_enabled(self, enabled):
        st = self._state()
        st["hotspot_enabled"] = bool(enabled)
        self._save(st)
        return {"hotspot_enabled": bool(enabled), "simulated": True}

    def hotspot_guard_state(self):
        st = self._state()
        if st.get("hotspot_wiped"):
            return {"identity": "MikroTik", "servers": [], "walled": [], "dhcp": []}
        return {"identity": st.get("identity_override") or getattr(self.router, "identity", "") or "demo",
                "servers": [{"name": "netpilot", "interface": "bridge-hotspot", "disabled": not st.get("hotspot_enabled", True)}],
                "walled": [dict(w) for w in st.get("walled_garden", [])],
                "dhcp": [{"name": "hs-dhcp", "interface": "bridge-hotspot", "disabled": False}] + list(st.get("extra_dhcp", [])),
                "simulated": True}

    def remove_walled_garden(self, hosts):
        st = self._state()
        drop = {str(h).lower() for h in hosts}
        before = len(st.get("walled_garden", []))
        st["walled_garden"] = [w for w in st.get("walled_garden", []) if str(w.get("host", "")).lower() not in drop]
        self._save(st)
        return {"removed": before - len(st["walled_garden"]), "simulated": True}

    def reboot(self):
        return {"rebooting": True, "simulated": True}

    def read_path(self, path):
        path = check_readable(path)
        st = self._state()
        sample = {
            "ip/pool": [{"name": "hs-pool", "ranges": "10.5.48.10-10.5.50.0,10.5.50.2-10.5.63.250"}, {"name": "pppoe-pool", "ranges": "10.10.0.2-10.10.15.254"}],
            "ip/dns": [{"servers": "1.1.1.1,8.8.8.8", "dynamic-servers": "192.168.1.1", "allow-remote-requests": "true"}],
            "ip/address": [{"address": "10.5.50.1/20", "interface": "bridge-hotspot"}, {"address": "192.168.88.1/24", "interface": "bridge"}],
            "ip/dhcp-server/lease": self.dhcp_leases(),
            "ip/arp": [{"address": l["address"], "mac-address": l["mac"], "interface": "bridge"} for l in self.dhcp_leases()],
            "ppp/active": self.active_ppp(),
            "queue/simple": self._demo_queues(st),
            "ppp/secret": [{"name": n, "profile": v.get("profile"), "disabled": v.get("disabled"), "password": "••••"}
                           for n, v in st.get("ppp_secrets", {}).items()],
            "ip/hotspot/active": self.active_hotspot(),
            "ip/hotspot/user": [{"name": n, "profile": v.get("profile"), "password": "••••"} for n, v in st.get("hotspot_users", {}).items()],
            "ip/hotspot/ip-binding": st.get("ip_bindings", []) + st.get("hotspot_bypassed", []),
            "ip/hotspot": [{"name": "netpilot", "interface": "bridge-hotspot", "disabled": "no" if st.get("hotspot_enabled", True) else "yes"}],
            "interface": self.interfaces(),
            "system/resource": [self.resources()],
            "log": [{"time": "12:00:01", "topics": "system,info", "message": "demo router running"},
                    {"time": "12:03:10", "topics": "hotspot,info", "message": "user logged in"}],
        }
        return [{**r, "simulated": True} for r in sample.get(path, [])]


    def _demo_queues(self, st):
        """A dynamic queue per connected login, like RouterOS makes for PPPoE: limit from its profile, live rate waving."""
        out = []
        for i, s in enumerate(self.active_ppp()):
            secret = st["ppp_secrets"].get(s["name"], {})
            limit = (st["ppp_profiles"].get(secret.get("profile"), {}) or {}).get("rate_limit")
            if not limit:
                from .models import PPPoEAccount

                limit = (PPPoEAccount.objects.filter(username=s["name"]).values_list("applied_rate", flat=True).first()
                         or "5M/10M")
            up_lim, down_lim = (limit.split(" ")[0].split("/") + ["10M"])[:2]
            t = time.time()  # slow swell plus quicker ripples, like real traffic
            down = max(0.0, (_rate_mbps(down_lim) or 10) * min(0.98, 0.15 + 0.6 * abs(math.sin(t / 7 + i)) + 0.08 * math.sin(t * 2.3 + i)))
            up = max(0.0, (_rate_mbps(up_lim) or 5) * min(0.95, 0.05 + 0.25 * abs(math.sin(t / 11 + i)) + 0.05 * math.sin(t * 1.9 + i)))
            out.append({"name": f"<pppoe-{s['name']}>", "target": f"<pppoe-{s['name']}>", "max-limit": f"{up_lim}/{down_lim}",
                        "rate": f"{int(up * 1_000_000)}/{int(down * 1_000_000)}", "dynamic": "true"})
        return out

    def replace_policy_rules(self, tag, rules):
        st = self._state()
        st.setdefault("policies", {})[tag] = rules
        self._save(st)
        return {"rules": len(rules), "simulated": True}

    def replace_dns_rules(self, tag, rules):
        st = self._state()
        st.setdefault("dns_rules", {})[tag] = rules
        self._save(st)
        return {"rules": len(rules), "simulated": True}

    def apply_tagged(self, tag, plan):
        st = self._state()
        st.setdefault("tagged", {})[tag] = plan
        self._save(st)
        return {"entries": len(plan), "simulated": True}

    DEMO_WANS = [("ether1-starlink", "192.168.1.20/24", "192.168.1.1", "dhcp"),
                 ("ether5-safaricom", "10.71.20.2/30", "10.71.20.1", "static"),
                 ("lte1", "", "lte1", "")]

    def lb_ports(self):
        t = int(time.time())
        rows = [{"name": n, "type": "lte" if n.startswith("lte") else "ether", "running": True, "disabled": False,
                 "address": a, "gateway": g, "source": src, "bridge": "", "comment": "", "simulated": True,
                 "rx_bytes": t * (9000 - 2500 * i), "tx_bytes": t * (3000 - 800 * i)} for i, (n, a, g, src) in enumerate(self.DEMO_WANS)]
        rows.insert(1, {"name": "ether2-dist", "type": "ether", "running": True, "disabled": False, "address": "",
                        "gateway": "", "source": "", "bridge": "bridge-customers", "comment": "customers", "simulated": True,
                        "rx_bytes": t * 4000, "tx_bytes": t * 12000})
        rows.insert(2, {"name": "ether3", "type": "ether", "running": True, "disabled": False, "address": "", "gateway": "",
                        "source": "", "bridge": "bridge-customers", "comment": "", "simulated": True, "rx_bytes": t * 50, "tx_bytes": t * 20})
        for r in rows:  # a port NetPilot set up for a second line: off the bridge, address from the (pretend) modem
            if r["name"] in self._state().get("lb_setup_ports", {}):
                r.update(bridge="", source="dhcp", address="192.168.8.20/24", gateway="192.168.8.1")
        return rows

    def lb_port_check(self, port):
        names = {r["name"]: r for r in self.lb_ports()}
        if port not in names:
            return {"ok": False, "reason": f"{port} isn't on this router."}
        if port == "ether2-dist":
            return {"ok": False, "bridge": "bridge-customers", "reason": "Your customers' distribution switch is on ether2-dist. Plug the second line into a free port instead."}
        return {"ok": True, "bridge": names[port]["bridge"], "customer_nets": ["10.10.0.1/22"], "running": True, "simulated": True}

    def lb_port_setup(self, port):
        st = self._state()
        st.setdefault("lb_setup_ports", {})[port] = True
        self._save(st)
        return {"previous": {"bridge": "bridge-customers", "pvid": "", "comment": ""}, "simulated": True}

    def lb_port_status(self, port):
        if port not in self._state().get("lb_setup_ports", {}):
            return {"status": "missing"}
        return {"status": "bound", "address": "192.168.8.20/24", "gateway": "192.168.8.1", "clash": [], "simulated": True}

    def lb_port_restore(self, port, previous):
        st = self._state()
        st.get("lb_setup_ports", {}).pop(port, None)
        self._save(st)
        return {"restored": port, "simulated": True}

    def lb_apply(self, plan):
        st = self._state()
        st["lb_plan"] = plan
        self._save(st)
        return {"added": len(plan), "simulated": True}

    def lb_remove(self):
        st = self._state()
        n = len(st.pop("lb_plan", None) or [])
        self._save(st)
        return {"removed": n, "simulated": True}

    def lb_keep(self):
        st = self._state()
        plan = st.get("lb_plan") or []
        st["lb_plan"] = [r for r in plan if r["path"] != "system/scheduler"]
        self._save(st)
        return {"removed": len(plan) - len(st["lb_plan"]), "simulated": True}

    def lb_failsafe_ok(self):
        return {"ok": True}

    def lb_status(self):
        plan = self._state().get("lb_plan") or []
        tables = {}
        for row in plan:
            d = row["data"]
            if row["path"] == "ip/route" and d.get("dst-address") == "0.0.0.0/0":
                tables.setdefault(d["routing-table"], []).append({"via": d["gateway"], "distance": int(d["distance"]), "active": False})
        for routes in tables.values():  # every pretend link is up: the first choice is in use
            min(routes, key=lambda r: r["distance"])["active"] = True
        probes = {r["via"] for routes in tables.values() for r in routes}
        return {"installed": bool(tables), "tables": tables, "simulated": True,
                "pings": {p: {"sent": 3, "received": 3, "loss_percent": 0, "avg_ms": round(self._wave(34 + 9 * i, 5, salt=11 + i), 1)}
                          for i, p in enumerate(sorted(probes))}}


READABLE = {  # read-only views staff can open from NetPilot (secrets are never shown)
    "ip/pool", "ip/address", "ip/dhcp-server/lease", "ip/arp", "ip/route", "ip/neighbor", "ip/firewall/nat",
    "ppp/active", "ppp/secret", "ppp/profile", "ip/hotspot", "ip/hotspot/active", "ip/hotspot/user",
    "ip/hotspot/ip-binding", "ip/hotspot/host", "queue/simple", "queue/tree", "interface", "interface/bridge",
    "interface/bridge/port", "interface/wireless", "interface/wifi", "file", "user", "log", "system/resource",
    "system/routerboard", "system/health", "ip/dns", "radius",
}
SECRET_KEYS = ("password", "secret", "passphrase", "key", "pre-shared")


def clean_rows(rows, limit=500):
    out = []
    for r in list(rows)[:limit]:
        out.append({k: ("••••" if any(x in k for x in SECRET_KEYS) else v) for k, v in dict(r).items() if not k.startswith(".")})
    return out


def hotspot_guard_from(read):
    """The hotspot setup as plain rows. `read("ip", "hotspot")` returns a list of router rows. A part the router
    can't give (no hotspot package, no permission) comes back as None, so it's never mistaken for "empty"."""
    def rows(*p):
        try:
            return read(*p)
        except Exception:  # noqa: BLE001
            return None

    def off(r):
        return str(r.get("disabled")).lower() in ("true", "yes")

    ident = rows("system", "identity")
    servers, walled, walled_ip, dhcp = rows("ip", "hotspot"), rows("ip", "hotspot", "walled-garden"), \
        rows("ip", "hotspot", "walled-garden", "ip"), rows("ip", "dhcp-server")
    out = {"identity": (ident[0].get("name") if ident else "") or "",
           "servers": None if servers is None else [{"name": r.get("name") or "", "interface": r.get("interface") or "",
                                                     "disabled": off(r)} for r in servers],
           "walled": None if walled is None and walled_ip is None else [],
           "dhcp": None if dhcp is None else [{"name": r.get("name") or "", "interface": r.get("interface") or "",
                                               "disabled": off(r)} for r in dhcp]}
    for kind, rs in (("web", walled), ("ip", walled_ip)):
        for r in rs or []:
            if off(r) or str(r.get("action") or "allow").lower() in ("deny", "reject", "drop"):
                continue  # a blocked site isn't a free one
            host = r.get("dst-host") or r.get("dst-address") or ""
            if host:
                out["walled"].append({"host": str(host), "kind": kind, "comment": r.get("comment") or ""})
    return out


def walled_garden_remove(path_of, hosts):
    drop = {str(h).lower() for h in hosts}
    n = 0
    for parts in (("ip", "hotspot", "walled-garden"), ("ip", "hotspot", "walled-garden", "ip")):
        try:
            path = path_of(*parts)
            for r in list(path):
                if str(r.get("dst-host") or r.get("dst-address") or "").lower() in drop:
                    path.remove(r[".id"])
                    n += 1
        except Exception:  # noqa: BLE001 — that list doesn't exist on this router
            continue
    return n


def check_readable(path):
    path = str(path or "").strip("/ ")
    if path not in READABLE:
        raise IntegrationError(f"NetPilot doesn't read '{path}' from routers.", kind="mikrotik", retryable=False)
    return path


def _jitter(times):
    """Average change between one ping reply time and the next (how steady the line is), like Ookla's jitter."""
    if len(times) < 2:
        return None
    return round(sum(abs(b - a) for a, b in zip(times, times[1:])) / (len(times) - 1), 1)


def _rate_mbps(v):
    from .speedcheck import _mbps

    return _mbps(v)


AGENT_FRESH_SECONDS = 300  # a router whose agent hasn't reported for 5 minutes is treated as unreachable


class AgentRouterClient(BaseRouterClient):
    """A router behind Starlink/CGNAT. Changes become RouterCommand rows that the site agent collects and applies;
    readings come from the agent's latest report (refused when older than 5 minutes, so nobody acts on stale data)."""

    simulated = False

    # Which waiting instructions a new one makes pointless (same login/profile, not yet collected by the agent).
    REPLACES = {"upsert_ppp_secret": ("upsert_ppp_secret", "set_ppp_secret_disabled"),
                "remove_ppp_secret": ("upsert_ppp_secret", "set_ppp_secret_disabled", "remove_ppp_secret"),
                "set_ppp_secret_disabled": ("set_ppp_secret_disabled",),
                "upsert_hotspot_user": ("upsert_hotspot_user",),
                "remove_hotspot_user": ("upsert_hotspot_user", "remove_hotspot_user"),
                "ensure_ppp_profile": ("ensure_ppp_profile",), "ensure_hotspot_profile": ("ensure_hotspot_profile",),
                "replace_policy_rules": ("replace_policy_rules",), "replace_dns_rules": ("replace_dns_rules",), "lb_apply": ("lb_apply", "lb_remove"),
                "lb_remove": ("lb_apply", "lb_remove"), "apply_tagged": ("apply_tagged",),
                "lb_port_setup": ("lb_port_setup", "lb_port_restore"), "lb_port_restore": ("lb_port_setup", "lb_port_restore"),
                "lb_keep": ("lb_keep",)}

    def _queue(self, action, *args, key="", **kwargs):
        from .models import RouterCommand

        waiting = RouterCommand.objects.filter(router=self.router, key=key, status="queued") if key else RouterCommand.objects.none()
        if action == "set_ppp_secret_disabled":
            # A login still waiting to be created: fold the block/unblock into it instead of losing either.
            up = waiting.filter(action="upsert_ppp_secret").order_by("-id").first()
            if up:
                a = list(up.args) + [None] * (6 - len(up.args))
                a[4] = bool(args[1])
                up.args = a
                up.save(update_fields=["args", "updated_at"])
                waiting.filter(action="set_ppp_secret_disabled").update(status="superseded")
                return {"queued": True, "command": up.pk}
        replaced = self.REPLACES.get(action, ())
        if replaced:
            waiting.filter(action__in=replaced).update(status="superseded")
        cmd = RouterCommand.objects.create(router=self.router, action=action, args=list(args), kwargs=kwargs, key=key)
        return {"queued": True, "command": cmd.pk}

    def _snap(self, part, default=None):
        from django.utils import timezone

        at = self.router.agent_reported_at
        if not at or (timezone.now() - at).total_seconds() > AGENT_FRESH_SECONDS:
            raise IntegrationError(f"The site agent for {self.router} hasn't reported in the last 5 minutes",
                                   kind="mikrotik", retryable=True)
        return (self.router.agent_snapshot or {}).get(part, default)

    # ---- readings (from the agent's report)
    def identity(self):
        return self._snap("identity", "")

    def resources(self):
        return self._snap("resources", {}) or {}

    def interfaces(self):
        return self._snap("interfaces", []) or []

    def active_ppp(self):
        return self._snap("ppp_active", []) or []

    def active_hotspot(self):
        return self._snap("hotspot_active", []) or []

    def dhcp_leases(self):
        return self._snap("dhcp_leases", []) or []

    def ping(self, address, count=4):
        """From the agent's latest report: it pings the addresses NetPilot asks it to watch (access points)."""
        p = (self._snap("pings", {}) or {}).get(address)
        if p is None:
            raise IntegrationError(f"The site agent hasn't checked {address} yet (it starts within 2 minutes)",
                                   kind="mikrotik", retryable=True)
        return {"sent": p.get("sent", 2), "received": p.get("received", 0), "avg_ms": p.get("avg_ms"),
                "loss_percent": p.get("loss_percent"), "simulated": False}

    def wifi_clients(self):
        return self._snap("wifi_clients", []) or []

    def hotspot_free_access(self):
        return self._snap("hotspot_free", {"bypassed": [], "local_users": []}) or {"bypassed": [], "local_users": []}

    def poe_cycle(self, port):
        return self._queue("poe_cycle", port, key=f"poe:{port}")

    def add_ip_binding(self, mac, comment=""):
        return self._queue("add_ip_binding", mac, comment, key=f"bind:{str(mac).upper()}")

    def remove_ip_binding(self, mac):
        return self._queue("remove_ip_binding", mac, key=f"bind:{str(mac).upper()}")

    def set_hotspot_enabled(self, enabled):
        return self._queue("set_hotspot_enabled", bool(enabled), key="hotspot-server")

    def hotspot_guard_state(self):
        return self._snap("hotspot_guard", None)  # None: the site agent is older than 2.5 and doesn't report it yet

    def remove_walled_garden(self, hosts):
        return self._queue("remove_walled_garden", sorted({str(h).lower() for h in hosts}), key="walled-garden")

    def reboot(self):
        return self._queue("reboot", key="reboot")

    def read_path(self, path):
        """Behind Starlink the router can't be asked directly: the agent fetches it within a minute."""
        import json

        from django.utils import timezone

        from .models import RouterCommand

        path = check_readable(path)
        recent = (RouterCommand.objects.filter(router=self.router, action="read_path", key=f"read:{path}", status="done",
                                               done_at__gte=timezone.now() - timezone.timedelta(minutes=10))
                  .order_by("-done_at").first())
        if recent:
            try:
                return json.loads((recent.result or {}).get("detail") or "[]")
            except ValueError:
                return []
        # One request at a time: don't stack up the same read while the agent hasn't collected the last one.
        waiting = (RouterCommand.objects.filter(router=self.router, action="read_path", key=f"read:{path}", status__in=("queued", "sent"))
                   .order_by("-created_at").first())
        if waiting is None or waiting.created_at < timezone.now() - timezone.timedelta(minutes=30):
            if waiting is not None:
                RouterCommand.objects.filter(pk=waiting.pk, status="queued").update(status="superseded")
            self._queue("read_path", path, key=f"read:{path}")
        raise IntegrationError("Asked the site agent for this; it arrives within a minute — open it again shortly.",
                               kind="mikrotik", retryable=True)


    def get_ppp_secret(self, username):
        """What the router will hold once the agent applies pending instructions (latest instruction wins)."""
        from .models import RouterCommand

        row = dict(((self.router.agent_snapshot or {}).get("ppp_secrets") or {}).get(username) or {})
        for c in RouterCommand.objects.filter(router=self.router, key=f"ppp:{username}").exclude(
                status__in=("failed", "superseded")).order_by("id"):
            if c.action == "upsert_ppp_secret":
                a = c.args + [None] * 6
                row = {"name": username, "profile": a[2], "disabled": bool(a[4]), "pending": c.status != "done"}
            elif c.action == "set_ppp_secret_disabled":
                row = {**row, "name": username, "disabled": bool(c.args[1]), "pending": c.status != "done"}
            elif c.action == "remove_ppp_secret":
                row = {}
        return row or None

    # ---- changes (queued for the agent)
    def ensure_ppp_profile(self, name, rate_limit, local_address=None, remote_pool=None):
        return self._queue("ensure_ppp_profile", name, rate_limit, local_address, remote_pool, key=f"pppprofile:{name}")

    def upsert_ppp_secret(self, username, password, profile, remote_address=None, disabled=False, comment=""):
        return self._queue("upsert_ppp_secret", username, password, profile, remote_address, disabled, comment, key=f"ppp:{username}")

    def set_ppp_secret_disabled(self, username, disabled):
        return self._queue("set_ppp_secret_disabled", username, bool(disabled), key=f"ppp:{username}")

    def remove_ppp_secret(self, username):
        return self._queue("remove_ppp_secret", username, key=f"ppp:{username}")

    def kick_active_session(self, username):
        return self._queue("kick_active_session", username, key=f"kick:{username}")

    def ensure_hotspot_profile(self, name, rate_limit, shared_users=1, address_list=None):
        if address_list:
            return self._queue("ensure_hotspot_profile", name, rate_limit, shared_users, address_list, key=f"hsprofile:{name}")
        return self._queue("ensure_hotspot_profile", name, rate_limit, shared_users, key=f"hsprofile:{name}")

    def upsert_hotspot_user(self, username, password, profile, limit_uptime=None, comment="", limit_bytes=None):
        return self._queue("upsert_hotspot_user", username, password, profile, limit_uptime, comment, limit_bytes,
                           key=f"hs:{username}")

    def remove_hotspot_user(self, username):
        return self._queue("remove_hotspot_user", username, key=f"hs:{username}")

    def kick_hotspot_device(self, mac):
        return self._queue("kick_hotspot_device", mac, key=f"hskick:{mac}")

    def replace_policy_rules(self, tag, rules):
        return self._queue("replace_policy_rules", tag, rules, key=f"policy:{tag}")

    def replace_dns_rules(self, tag, rules):
        return self._queue("replace_dns_rules", tag, rules, key=f"dns:{tag}")

    # ---- load balancing: the agent reads the ports and link checks every minute and applies changes it collects
    def _lb_snap(self, part):
        lb = self._snap("lb", None)
        if lb is None:
            raise IntegrationError("Update the site agent to version 2.4 or newer to use load balancing on this router.",
                                   kind="mikrotik", retryable=False)
        return lb.get(part)

    def lb_ports(self):
        return self._lb_snap("ports") or []

    def lb_apply(self, plan):
        return self._queue("lb_apply", plan, key="lb")

    def lb_remove(self):
        return self._queue("lb_remove", key="lb")

    def lb_keep(self):
        return self._queue("lb_keep", key="lb-keep")

    def lb_failsafe_ok(self):
        return {"ok": (self._lb_snap("version") or 0) >= 3}

    def lb_status(self):
        return self._lb_snap("status") or {"installed": False, "tables": {}, "pings": {}}

    def lb_port_check(self, port):
        """From the agent's last reading; the agent re-checks on the router before changing anything."""
        ports = {p.get("name"): p for p in (self._lb_snap("ports") or [])}
        if port not in ports:
            return {"ok": False, "reason": f"{port} isn't on this router (as last read by the site agent)."}
        if ports[port].get("type") not in ("ether", "sfp", "vlan"):
            return {"ok": False, "reason": f"{port} isn't an Ethernet or SFP port."}
        if (self._lb_snap("version") or 0) < 2:
            return {"ok": False, "reason": "Update the site agent to version 2.7 or newer to set up ports from NetPilot."}
        return {"ok": True, "bridge": ports[port].get("bridge") or ""}

    def lb_port_setup(self, port):
        self._queue("lb_port_setup", port, key="lb-port")
        return {"previous": {"bridge": ""}, "queued": True}

    def lb_port_status(self, port):
        st = (self._lb_snap("port_status") or {}).get(port)
        return st or {"status": "waiting", "note": "The site agent applies it and reports back within a minute."}

    def lb_port_restore(self, port, previous):
        return self._queue("lb_port_restore", port, previous, key="lb-port")

    def apply_tagged(self, tag, plan):
        return self._queue("apply_tagged", tag, plan, key=f"tagged:{tag}")

    # ---- upkeep (updates, templates, restore): the agent does it and reports back
    def run_script(self, job_id, source):
        return self._queue("run_script", job_id, source, key=f"script:{job_id}")

    def check_update(self, channel="stable"):
        return self._queue("check_update", channel, key="update-check")

    def install_update(self):
        return self._queue("install_update", key="update-install")

    def routerboard_upgrade(self):
        return self._queue("routerboard_upgrade", key="firmware")


def client_for(router) -> BaseRouterClient:
    if getattr(router, "management", "direct") == "agent":
        return AgentRouterClient(router)
    mode = integration_mode("mikrotik")
    if mode == "disabled":
        raise IntegrationError("MikroTik integration is disabled", kind="mikrotik", retryable=False)
    if mode == "demo" or router.is_demo:
        return DemoRouterClient(router)
    if not (router.api_username and router._api_password):
        raise IntegrationError(f"Router {router} has no API credentials configured", kind="mikrotik", retryable=False)
    return RouterOSClient(router)


def client_for_config(cfg):
    """Used by the integration dashboard test: connects with the credentials stored in the integration config."""
    from .models import Router

    stub = Router(name=cfg.name, host=cfg.config.get("host", ""), api_port=cfg.config.get("port", 8729),
                  use_ssl=cfg.config.get("use_ssl", True), api_username=cfg.config.get("username", ""))
    return RouterOSClient(stub, password=cfg.secrets.get("password", ""))


def call(router, method, *args, **kwargs):
    """Invoke a client method with integration logging."""
    client = client_for(router)
    mode = "demo" if client.simulated else ("agent" if isinstance(client, AgentRouterClient) else integration_mode("mikrotik"))
    with logged_call("mikrotik", method, mode=mode, request_summary={"router": router.pk, "args": [str(a)[:40] for a in args]}) as rec:
        try:
            result = getattr(client, method)(*args, **kwargs)
        finally:
            if hasattr(client, "close"):
                client.close()
        rec["response"] = result if isinstance(result, dict) else {"items": len(result) if result else 0}
        return result
