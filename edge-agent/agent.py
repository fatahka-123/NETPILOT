#!/usr/bin/env python3
"""NetPilot edge agent.

Runs on a small Linux box (Raspberry Pi, mini-PC or a container on the site server) on the same LAN as a Starlink
terminal and/or MikroTik router. It collects REAL metrics and pushes them to the NetPilot API:

  * Starlink: status via the dish's local gRPC API (192.168.100.1:9200) using the open-source
    `starlink-grpc-tools` package (module `starlink_grpc`). Only metrics the dish actually reports are sent;
    nothing is invented. If the dish is unreachable the agent reports state=UNREACHABLE.
  * MikroTik: per-PPPoE-session byte counters from /ppp/active + /interface (RouterOS API, librouteros),
    converted to usage deltas between polls.

Configuration (environment variables):
  NETPILOT_API          e.g. https://api.netpilot.co.ke/api/v1
  NETPILOT_AGENT_TOKEN  token generated in NOC → Agent tokens (shown once)
  STARLINK_TERMINAL_ID  NetPilot terminal id to report as (optional)
  STARLINK_DISH         dish gRPC address (default 192.168.100.1:9200)
  MIKROTIK_HOST / MIKROTIK_USER / MIKROTIK_PASSWORD / MIKROTIK_PORT / MIKROTIK_SSL   (optional)
  INTERVAL_SECONDS      poll interval (default 60)

The agent only READS from devices. It never changes router or dish configuration.
"""
import json
import logging
import os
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


_last_counters = {}
_last_poll = None


def collect_mikrotik_usage():
    """Usage deltas per PPPoE username since the previous poll (counter resets are ignored)."""
    global _last_poll
    host = os.environ.get("MIKROTIK_HOST")
    if not host:
        return []
    try:
        from librouteros import connect
    except ImportError:
        log.warning("librouteros not installed; skipping MikroTik collection")
        return []
    kwargs = {"host": host, "username": os.environ["MIKROTIK_USER"], "password": os.environ["MIKROTIK_PASSWORD"],
              "port": int(os.environ.get("MIKROTIK_PORT", "8729")), "timeout": 10}
    if os.environ.get("MIKROTIK_SSL", "true").lower() == "true":
        c = ssl.create_default_context()
        if os.environ.get("MIKROTIK_SSL_VERIFY", "true").lower() != "true":
            c.check_hostname, c.verify_mode = False, ssl.CERT_NONE
        kwargs["ssl_wrapper"] = c.wrap_socket
    now = datetime.now(timezone.utc)
    try:
        api = connect(**kwargs)
        active = {a["name"]: a for a in api.path("ppp", "active")}
        out = []
        for iface in api.path("interface"):
            name = iface.get("name", "")
            if not name.startswith("<pppoe-"):
                continue
            user = name[len("<pppoe-"):-1]
            if user not in active:
                continue
            # RouterOS counts from the router's perspective: rx = customer upload, tx = customer download.
            rx, tx = int(iface.get("rx-byte", 0)), int(iface.get("tx-byte", 0))
            prev = _last_counters.get(user)
            _last_counters[user] = (rx, tx)
            if prev and _last_poll and rx >= prev[0] and tx >= prev[1]:
                out.append({"username": user, "period_start": _last_poll.isoformat(), "period_end": now.isoformat(),
                            "bytes_in": tx - prev[1], "bytes_out": rx - prev[0]})
        api.close()
        _last_poll = now
        return out
    except Exception as exc:  # noqa: BLE001
        log.error("MikroTik collection failed: %s", exc)
        return []


def push(payload):
    req = urllib.request.Request(f"{API}/network/ingest/", data=json.dumps(payload).encode(), method="POST",
                                 headers={"Authorization": f"Agent {TOKEN}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def main():
    if not API or not TOKEN:
        sys.exit("NETPILOT_API and NETPILOT_AGENT_TOKEN are required")
    log.info("NetPilot edge agent started; pushing to %s every %ss", API, INTERVAL)
    while True:
        payload = {"starlink": collect_starlink(), "usage": collect_mikrotik_usage()}
        if payload["starlink"] or payload["usage"]:
            try:
                log.info("pushed: %s", push(payload))
            except Exception as exc:  # noqa: BLE001
                log.error("push failed (will retry next cycle): %s", exc)
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
