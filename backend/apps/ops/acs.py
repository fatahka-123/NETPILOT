"""GenieACS (TR-069) connection: settings, sync of customer routers, and sending changes to them.

Changes are sent to GenieACS as tasks with a "connection request", so a router that is online gets them within
seconds; one that is off gets them at its next check-in (GenieACS keeps the task). Nothing is sent to sample devices.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from urllib.parse import quote

from django.utils import timezone

logger = logging.getLogger(__name__)
KEY = "ops.genieacs"
TIMEOUT = 15

# Standard parameter paths. TR-098 = "InternetGatewayDevice." (most Huawei/ZTE ONTs), TR-181 = "Device." (newer models).
PATHS = {
    "InternetGatewayDevice": {
        "ssid": "InternetGatewayDevice.LANDevice.1.WLANConfiguration.1.SSID",
        "wifi_password": "InternetGatewayDevice.LANDevice.1.WLANConfiguration.1.PreSharedKey.1.KeyPassphrase",
        "username": "InternetGatewayDevice.WANDevice.1.WANConnectionDevice.1.WANPPPConnection.1.Username",
        "password": "InternetGatewayDevice.WANDevice.1.WANConnectionDevice.1.WANPPPConnection.1.Password",
        "firmware": "InternetGatewayDevice.DeviceInfo.SoftwareVersion",
        "ip": "InternetGatewayDevice.WANDevice.1.WANConnectionDevice.1.WANPPPConnection.1.ExternalIPAddress",
    },
    "Device": {
        "ssid": "Device.WiFi.SSID.1.SSID",
        "wifi_password": "Device.WiFi.AccessPoint.1.Security.KeyPassphrase",
        "username": "Device.PPP.Interface.1.Username",
        "password": "Device.PPP.Interface.1.Password",
        "firmware": "Device.DeviceInfo.SoftwareVersion",
        "ip": "Device.IP.Interface.1.IPv4Address.1.IPAddress",
    },
}

# Fibre light level: vendors put it in different places, so try the usual ones in order.
RX_PATHS = {
    "InternetGatewayDevice": ["InternetGatewayDevice.WANDevice.1.X_GponInterafceConfig.RXPower",  # Huawei (their spelling)
                              "InternetGatewayDevice.WANDevice.1.X_ZTE-COM_WANPONInterfaceConfig.RXPower",
                              "InternetGatewayDevice.WANDevice.1.X_CT-COM_GponInterfaceConfig.RXPower"],
    "Device": ["Device.Optical.Interface.1.OpticalSignalLevel"],
}


def rx_dbm(v):
    """Turn a reported light level into dBm (it comes as dBm, thousandths of dBm, or tenths of a microwatt)."""
    import math

    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if x > 0:  # tenths of a microwatt (Chinese-telecom style)
        x = 10 * math.log10(x / 10 / 1000)
    elif x < -100:  # thousandths of a dBm (TR-181)
        x = x / 1000
    return round(x, 2) if -45 <= x <= 10 else None


class AcsError(Exception):
    pass


# ------------------------------------------------------------------------------------------------ settings
def settings_get(with_password=False):
    from apps.core.crypto import decrypt_value
    from apps.core.models import SystemSetting

    raw = SystemSetting.get(KEY, {}) or {}
    out = {"url": raw.get("url", ""), "username": raw.get("username", ""), "has_password": bool(raw.get("password_enc")),
           "auto_sync": raw.get("auto_sync", True), "last_sync_at": raw.get("last_sync_at"), "last_error": raw.get("last_error", "")}
    if with_password and raw.get("password_enc"):
        try:
            out["password"] = decrypt_value(raw["password_enc"])
        except Exception:  # noqa: BLE001 — a key change makes the old password unreadable; treat as no password
            out["password"] = ""
    return out


def settings_save(data, by=None):
    from apps.core.crypto import encrypt_value
    from apps.core.models import SystemSetting

    obj, _ = SystemSetting.objects.get_or_create(key=KEY, defaults={"category": "network", "value": {},
                                                                    "description": "GenieACS (TR-069) connection"})
    v = dict(obj.value or {})
    if "url" in data:
        url = str(data.get("url") or "").strip().rstrip("/")
        if url and not url.startswith(("http://", "https://")):
            raise AcsError("The address starts with http:// or https:// — e.g. http://203.0.113.10:7557")
        v["url"] = url[:200]
    if "username" in data:
        v["username"] = str(data.get("username") or "").strip()[:80]
    if data.get("password"):
        v["password_enc"] = encrypt_value(str(data["password"])[:200])
    if data.get("clear_password"):
        v.pop("password_enc", None)
    if "auto_sync" in data:
        v["auto_sync"] = bool(data["auto_sync"])
    obj.value = v
    obj.save(update_fields=["value", "updated_at"])
    return settings_get()


def _note(**kw):
    from apps.core.models import SystemSetting

    obj = SystemSetting.objects.filter(key=KEY).first()
    if obj:
        obj.value = {**(obj.value or {}), **kw}
        obj.save(update_fields=["value", "updated_at"])


def connected():
    return bool(settings_get()["url"])


def _request(method, path, **kw):
    import requests

    cfg = settings_get(with_password=True)
    if not cfg["url"]:
        raise AcsError("GenieACS isn't connected yet — add its address in TR-069 → Setup.")
    auth = (cfg["username"], cfg.get("password", "")) if cfg["username"] else None
    try:
        r = requests.request(method, cfg["url"] + path, auth=auth, timeout=TIMEOUT, **kw)
    except requests.RequestException as exc:
        raise AcsError(f"Couldn't reach GenieACS at {cfg['url']} ({exc.__class__.__name__}).") from exc
    if r.status_code in (401, 403):
        raise AcsError("GenieACS refused the username/password.")
    if r.status_code == 404 and "/tasks" in path:
        raise AcsError("GenieACS doesn't know this router any more (it may have been removed there).")
    if r.status_code >= 400:
        raise AcsError(f"GenieACS answered {r.status_code}: {r.text[:160]}")
    return r


def test():
    try:
        r = _request("GET", "/devices", params={"projection": "_id", "limit": "1000"})
        n = len(r.json())
    except AcsError as exc:
        return {"ok": False, "detail": str(exc)}
    except ValueError:
        return {"ok": False, "detail": "That address answered, but not like GenieACS (use the NBI port, usually 7557)."}
    return {"ok": True, "detail": f"Connected — GenieACS has {n} router{'s' if n != 1 else ''}.", "count": n}


# ------------------------------------------------------------------------------------------------ sync
def _val(d, path):
    cur = d
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur.get("_value") if isinstance(cur, dict) else None


def _dt(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def sync():
    """Read every router from GenieACS into NetPilot (status, model, Wi-Fi name, firmware, PPPoE login, WAN IP)."""
    from .models import ManagedDevice

    fields = ["_id", "_lastInform", "_deviceId"] + sorted({p for root in PATHS.values() for k, p in root.items()
                                                          if k not in ("wifi_password", "password")}
                                                         | {p for paths in RX_PATHS.values() for p in paths})
    try:
        r = _request("GET", "/devices", params={"projection": ",".join(fields)})
        rows = r.json()
    except AcsError as exc:
        _note(last_error=str(exc))
        raise
    except ValueError as exc:
        _note(last_error="GenieACS sent something unreadable.")
        raise AcsError("GenieACS sent something unreadable.") from exc
    now, n = timezone.now(), 0
    for d in rows:
        di = d.get("_deviceId", {}) or {}
        root = "Device" if "Device" in d and "InternetGatewayDevice" not in d else "InternetGatewayDevice"
        p = PATHS[root]
        last = _dt(d.get("_lastInform"))
        serial = (di.get("_SerialNumber") or d.get("_id") or "")[:60]
        if not serial:
            continue
        values = {"acs_id": str(d.get("_id", ""))[:200], "acs_root": root, "is_demo": False,
                  "model": (di.get("_ProductClass") or "")[:80], "manufacturer": (di.get("_Manufacturer") or "")[:60],
                  "last_inform_at": last, "online": bool(last) and now - last < timedelta(minutes=30)}
        for field, key in (("ssid", "ssid"), ("firmware", "firmware"), ("pppoe_username", "username")):
            v = _val(d, p[key])
            if v not in (None, ""):
                values[field] = str(v)[:64]
        ip = _val(d, p["ip"])
        if ip:
            values["ip_address"] = str(ip) if _is_ip(str(ip)) else None
        rx = next((x for x in (rx_dbm(_val(d, path)) for path in RX_PATHS[root]) if x is not None), None)
        if rx is not None:
            values["rx_power"] = rx
        dev, _ = ManagedDevice.objects.update_or_create(serial=serial, defaults=values)
        try:
            from . import fibre_care

            if rx is not None:
                fibre_care.record_signal(dev, rx, now)
            if not dev.welcomed_at:
                fibre_care.welcome(dev)
        except Exception:
            logger.exception("GenieACS sync extras for %s", serial)
        n += 1
    _note(last_sync_at=now.isoformat(), last_error="")
    return {"mode": "live", "count": n}


def _is_ip(s):
    import ipaddress

    try:
        ipaddress.ip_address(s)
        return True
    except ValueError:
        return False


def auto_sync():
    """Every few minutes from the scheduler, only when GenieACS is connected and auto-sync is on."""
    cfg = settings_get()
    if not cfg["url"] or not cfg["auto_sync"]:
        return None
    try:
        return sync()
    except AcsError as exc:
        logger.warning("GenieACS sync: %s", exc)
        return {"error": str(exc)}


# ------------------------------------------------------------------------------------------------ commands
def check_command(kind, data):
    """Plain checks before anything is sent. Returns the cleaned values."""
    if kind not in ("reboot", "wifi", "pppoe", "factory_reset"):
        raise AcsError("Choose what to send: Wi-Fi, PPPoE login, restart or factory reset.")
    out = {}
    if kind == "wifi":
        ssid, pw = str(data.get("ssid") or "").strip(), str(data.get("wifi_password") or "")
        if not ssid and not pw:
            raise AcsError("Type a new Wi-Fi name, a new password, or both.")
        if ssid:
            if len(ssid) > 32:
                raise AcsError("Wi-Fi names are at most 32 characters.")
            out["ssid"] = ssid
        if pw:
            if not 8 <= len(pw) <= 63:
                raise AcsError("Wi-Fi passwords are 8 to 63 characters.")
            out["wifi_password"] = pw
    if kind == "pppoe":
        user, pw = str(data.get("username") or "").strip(), str(data.get("password") or "")
        if not user or not pw:
            raise AcsError("Type both the PPPoE username and password (they must match the customer's PPPoE account).")
        out.update(username=user[:64], password=pw[:64])
    return out


def send(device, kind, values):
    """Send one change to GenieACS. Returns "done" (router took it now) or "queued" (it gets it at its next check-in)."""
    if not device.acs_id:
        raise AcsError("This router hasn't been read from GenieACS yet — press “Check GenieACS now” first.")
    if kind == "reboot":
        task = {"name": "reboot"}
    elif kind == "factory_reset":
        task = {"name": "factoryReset"}
    else:
        p = PATHS.get(device.acs_root or "InternetGatewayDevice", PATHS["InternetGatewayDevice"])
        task = {"name": "setParameterValues",
                "parameterValues": [[p[k], v, "xsd:string"] for k, v in values.items() if k in p]}
    r = _request("POST", f"/devices/{quote(device.acs_id, safe='')}/tasks", params={"connection_request": "", "timeout": "3000"}, json=task)
    return "done" if r.status_code == 200 else "queued"
