"""Devices: one read-only list of every piece of network equipment — Starlink dishes, MikroTik routers, access
points, customer home routers, fibre boxes (ONU) and TR-069 routers — with health, performance and a link to the
page where it's managed. Nothing here changes a device; each type keeps its own page for setup and actions."""
from django.utils import timezone

TYPES = {
    "starlink": ("Starlink dishes", "/admin/devices/starlink"),
    "router": ("MikroTik routers", "/admin/ops/routers"),
    "access_point": ("Access points", "/admin/devices/access-points"),
    "customer_router": ("Customer routers", "/admin/customer-routers"),
    "olt": ("OLTs", "/admin/devices/olts"),
    "onu": ("Fibre boxes (ONU)", "/admin/ops/olt"),
    "tr069": ("TR-069 routers", "/admin/ops/acs"),
    "controller": ("Wi-Fi controllers", "/admin/devices/omada"),
    "wireless_link": ("Wireless links", "/admin/devices/links"),
    "switch": ("Switches", "/admin/devices/links"),
    "ups": ("UPS / batteries", "/admin/devices/links"),
}
SNMP_METRICS = {"signal_dbm": ("Signal", " dBm"), "ccq_percent": ("CCQ", "%"), "snr_db": ("SNR", " dB"), "tx_rate_mbps": ("Speed", " Mbps"),
                "ports_up": ("Ports up", ""), "ports_down": ("Ports down", ""), "charge_percent": ("Battery", "%"),
                "runtime_min": ("Runtime", " min"), "input_voltage": ("Mains", " V"), "load_percent": ("Load", "%")}
CONTROLLER_PAGE = {"omada": "/admin/devices/omada", "ruijie": "/admin/devices/ruijie", "unifi": "/admin/devices/access-points"}
ONLINE = {"online", "active"}


def _ago(dt, now):
    if not dt:
        return None
    s = int((now - dt).total_seconds())
    if s < 90:
        return "just now"
    if s < 3600:
        return f"{s // 60} min ago"
    if s < 86400:
        return f"{s // 3600} h ago"
    return f"{s // 86400} d ago"


def _uptime(sec):
    if not sec:
        return None
    d, r = divmod(int(sec), 86400)
    h, r = divmod(r, 3600)
    return f"{d}d {h}h" if d else f"{h}h {r // 60}m"


def _row(kind, id, sample, name, status, now, *, where="", model="", ip="", last_seen=None, metrics=None, problem="", href=None):
    label, default_href = TYPES[kind]
    href = href or default_href
    from apps.network.freshness import quiet_text

    health = "online" if status in ONLINE else "offline" if status in ("offline", "los", "down") else "warning" if status in ("degraded", "warning") else "unknown"
    quiet = quiet_text(kind, last_seen, now) if health in ("online", "warning") else ""
    if quiet:  # it said "online" once, but nothing has been heard since: don't keep showing it as fine
        health, problem = "warning", "; ".join(x for x in (quiet, problem) if x)
    elif health == "online" and problem:
        health = "warning"
    return {"key": f"{kind}-{id}", "id": id, "type": kind, "type_label": label, "name": name or "—", "status": status, "health": health,
            "where": where or "", "model": model or "", "ip": ip or "", "last_seen": last_seen, "last_seen_text": _ago(last_seen, now),
            "metrics": [m for m in (metrics or []) if m[1] not in (None, "")], "problem": problem, "href": href, "sample": bool(sample)}


def collect(kind=None):
    from apps.network.models import AccessPoint, CustomerRouter, Router, StarlinkTerminal

    from .models import ManagedDevice, OpticalUnit

    now = timezone.now()
    rows = []
    if kind in (None, "starlink"):
        for t in StarlinkTerminal.objects.select_related("node"):
            m = t.latest_metrics or {}
            lat, loss = m.get("latency_ms"), m.get("packet_loss_percent")
            prob = []
            if lat and lat > t.latency_alert_ms:
                prob.append(f"Slow: {round(lat)} ms")
            if loss and loss > t.loss_alert_percent:
                prob.append(f"Losing {loss}% of packets")
            if m.get("obstruction_percent"):
                if m["obstruction_percent"] > 2:
                    prob.append(f"{m['obstruction_percent']}% obstructed")
            rows.append(_row("starlink", t.id, t.is_demo, t.name, t.status, now, where=getattr(t.node, "name", ""), model=t.service_plan, ip=t.dish_ip,
                             last_seen=t.last_seen_at, problem="; ".join(prob), metrics=[
                                 ("Latency", f"{round(lat)} ms" if lat is not None else None),
                                 ("Loss", f"{loss}%" if loss is not None else None),
                                 ("Download", f"{round(m['downlink_throughput_bps'] / 1e6, 1)} Mbps" if m.get("downlink_throughput_bps") is not None else None),
                                 ("Upload", f"{round(m['uplink_throughput_bps'] / 1e6, 1)} Mbps" if m.get("uplink_throughput_bps") is not None else None),
                                 ("Obstructed", f"{m['obstruction_percent']}%" if m.get("obstruction_percent") is not None else None)]))
    if kind in (None, "router"):
        for r in Router.objects.select_related("node"):
            prob = []
            if r.cpu_load is not None and r.cpu_load >= r.cpu_alert_percent:
                prob.append(f"CPU {round(r.cpu_load)}%")
            if r.memory_used_percent is not None and r.memory_used_percent >= r.memory_alert_percent:
                prob.append(f"Memory {round(r.memory_used_percent)}% used")
            if r.status != "online" and r.last_poll_error:
                prob.append(r.last_poll_error[:80])
            rows.append(_row("router", r.id, r.is_demo, r.name, r.status, now, where=getattr(r.node, "name", ""), model=" ".join(x for x in (r.model, r.routeros_version and f"v{r.routeros_version}") if x),
                             ip=r.host, last_seen=(r.agent_reported_at or r.last_seen_at) if r.management == "agent" else r.last_seen_at,
                             problem="; ".join(prob), metrics=[
                                 ("CPU", f"{round(r.cpu_load)}%" if r.cpu_load is not None else None),
                                 ("Memory", f"{round(r.memory_used_percent)}% used" if r.memory_used_percent is not None else None),
                                 ("Users", r.active_sessions), ("Uptime", _uptime(r.uptime_seconds)),
                                 ("Reached", "Site agent" if r.management == "agent" else "Direct")]))
    if kind in (None, "access_point"):
        for a in AccessPoint.objects.select_related("router", "location"):
            full = a.max_clients and a.connected_clients >= a.max_clients
            rows.append(_row("access_point", a.id, a.is_demo, a.name, a.status, now, where=getattr(a.location, "name", "") or getattr(a.router, "name", ""),
                             model=a.make_model or a.get_vendor_display(), ip=a.ip_address, last_seen=a.last_seen_at or a.last_checked_at,
                             problem=(f"Full: {a.connected_clients}/{a.max_clients} users" if full else (a.last_error[:80] if a.status != "online" else "")),
                             metrics=[("Users", f"{a.connected_clients}/{a.max_clients}"), ("Ping", f"{round(a.ping_ms)} ms" if a.ping_ms is not None else None),
                                      ("Uptime", _uptime(a.uptime_seconds)), ("Wi-Fi", a.ssid)]))
    if kind in (None, "customer_router"):
        for c in CustomerRouter.objects.exclude(state="retired").select_related("customer__user"):
            fresh = c.last_seen_at and (now - c.last_seen_at).total_seconds() < 900
            st = "in_stock" if c.state == "in_stock" else ("online" if fresh else "offline") if c.last_seen_at else "waiting"
            prob = "Online but no internet" if fresh and c.internet_up is False else ("Switched off by admin" if not c.admin_enabled else "")
            rows.append(_row("customer_router", c.id, c.is_demo, c.label or c.serial_number, st, now,
                             where=c.customer.display_name if c.customer else "Not assigned", model=c.model or c.board, ip=c.last_ip,
                             last_seen=c.last_seen_at, problem=prob, metrics=[
                                 ("Internet", None if c.internet_up is None else ("Up" if c.internet_up else "Down")),
                                 ("CPU", f"{round(c.cpu_load)}%" if c.cpu_load is not None else None),
                                 ("Wi-Fi users", c.wifi_clients), ("Uptime", _uptime(c.uptime_seconds))]))
    if kind in (None, "olt"):
        from .models import OLT

        for o in OLT.objects.select_related("router", "node"):
            off = (o.onus_total or 0) - (o.onus_online or 0) if o.onus_online is not None else None
            rows.append(_row("olt", o.id, o.is_demo, o.name, o.status, now, where=getattr(o.node, "name", "") or o.router.name, model=o.get_brand_display(),
                             ip=o.lan_ip, last_seen=o.last_seen_at, problem=(o.last_error[:80] if o.status == "offline" else (f"{off} ONU(s) offline" if off else "")),
                             metrics=[("ONUs online", f"{o.onus_online}/{o.onus_total}" if o.onus_total is not None and o.onus_online is not None else o.onus_total),
                                      ("Uptime", _uptime(o.uptime_seconds)), ("Router", o.router.name)]))
    if kind in (None, "controller"):
        from apps.network.models import APController

        for c in APController.objects.all():
            st = "online" if c.last_ok_at and not c.last_error else ("offline" if c.last_error else "unknown")
            rows.append(_row("controller", c.id, c.is_demo, c.name, st, now, where=c.site if c.site != "default" else "", model=c.get_vendor_display(),
                             last_seen=c.last_ok_at, problem=c.last_error[:80], href=CONTROLLER_PAGE.get(c.vendor),
                             metrics=[("Access points", c.access_points.count()), ("Brand", c.get_vendor_display())]))
    if kind in (None, "onu"):
        for o in OpticalUnit.objects.select_related("customer"):
            weak = o.rx_power is not None and o.rx_power < -27
            rows.append(_row("onu", o.id, o.is_demo, o.serial, o.status, now, where=o.customer.display_name if o.customer else (o.olt_name or ""),
                             model=o.model, last_seen=o.last_seen_at,
                             problem="Fibre cut (no light)" if o.status == "los" else ("Weak signal" if weak else ""),
                             metrics=[("Signal", f"{o.rx_power} dBm" if o.rx_power is not None else None), ("OLT port", " ".join(x for x in (o.olt_name, o.port) if x))]))
    if kind in (None, "tr069"):
        for d in ManagedDevice.objects.select_related("customer"):
            rows.append(_row("tr069", d.id, d.is_demo, d.serial, "online" if d.online else "offline", now, where=d.customer.display_name if d.customer else "",
                             model=" ".join(x for x in (d.manufacturer, d.model) if x), ip=d.ip_address, last_seen=d.last_inform_at,
                             problem=f"{len(d.pending)} change(s) waiting" if d.pending else "",
                             metrics=[("Wi-Fi", d.ssid), ("Signal", f"{d.rx_power} dBm" if d.rx_power is not None else None), ("Firmware", d.firmware)]))
    if kind in (None, "wireless_link", "switch", "ups"):
        from apps.network.models import SnmpDevice

        qs = SnmpDevice.objects.select_related("node")
        if kind:
            qs = qs.filter(kind=kind)
        for d in qs.exclude(kind="other"):
            r = d.readings or {}
            metrics = [(lab, f"{r[k]}{unit}") for k, (lab, unit) in SNMP_METRICS.items() if r.get(k) is not None][:4]
            metrics.append(("Uptime", _uptime(r.get("uptime_seconds"))))
            if r.get("on_battery") is not None:
                metrics.append(("Power", "Battery" if r["on_battery"] else "Mains"))
            rows.append(_row(d.kind, d.id, d.is_demo, d.name, d.status, now, where=getattr(d.node, "name", "") + (f" → {d.link_peer}" if d.link_peer else ""),
                             model=d.get_profile_display().split(" (")[0], ip=d.host, last_seen=d.last_seen_at,
                             problem=d.problem or (d.last_error[:80] if d.status == "offline" else ""), metrics=metrics))
    order = {"offline": 0, "warning": 1, "unknown": 2, "online": 3}
    rows.sort(key=lambda r: (order[r["health"]], list(TYPES).index(r["type"]), r["name"].lower()))
    return rows


def summary(rows):
    out = []
    for k, (label, href) in TYPES.items():
        rs = [r for r in rows if r["type"] == k]
        out.append({"type": k, "label": label, "href": href, "total": len(rs), "online": sum(r["health"] == "online" for r in rs),
                    "warning": sum(r["health"] == "warning" for r in rs), "offline": sum(r["health"] == "offline" for r in rs)})
    return out
