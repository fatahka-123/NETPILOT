"""Access point monitoring — works before the brand is chosen, and gets richer once it is.

Every 2 minutes, for each access point:
  * through its MikroTik router (any brand, including "Not chosen yet"): can the router reach it (ping), and how fast.
    Routers behind Starlink do this through the site agent, which pings the addresses NetPilot tells it to watch.
  * MikroTik access points: also the number of connected devices, from the router's Wi-Fi (CAPsMAN) list.
  * UniFi / Omada (once their controller is added): status, connected devices, uptime and firmware from the controller.

Down for 5+ minutes → one grouped alert naming the access points and how many customers they serve; nearly full →
a warning. Both alerts close by themselves once it's fixed. Restart goes through the controller, or by switching off
the MikroTik PoE port that powers it.
"""
import logging
import random
from datetime import timedelta

import requests
from django.utils import timezone

from apps.core.audit import audit
from apps.core.exceptions import IntegrationError

from . import mikrotik
from .models import AccessPoint, APController

logger = logging.getLogger("netpilot.ap")

DOWN_ALERT_AFTER = timedelta(minutes=5)
FULL_AT = 0.9
TIMEOUT = 10


def _norm_mac(mac):
    m = "".join(ch for ch in str(mac or "").upper() if ch in "0123456789ABCDEF")
    return ":".join(m[i:i + 2] for i in range(0, 12, 2)) if len(m) == 12 else ""


# ------------------------------------------------------------------------------------------------ controllers
class ControllerClient:
    def __init__(self, c: APController):
        self.c = c
        self.base = c.url.rstrip("/")
        self.s = requests.Session()
        self.s.verify = c.verify_tls

    @property
    def simulated(self):
        return self.base.startswith("demo")

    def devices(self):
        """{MAC: {"online", "clients", "uptime", "firmware", "ip", "name"}}"""
        raise NotImplementedError

    def restart(self, mac):
        raise NotImplementedError


class DemoController(ControllerClient):
    def devices(self):
        out = {}
        # Two sample devices that aren't in NetPilot yet, so "Import" can be tried in demo mode.
        for n in (1, 2):
            mac = _norm_mac(f"02CC{self.c.pk:04X}{n:04X}")
            out[mac] = {"online": n == 1, "clients": 7 * n, "uptime": 3600 * 30 * n, "firmware": "demo-1.0", "ip": f"192.168.0.{20 + n}",
                        "name": f"{self.c.get_vendor_display().split()[0]} AP {n}", "model": "EAP225" if self.c.vendor == "omada" else "RG-RAP2200" if self.c.vendor == "ruijie" else "U6-Lite"}
        for ap in self.c.access_points.all():
            mac = _norm_mac(ap.mac_address)
            if mac:
                out[mac] = {"online": True, "clients": random.randint(3, max(4, ap.max_clients // 2)),
                            "uptime": 86400 * 3 + random.randint(0, 3600), "firmware": "demo-1.0", "ip": ap.ip_address,
                            "name": ap.name}
        return out

    def restart(self, mac):
        return {"restarted": mac, "simulated": True}


class UniFiController(ControllerClient):
    """UniFi Network (UniFi OS consoles at /proxy/network, or a classic self-hosted controller)."""

    def _login(self):
        body = {"username": self.c.username, "password": self.c.password, "remember": False}
        r = self.s.post(f"{self.base}/api/auth/login", json=body, timeout=TIMEOUT)
        if r.status_code == 200:
            csrf = r.headers.get("X-CSRF-Token") or r.headers.get("x-csrf-token")
            if csrf:
                self.s.headers["X-CSRF-Token"] = csrf
            self.prefix = f"{self.base}/proxy/network"
            return
        r = self.s.post(f"{self.base}/api/login", json=body, timeout=TIMEOUT)
        if r.status_code != 200:
            raise IntegrationError("UniFi controller refused the sign-in (check the user and password)", kind="unifi")
        self.prefix = self.base

    def devices(self):
        self._login()
        r = self.s.get(f"{self.prefix}/api/s/{self.c.site}/stat/device", timeout=TIMEOUT)
        if r.status_code != 200:
            raise IntegrationError(f"UniFi controller answered {r.status_code} for the device list", kind="unifi")
        out = {}
        for d in r.json().get("data", []):
            out[_norm_mac(d.get("mac"))] = {"online": d.get("state") == 1, "clients": int(d.get("num_sta") or 0),
                                             "uptime": d.get("uptime"), "firmware": str(d.get("version") or "")[:60],
                                             "ip": d.get("ip"), "name": d.get("name")}
        return out

    def restart(self, mac):
        self._login()
        r = self.s.post(f"{self.prefix}/api/s/{self.c.site}/cmd/devmgr", json={"cmd": "restart", "mac": mac.lower()},
                        timeout=TIMEOUT)
        if r.status_code != 200:
            raise IntegrationError(f"UniFi controller refused the restart ({r.status_code})", kind="unifi")
        return {"restarted": mac}


class OmadaController(ControllerClient):
    """TP-Link Omada Open API: username = client ID, password = client secret, extra.omadac_id, site = site ID."""

    def _token(self):
        cid = (self.c.extra or {}).get("omadac_id", "")
        if not cid:
            raise IntegrationError("Omada needs its controller ID (omadac_id)", kind="omada", retryable=False)
        r = self.s.post(f"{self.base}/openapi/authorize/token", params={"grant_type": "client_credentials"},
                        json={"omadacId": cid, "client_id": self.c.username, "client_secret": self.c.password}, timeout=TIMEOUT)
        tok = (r.json().get("result") or {}).get("accessToken") if r.status_code == 200 else None
        if not tok:
            raise IntegrationError("Omada controller refused the Open API sign-in (check client ID/secret)", kind="omada")
        self.s.headers["Authorization"] = f"AccessToken={tok}"
        return cid

    def devices(self):
        cid = self._token()
        r = self.s.get(f"{self.base}/openapi/v1/{cid}/sites/{self.c.site}/devices", params={"page": 1, "pageSize": 1000},
                       timeout=TIMEOUT)
        if r.status_code != 200:
            raise IntegrationError(f"Omada controller answered {r.status_code} for the device list", kind="omada")
        res = r.json().get("result") or {}
        out = {}
        for d in res.get("data", res if isinstance(res, list) else []):
            out[_norm_mac(d.get("mac"))] = {"online": d.get("status") in (1, 14, "connected", "CONNECTED") or d.get("statusCategory") == 1,
                                             "clients": int(d.get("clientNum") or 0), "uptime": d.get("uptimeLong"),
                                             "firmware": str(d.get("firmwareVersion") or "")[:60], "ip": d.get("ip"),
                                             "name": d.get("name")}
        return out

    def restart(self, mac):
        cid = self._token()
        r = self.s.post(f"{self.base}/openapi/v1/{cid}/sites/{self.c.site}/devices/{mac.replace(':', '-')}/reboot",
                        timeout=TIMEOUT)
        if r.status_code != 200:
            raise IntegrationError(f"Omada controller refused the restart ({r.status_code})", kind="omada")
        return {"restarted": mac}


class RuijieController(ControllerClient):
    """Ruijie / Reyee Cloud Open API. url = cloud region (e.g. https://cloud-eu.ruijienetworks.com); either an Open API
    App ID + secret (username / password) or a personal access token (password, with extra.token_type = "personal")."""

    APP_TOKEN = "d63dss0a81e4415a889ac5b78fsc904a"  # fixed value Ruijie's Open API asks for on the token request

    def _token(self):
        if (self.c.extra or {}).get("token_type") == "personal":
            if not self.c.password:
                raise IntegrationError("Add the Ruijie Cloud personal access token", kind="ruijie", retryable=False)
            return self.c.password
        r = self.s.post(f"{self.base}/service/api/oauth20/client/access_token", params={"token": self.APP_TOKEN},
                        json={"appid": self.c.username, "secret": self.c.password}, timeout=TIMEOUT)
        tok = r.json().get("accessToken") if r.status_code == 200 else None
        if not tok:
            raise IntegrationError("Ruijie Cloud refused the sign-in (check the App ID and secret, and the region)", kind="ruijie")
        return tok

    def devices(self):
        tok = self._token()
        params = {"access_token": tok, "page": 1, "per_page": 500}
        if self.c.site and self.c.site != "default":
            params["group_id"] = self.c.site
        r = self.s.get(f"{self.base}/service/api/maint/devices", params=params, timeout=TIMEOUT)
        body = r.json() if r.status_code == 200 else {}
        if r.status_code != 200 or body.get("code") not in (0, None):
            raise IntegrationError(f"Ruijie Cloud answered {r.status_code} {body.get('msg', '')} for the device list".strip(), kind="ruijie")
        out = {}
        for d in body.get("deviceList") or body.get("list") or []:
            mac = _norm_mac(d.get("mac") or d.get("macAddress"))
            if mac:
                out[mac] = {"online": str(d.get("onlineStatus", "")).upper() in ("ON", "ONLINE", "1"), "clients": int(d.get("staCount") or d.get("clientNum") or 0),
                            "uptime": None, "firmware": str(d.get("softwareVersion") or "")[:60], "ip": d.get("localIp") or d.get("ip"),
                            "name": d.get("aliasName") or d.get("name") or d.get("serialNumber"), "model": d.get("productClass") or d.get("productType")}
        return out

    def restart(self, mac):
        raise IntegrationError("Restarting through Ruijie Cloud isn't available from NetPilot yet — restart it in Ruijie Cloud, "
                               "or set the MikroTik PoE port that powers it", kind="ruijie", retryable=False)


def controller_client(c: APController):
    if c.url.startswith("demo"):
        return DemoController(c)
    return {"unifi": UniFiController, "omada": OmadaController, "ruijie": RuijieController}[c.vendor](c)


def test_controller(c: APController):
    """Sign in and read the device list: returns how many devices it sees."""
    try:
        devs = controller_client(c).devices()
    except (IntegrationError, requests.RequestException, ValueError) as exc:
        c.last_error = str(exc)[:255]
        c.save(update_fields=["last_error", "updated_at"])
        raise IntegrationError(f"Couldn't use the controller: {exc}", kind=c.vendor) from exc
    c.last_ok_at, c.last_error = timezone.now(), ""
    c.save(update_fields=["last_ok_at", "last_error", "updated_at"])
    return {"devices": len(devs)}


# ------------------------------------------------------------------------------------------------ the check
def _mark(ap, online, via, *, ping_ms=None, clients=None, uptime=None, firmware=None, error=""):
    now = timezone.now()
    ap.status = "online" if online else "offline"
    ap.checked_via, ap.last_checked_at, ap.last_error = via, now, (error or "")[:255]
    if online:
        ap.last_seen_at, ap.offline_since = now, None
    elif ap.offline_since is None:
        ap.offline_since = now
    if ping_ms is not None or online is False:
        ap.ping_ms = ping_ms
    if clients is not None:
        ap.connected_clients = clients
    elif not online:
        ap.connected_clients = 0
    if uptime is not None:
        try:
            ap.uptime_seconds = int(uptime)
        except (TypeError, ValueError):
            pass
    if firmware:
        ap.firmware = firmware[:60]
    ap.save()


def poll_all():
    aps = list(AccessPoint.objects.filter(monitoring_enabled=True).select_related("router", "controller"))
    by_controller, by_router = {}, {}
    for ap in aps:
        if ap.controller_id and ap.vendor in ("unifi", "omada", "ruijie") and _norm_mac(ap.mac_address):
            by_controller.setdefault(ap.controller, []).append(ap)
        elif ap.router_id:
            by_router.setdefault(ap.router, []).append(ap)
        else:
            ap.status, ap.last_error = "unknown", "Not connected to a router or controller in NetPilot yet"
            ap.save(update_fields=["status", "last_error", "updated_at"])

    # 1. controllers (UniFi / Omada)
    for ctrl, group in by_controller.items():
        try:
            devs = controller_client(ctrl).devices()
            ctrl.last_ok_at, ctrl.last_error = timezone.now(), ""
            ctrl.save(update_fields=["last_ok_at", "last_error", "updated_at"])
        except (IntegrationError, requests.RequestException, ValueError) as exc:
            ctrl.last_error = str(exc)[:255]
            ctrl.save(update_fields=["last_error", "updated_at"])
            # Controller unreachable: fall back to checking through the router where we can.
            for ap in group:
                if ap.router_id:
                    by_router.setdefault(ap.router, []).append(ap)
                else:
                    ap.status, ap.last_error = "unknown", f"Controller unreachable: {exc}"[:255]
                    ap.save(update_fields=["status", "last_error", "updated_at"])
            continue
        for ap in group:
            d = devs.get(_norm_mac(ap.mac_address))
            if d is None:
                _mark(ap, False, "controller", error="Not found on the controller (check its MAC address)")
            else:
                _mark(ap, d["online"], "controller", clients=d["clients"], uptime=d.get("uptime"), firmware=d.get("firmware"))

    # 2. through the MikroTik router (any brand)
    for router, group in by_router.items():
        try:
            client = mikrotik.client_for(router)
        except IntegrationError as exc:
            for ap in group:
                ap.status, ap.last_error = "unknown", f"Router {router.name}: {exc}"[:255]
                ap.save(update_fields=["status", "last_error", "updated_at"])
            continue
        try:
            wifi = None
            if any(a.vendor == "mikrotik" for a in group):
                try:
                    wifi = client.wifi_clients()
                except IntegrationError:
                    wifi = None
            for ap in group:
                if not ap.ip_address:
                    ap.status, ap.last_error = "unknown", "Add its fixed IP address so the router can check it"
                    ap.save(update_fields=["status", "last_error", "updated_at"])
                    continue
                try:
                    p = client.ping(ap.ip_address, count=2)
                except IntegrationError as exc:
                    if exc.retryable is False:
                        ap.status, ap.last_error = "unknown", str(exc)[:255]
                        ap.save(update_fields=["status", "last_error", "updated_at"])
                        continue
                    # Router itself unreachable / agent quiet: we can't tell, don't call the AP down.
                    ap.status, ap.last_error = "unknown", f"Can't check right now: {exc}"[:255]
                    ap.save(update_fields=["status", "last_error", "updated_at"])
                    continue
                clients = None
                if ap.vendor == "mikrotik" and wifi is not None:
                    key = (ap.radio_name or ap.name).lower()
                    clients = sum(1 for w in wifi if key and key in str(w.get("interface", "")).lower())
                _mark(ap, (p.get("received") or 0) > 0, "router", ping_ms=p.get("avg_ms"), clients=clients,
                      error="" if p.get("received") else f"{router.name} can't reach {ap.ip_address}")
        finally:
            if hasattr(client, "close"):
                client.close()

    from django.db.models import Count

    out = {"checked": len(aps), "online": 0, "offline": 0, "unknown": 0}
    for row in AccessPoint.objects.filter(monitoring_enabled=True).values("status").annotate(n=Count("id")):
        out[row["status"]] = row["n"]
    _alerts()
    return out


def affected_customers(ap):
    from apps.hotspot.models import HotspotSession

    from apps.subscriptions.models import Subscription

    # Home customers whose service address is served by this access point and who have a running plan.
    homes = (Subscription.objects.filter(location__access_point=ap, status__in=("active", "grace"))
             .values("customer_id").distinct().count())
    wifi = (HotspotSession.objects.filter(location=ap.location, status="active", expires_at__gt=timezone.now()).count()
            if ap.location_id else 0)
    return homes, wifi


def _alerts():
    from apps.core.models import SecurityAlert
    from apps.core.operations import _alert

    now = timezone.now()
    down = list(AccessPoint.objects.filter(monitoring_enabled=True, status="offline", offline_since__lt=now - DOWN_ALERT_AFTER)
                .select_related("location", "router"))
    if down:
        parts = []
        for ap in down[:20]:
            homes, wifi = affected_customers(ap)
            where = ap.location.name if ap.location_id else (ap.router.name if ap.router_id else "")
            extra = ", ".join(x for x in (f"{homes} home customer(s)" if homes else "", f"{wifi} paid Wi-Fi user(s)" if wifi else "") if x)
            parts.append(f"{ap.name}" + (f" ({where})" if where else "") + (f" — {extra}" if extra else ""))
        _alert("ops.access_points_down", "critical", f"{len(down)} access point(s) down for 5+ minutes",
               "; ".join(parts) + (" …" if len(down) > 20 else "") + ". Restart them from Network → Access points, "
               "check power/cable, or send a technician.")
    else:
        SecurityAlert.objects.filter(code="ops.access_points_down", acknowledged_at__isnull=True).update(acknowledged_at=now)
    full = [ap for ap in AccessPoint.objects.filter(monitoring_enabled=True, status="online", max_clients__gt=0)
            if ap.connected_clients >= FULL_AT * ap.max_clients]
    if full:
        _alert("ops.access_points_full", "warning", f"{len(full)} access point(s) nearly full",
               "; ".join(f"{ap.name}: {ap.connected_clients}/{ap.max_clients} devices" for ap in full[:20])
               + ". New users may get slow or no Wi-Fi: add an access point nearby or move it.")
    else:
        SecurityAlert.objects.filter(code="ops.access_points_full", acknowledged_at__isnull=True).update(acknowledged_at=now)


# ------------------------------------------------------------------------------------------------ restart
def can_restart(ap):
    if ap.controller_id and ap.vendor in ("unifi", "omada") and _norm_mac(ap.mac_address):
        return "controller"
    if ap.router_id and ap.router_port:
        return "poe"
    return None


def restart(ap, by):
    how = can_restart(ap)
    if how == "controller":
        result = controller_client(ap.controller).restart(_norm_mac(ap.mac_address))
    elif how == "poe":
        result = mikrotik.call(ap.router, "poe_cycle", ap.router_port)
    else:
        raise ValueError("NetPilot can't restart this access point yet: add its controller (UniFi/Omada), or the "
                         "MikroTik PoE port that powers it.")
    ap.restarted_at = timezone.now()
    ap.save(update_fields=["restarted_at", "updated_at"])
    audit("network.access_point_restarted", category="network", target=ap, metadata={"how": how}, actor=by)
    return {"how": how, **(result if isinstance(result, dict) else {})}
