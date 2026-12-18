"""Wireless links, switches and UPS / battery systems watched over SNMP (read-only).

Behind Starlink NetPilot can't reach a site's LAN, so the site agent reads these devices every minute and sends the
answers with its report. Devices NetPilot can reach directly ("direct") are read from here every 5 minutes.
Each profile says which readings to ask for and how to judge them (weak link, port down, running on battery).
"""
import hashlib
import math
import time

from django.utils import timezone

from .models import SnmpDevice

SYS = {"sys_descr": "1.3.6.1.2.1.1.1.0", "sys_uptime": "1.3.6.1.2.1.1.3.0", "sys_name": "1.3.6.1.2.1.1.5.0"}
UBNT = "1.3.6.1.4.1.41112.1.4"
PROFILES = {
    "ubiquiti_airmax": {
        "get": {"signal_dbm": f"{UBNT}.5.1.5.1", "noise_dbm": f"{UBNT}.5.1.8.1", "ccq_percent": f"{UBNT}.5.1.7.1",
                "tx_rate_kbps": f"{UBNT}.5.1.9.1", "rx_rate_kbps": f"{UBNT}.5.1.10.1", "stations": f"{UBNT}.5.1.15.1",
                "airmax_quality": f"{UBNT}.6.1.3.1", "airmax_capacity": f"{UBNT}.6.1.4.1"},
        "walk": {},
    },
    "mikrotik_wireless": {
        # MIKROTIK-MIB registration table: signal strength (dBm) of each connected radio
        "get": {}, "walk": {"signal_dbm": "1.3.6.1.4.1.14988.1.1.1.2.1.3", "tx_rate_bps": "1.3.6.1.4.1.14988.1.1.1.2.1.8"},
    },
    "generic_wireless": {"get": {}, "walk": {}},
    "switch": {"get": {"ports_total": "1.3.6.1.2.1.2.1.0"}, "walk": {"port_status": "1.3.6.1.2.1.2.2.1.8"}},
    "ups_standard": {
        "get": {"battery_status": "1.3.6.1.2.1.33.1.2.1.0", "runtime_min": "1.3.6.1.2.1.33.1.2.3.0",
                "charge_percent": "1.3.6.1.2.1.33.1.2.4.0", "output_source": "1.3.6.1.2.1.33.1.4.1.0",
                "input_voltage": "1.3.6.1.2.1.33.1.3.3.1.3.1", "load_percent": "1.3.6.1.2.1.33.1.4.4.1.5.1"},
        "walk": {},
    },
    "ups_apc": {
        "get": {"battery_status": "1.3.6.1.4.1.318.1.1.1.2.1.1.0", "charge_percent": "1.3.6.1.4.1.318.1.1.1.2.2.1.0",
                "runtime_ticks": "1.3.6.1.4.1.318.1.1.1.2.2.3.0", "output_status": "1.3.6.1.4.1.318.1.1.1.4.1.1.0",
                "input_voltage": "1.3.6.1.4.1.318.1.1.1.3.2.1.0", "load_percent": "1.3.6.1.4.1.318.1.1.1.4.2.3.0"},
        "walk": {},
    },
    "generic": {"get": {}, "walk": {}},
}


def plan(dev):
    """What to read from ``dev``: {"get": {name: oid}, "walk": {name: oid}}."""
    p = PROFILES.get(dev.profile, PROFILES["generic"])
    get = {**SYS, **p["get"]}
    for label, oid in (dev.extra_oids or {}).items():
        if isinstance(oid, str) and oid.replace(".", "").isdigit():
            get[f"x:{str(label)[:40]}"] = oid.strip(".")
    return {"get": get, "walk": dict(p["walk"])}


def watch_list(node_id):
    """Sent to a site's agent: the devices it should read and how."""
    out = []
    for d in SnmpDevice.objects.filter(monitoring_enabled=True, reach="agent", node_id=node_id, is_demo=False):
        out.append({"id": d.pk, "host": d.host, "port": d.snmp_port, "community": d.community, **plan(d)})
    return out


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def judge(dev, raw):
    """Turn raw SNMP answers into readings people understand, and say what (if anything) is wrong."""
    get, walk = raw.get("get") or {}, raw.get("walk") or {}
    r, problems = {}, []
    up = _num(get.get("sys_uptime"))
    if up is not None:
        r["uptime_seconds"] = int(up // 100)
    if get.get("sys_name"):
        r["name"] = str(get["sys_name"])[:80]
    if get.get("sys_descr"):
        r["model"] = str(get["sys_descr"])[:120]
    if dev.profile == "ubiquiti_airmax":
        for k in ("signal_dbm", "noise_dbm", "ccq_percent", "stations", "airmax_quality", "airmax_capacity"):
            if _num(get.get(k)) is not None:
                r[k] = _num(get.get(k))
        for k in ("tx_rate_kbps", "rx_rate_kbps"):
            v = _num(get.get(k))
            if v is not None:
                r[k.replace("_kbps", "_mbps")] = round(v / 1000, 1)
        if "signal_dbm" in r and "noise_dbm" in r:
            r["snr_db"] = round(r["signal_dbm"] - r["noise_dbm"], 1)
    elif dev.profile == "mikrotik_wireless":
        sig = [_num(v) for v in (walk.get("signal_dbm") or []) if _num(v) is not None]
        if sig:
            r["signal_dbm"], r["stations"] = min(sig), len(sig)
        rates = [_num(v) for v in (walk.get("tx_rate_bps") or []) if _num(v)]
        if rates:
            r["tx_rate_mbps"] = round(min(rates) / 1e6, 1)
    elif dev.profile == "switch":
        st = [int(_num(v) or 0) for v in (walk.get("port_status") or [])]
        if st:
            r["ports_up"], r["ports_down"] = st.count(1), sum(1 for s in st if s == 2)
        if _num(get.get("ports_total")) is not None:
            r["ports_total"] = int(_num(get["ports_total"]))
    elif dev.profile in ("ups_standard", "ups_apc"):
        for k in ("charge_percent", "input_voltage", "load_percent"):
            if _num(get.get(k)) is not None:
                r[k] = _num(get[k])
        if dev.profile == "ups_standard":
            if _num(get.get("runtime_min")) is not None:
                r["runtime_min"] = _num(get["runtime_min"])
            src = _num(get.get("output_source"))
            r["on_battery"] = src == 5 if src is not None else None
            bat = _num(get.get("battery_status"))
            r["battery_low"] = bat in (3, 4) if bat is not None else None
        else:
            if _num(get.get("runtime_ticks")) is not None:
                r["runtime_min"] = round(_num(get["runtime_ticks"]) / 6000, 1)
            out = _num(get.get("output_status"))
            r["on_battery"] = out == 3 if out is not None else None
            bat = _num(get.get("battery_status"))
            r["battery_low"] = bat == 3 if bat is not None else None
    for k, v in get.items():
        if k.startswith("x:"):
            r[k[2:]] = v
    # what's wrong
    if dev.kind == "wireless_link" or dev.profile in ("ubiquiti_airmax", "mikrotik_wireless"):
        if r.get("signal_dbm") is not None and r["signal_dbm"] < dev.signal_alert_dbm:
            problems.append(f"Weak link signal {r['signal_dbm']:.0f} dBm (want better than {dev.signal_alert_dbm:.0f})")
        if r.get("ccq_percent") is not None and r["ccq_percent"] < 60:
            problems.append(f"Link quality low (CCQ {r['ccq_percent']:.0f}%)")
        if r.get("stations") == 0:
            problems.append("No radio connected on the other end")
    if dev.profile == "switch" and r.get("ports_down"):
        r["note"] = f"{r['ports_down']} port(s) with no cable/link"
    if dev.profile in ("ups_standard", "ups_apc"):
        if r.get("on_battery"):
            problems.append("Mains power is off — running on battery" + (f" ({r['runtime_min']:.0f} min left)" if r.get("runtime_min") else ""))
        if r.get("battery_low") or (r.get("charge_percent") is not None and r["charge_percent"] < dev.battery_alert_percent):
            problems.append(f"Battery low ({r.get('charge_percent', '?')}%)")
    return r, "; ".join(problems)


def record(dev, ok, raw=None, error=""):
    now = timezone.now()
    dev.last_checked_at = now
    if not ok:
        dev.status, dev.last_error = "offline", str(error or "No answer")[:255]
        dev.save(update_fields=["status", "last_error", "last_checked_at", "updated_at"])
        return dev
    dev.readings, dev.problem = judge(dev, raw or {})
    dev.readings["at"] = now.isoformat()
    dev.problem = dev.problem[:200]
    dev.status = "degraded" if dev.problem else "online"
    dev.last_error, dev.last_seen_at = "", now
    dev.save()
    return dev


def ingest(node_id, items):
    """Readings sent by a site agent."""
    n = 0
    for it in (items or [])[:200]:
        if not isinstance(it, dict):
            continue
        dev = SnmpDevice.objects.filter(pk=it.get("id"), node_id=node_id, reach="agent").first()
        if not dev:
            continue
        raw = {"get": {k: v for k, v in (it.get("get") or {}).items() if isinstance(k, str)},
               "walk": {k: list(v)[:512] for k, v in (it.get("walk") or {}).items() if isinstance(v, list)}}
        record(dev, bool(it.get("ok")), raw, it.get("error", ""))
        n += 1
    return n


def _demo_raw(dev):
    seed = int(hashlib.md5(str(dev.pk).encode()).hexdigest()[:4], 16)
    wob = math.sin(time.time() / 600 + seed)
    get = {"sys_uptime": (86400 * 9 + seed) * 100, "sys_name": dev.name, "sys_descr": f"{dev.get_profile_display()} (demo)"}
    walk = {}
    if dev.profile == "ubiquiti_airmax":
        get.update(signal_dbm=-58 - seed % 8 + round(3 * wob), noise_dbm=-94, ccq_percent=88 + seed % 10, tx_rate_kbps=300000,
                   rx_rate_kbps=270000, stations=1, airmax_quality=85, airmax_capacity=78)
    elif dev.profile == "mikrotik_wireless":
        walk = {"signal_dbm": [-61 + round(3 * wob)], "tx_rate_bps": [234000000]}
    elif dev.profile == "switch":
        get["ports_total"] = 10
        walk = {"port_status": [1, 1, 1, 1, 2, 2, 1, 2, 2, 1]}
    elif dev.profile in ("ups_standard", "ups_apc"):
        get.update(battery_status=2, charge_percent=96, runtime_min=48, runtime_ticks=48 * 6000, output_source=3, output_status=2,
                   input_voltage=238, load_percent=31)
    return {"get": get, "walk": walk}


def poll_direct():
    """Every 5 minutes: devices NetPilot reaches itself, and labelled demo devices."""
    from apps.ops.snmp import SnmpClient, SnmpError

    done = 0
    for dev in SnmpDevice.objects.filter(monitoring_enabled=True).exclude(reach="agent", is_demo=False):
        if dev.is_demo:
            record(dev, True, _demo_raw(dev))
            done += 1
            continue
        try:
            done += 1
            record(dev, True, read(SnmpClient(dev.host, dev.snmp_port, dev.community, timeout=3), plan(dev)))
        except (SnmpError, OSError, ValueError) as exc:
            record(dev, False, error=str(exc))
    _alerts()
    return done


def read(client, p):
    names = list(p["get"].items())
    got = {}
    for i in range(0, len(names), 10):
        chunk = names[i:i + 10]
        try:
            ans = client.get(*[o for _, o in chunk])
        except Exception:  # noqa: BLE001 — one unknown OID makes some devices refuse the whole request: ask one by one
            ans = {}
            for _, o in chunk:
                try:
                    ans.update(client.get(o))
                except Exception:  # noqa: BLE001
                    pass
        for name, oid in chunk:
            if ans.get(oid) is not None:
                got[name] = ans[oid]
    if not got:
        raise ValueError("The device answered nothing — check the SNMP community and that SNMP is switched on")
    walks = {name: [v for _, v in client.walk(oid, limit=512)] for name, oid in p["walk"].items()}
    return {"get": got, "walk": walks}


def _alerts():
    from apps.core.models import SecurityAlert
    from apps.core.operations import _alert

    now = timezone.now()
    for kind, code, title in (("ups", "ops.power_on_battery", "site(s) running on battery"),
                              ("wireless_link", "ops.wireless_link_weak", "wireless link(s) weak or down")):
        bad = [d for d in SnmpDevice.objects.filter(monitoring_enabled=True, kind=kind) if d.status in ("degraded", "offline")
               and (d.status == "degraded" or (d.last_seen_at and (now - d.last_seen_at).total_seconds() > 600))]
        if bad:
            _alert(code, "critical" if kind == "ups" else "warning", f"{len(bad)} {title}",
                   "; ".join(f"{d.name}: {d.problem or d.last_error or 'not answering'}" for d in bad[:20]))
        else:
            SecurityAlert.objects.filter(code=code, acknowledged_at__isnull=True).update(acknowledged_at=now)
