"""OLTs: register, forward SNMP through the router (BNG), and poll read-only every 5 minutes.

How NetPilot reaches an OLT: the OLT sits on the MikroTik router's LAN. A port-forward on the router sends
<router address>:<external port> (UDP) to <OLT LAN IP>:161. NetPilot then polls that address with a random,
read-only SNMP community that only NetPilot and the OLT know. Polling never changes anything on the OLT.
"""
import hashlib
import logging
import math
import secrets
import time

from django.utils import timezone

from apps.core.audit import audit

from . import snmp
from .models import OLT, OpticalUnit

logger = logging.getLogger("netpilot.olt")

PORT_START = 16100
SYS = {"descr": "1.3.6.1.2.1.1.1.0", "uptime": "1.3.6.1.2.1.1.3.0", "name": "1.3.6.1.2.1.1.5.0"}
# ONU state tables per brand: (table OID, value meaning "online"). V-SOL / Tenda / HiOSO / Generic differ between
# firmware versions, so they count ONUs from NetPilot's own ONU list unless an OID is set on the OLT.
BRAND_ONU = {
    "huawei": ("1.3.6.1.4.1.2011.6.128.1.1.2.46.1.15", 1),  # hwGponDeviceOntControlRunStatus: 1 online, 2 offline
    "zte": ("1.3.6.1.4.1.3902.1012.3.28.2.1.4", 4),          # GPON ONU phase state: 4 = working
}


def new_community():
    return "np" + secrets.token_urlsafe(15).replace("-", "x").replace("_", "y")


def next_port(router):
    used = set(OLT.objects.filter(router=router).exclude(external_port=None).values_list("external_port", flat=True))
    p = PORT_START
    while p in used:
        p += 1
    return p


def poll_target(olt):
    if olt.public_address:
        host, _, port = olt.public_address.partition(":")
        return host, int(port or olt.external_port or olt.internal_port)
    return (olt.target_host or olt.router.host), int(olt.external_port or olt.internal_port)


def forward_command(olt):
    """The one RouterOS line that forwards SNMP to the OLT (for routers NetPilot can't change directly)."""
    return (f'/ip firewall nat add chain=dstnat protocol=udp dst-port={olt.external_port} action=dst-nat '
            f'to-addresses={olt.lan_ip} to-ports={olt.internal_port} comment="netpilot-olt-{olt.pk}"')


def olt_snmp_command(olt):
    return {
        "huawei": f'snmp-agent community read cipher {{community}}\nsnmp-agent sys-info version v2c',
        "zte": f'snmp-server community {{community}} view allview ro',
    }.get(olt.brand, "In the OLT's web page: SNMP → enable SNMP v2c → read-only community = the community shown in NetPilot.")


def simulated(olt):
    if (olt.target_host or "").startswith("demo"):
        return True
    from apps.core.integrations import integration_mode

    return olt.router.is_demo or integration_mode("mikrotik") == "demo"


def set_forward(olt, by=None):
    """Add (or refresh) the port-forward on the router. Direct routers: done now. Site-agent routers: give the line."""
    from apps.network import mikrotik

    if olt.router.management == "agent":
        return {"done": False, "command": forward_command(olt),
                "detail": "This router is behind the site agent, so paste this one line into its Terminal (Winbox → New Terminal)."}
    client = mikrotik.client_for(olt.router)
    if client.simulated:
        res = {"simulated": True}
    else:
        res = client.ensure_nat_forward(f"netpilot-olt-{olt.pk}", olt.external_port, olt.lan_ip, olt.internal_port)
    olt.forward_set_at = timezone.now()
    olt.save(update_fields=["forward_set_at", "updated_at"])
    audit("network.olt_forward_set", category="network", target=olt, actor=by,
          metadata={"router": olt.router.name, "port": olt.external_port, **({"simulated": True} if res.get("simulated") else {})})
    return {"done": True, "detail": f"Port {olt.external_port} on {olt.router.name} now forwards to {olt.lan_ip}:{olt.internal_port}."}


def _demo_reading(olt):
    seed = int(hashlib.md5(str(olt.pk).encode()).hexdigest()[:4], 16)
    total = 24 + seed % 40
    online = max(0, total - 1 - int(2 + 2 * math.sin(time.time() / 900 + seed)))
    return {"descr": f"{olt.get_brand_display()} GPON OLT (demo)", "name": olt.name, "uptime": 86400 * 12 + seed * 37,
            "total": total, "online": online}


def poll(olt):
    """Read the OLT now. Saves status, uptime and ONU counts; returns a short summary."""
    now = timezone.now()
    if olt.snmp_version == "v3" and not simulated(olt):
        olt.status, olt.last_error, olt.last_checked_at = "offline", "SNMPv3 polling isn't supported yet — switch the OLT to v2c", now
        olt.save(update_fields=["status", "last_error", "last_checked_at", "updated_at"])
        return {"ok": False, "error": olt.last_error}
    try:
        if simulated(olt):
            r = _demo_reading(olt)
        else:
            host, port = poll_target(olt)
            c = snmp.SnmpClient(host, port, olt.community)
            sysv = c.get(*SYS.values())
            r = {"descr": sysv.get(SYS["descr"]) or "", "name": sysv.get(SYS["name"]) or "",
                 "uptime": (sysv.get(SYS["uptime"]) or 0) // 100, "total": None, "online": None}
            oid, on_val = (olt.onu_status_oid, olt.onu_online_value) if olt.onu_status_oid else BRAND_ONU.get(olt.brand, (None, None))
            if oid:
                rows = c.walk(oid)
                r["total"] = len(rows)
                r["online"] = sum(1 for _, v in rows if v == on_val) if on_val is not None else None
    except (snmp.SnmpError, ValueError, OSError) as exc:
        olt.status, olt.last_error, olt.last_checked_at = "offline", str(exc)[:255], now
        olt.save(update_fields=["status", "last_error", "last_checked_at", "updated_at"])
        return {"ok": False, "error": olt.last_error}
    if r["total"] is None:  # brand without a known ONU table: count NetPilot's own ONU records for this OLT
        onus = OpticalUnit.objects.filter(olt_name=olt.name)
        r["total"], r["online"] = onus.count(), onus.filter(status="online").count()
    olt.status, olt.last_error, olt.last_seen_at, olt.last_checked_at = "online", "", now, now
    olt.sys_descr, olt.sys_name, olt.uptime_seconds = str(r["descr"])[:255], str(r["name"])[:120], r["uptime"]
    olt.onus_total, olt.onus_online = r["total"], r["online"]
    olt.save()
    return {"ok": True, "onus_total": r["total"], "onus_online": r["online"], "uptime_seconds": r["uptime"]}


def poll_all():
    done = 0
    for olt in OLT.objects.filter(monitoring_enabled=True).select_related("router"):
        try:
            poll(olt)
            done += 1
        except Exception:  # noqa: BLE001 — one OLT never stops the others
            logger.exception("OLT poll failed for %s", olt.pk)
    return {"olts": done}
