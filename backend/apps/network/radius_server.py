"""NetPilot's own RADIUS server (FreeRADIUS on a small cloud server, e.g. a DigitalOcean droplet).

Setup without anyone copying passwords around:
  1. The owner presses "Connect a RADIUS server": NetPilot makes a one-time code (24 hours) and shows one command.
  2. That command, pasted into the new server, installs FreeRADIUS + its database + the private router tunnel
     (WireGuard 10.88.0.0/24), makes every password on the server itself, and registers with NetPilot over HTTPS
     using the code. NetPilot keeps the details encrypted (IntegrationConfig "freeradius").
  3. Every minute the server asks NetPilot for the routers' tunnel keys (with its own token) and reports its health.
  4. The owner presses Test (NetPilot writes and removes a test login), then Go live.

Environment settings (RADIUS_DATABASE_URL, RADIUS_NAS_SECRET, RADIUS_PUBLIC_HOST) still work and are used when no
server has registered.
"""
import base64
import hashlib
import re
import secrets
from datetime import timedelta
from ipaddress import ip_address

from django.conf import settings
from django.utils import timezone

from apps.core.audit import audit
from apps.core.models import IntegrationConfig

NAME = "NetPilot RADIUS server"
TUNNEL_SERVER = "10.88.0.1"
HEARTBEAT_STALE = timedelta(minutes=5)


def config_row(create=False):
    row = IntegrationConfig.objects.filter(kind="freeradius").order_by("-updated_at").first()
    if row is None and create:
        row = IntegrationConfig.objects.create(kind="freeradius", name=NAME, mode=settings.RADIUS.get("MODE", "demo"))
    return row


def _h(v):
    return hashlib.sha256(v.encode()).hexdigest()


def _s(row):
    return row.secrets if row and row._secrets else {}


def database_url():
    return _s(config_row()).get("database_url") or settings.RADIUS.get("DATABASE_URL", "")


def nas_secret():
    return _s(config_row()).get("nas_secret") or settings.RADIUS.get("NAS_SECRET", "")


def public_host():
    row = config_row()
    cfg = row.config if row else {}
    if cfg.get("public_ip"):
        return cfg["public_ip"] if cfg.get("public_radius") else TUNNEL_SERVER
    return settings.RADIUS.get("PUBLIC_HOST", "")


def server_address():
    row = config_row()
    return (row.config.get("public_ip") if row else "") or getattr(settings, "RADIUS_SERVER_ADDRESS", "")


def server_wg_key():
    row = config_row()
    return row.config.get("wg_public_key", "") if row else ""


def valid_wg_key(k):
    k = (k or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9+/]{42}[AEIMQUYcgkosw048]=", k):
        return False
    try:
        return len(base64.b64decode(k)) == 32
    except ValueError:
        return False


def tunnel_address(router):
    from .router_setup import tunnel_address as ta

    return ta(router)


# ----------------------------------------------------------------------------------------------- enrolment
def new_enrolment(by):
    row = config_row(create=True)
    code = secrets.token_urlsafe(24)
    s = _s(row)
    s.update({"enroll_hash": _h(code), "enroll_expires": (timezone.now() + timedelta(hours=24)).isoformat()})
    row.secrets = s
    row.save(update_fields=["_secrets", "updated_at"])
    audit("network.radius_enrolment_created", category="network", target=row, actor=by)
    base = settings.PUBLIC_SITE_URL
    return {"code": code, "expires_in_hours": 24,
            "command": f"curl -fsSL {base}/api/v1/network/radius-server/install.sh | sudo bash -s -- {base} {code}"}


def enrol(code, data, remote_ip=""):
    """Called by the installer on the new server. Returns the server's sync token (shown to the server only)."""
    row = config_row()
    s = _s(row)
    exp = s.get("enroll_expires")
    if not (row and code and s.get("enroll_hash") and secrets.compare_digest(_h(code), s["enroll_hash"])):
        raise PermissionError("That setup code isn't valid. Make a new one in NetPilot → RADIUS server.")
    if not exp or timezone.datetime.fromisoformat(exp) < timezone.now():
        raise PermissionError("That setup code has expired. Make a new one in NetPilot → RADIUS server.")
    url = str(data.get("database_url", ""))
    if not url.startswith("postgres"):
        raise ValueError("database_url missing")
    sec = str(data.get("nas_secret", ""))
    if len(sec) < 24:
        raise ValueError("nas_secret too short")
    pub = str(data.get("public_ip", "")).strip() or remote_ip
    try:
        ip_address(pub)
    except ValueError:
        raise ValueError("public_ip isn't an IP address")
    key = str(data.get("wg_public_key", "")).strip()
    if not valid_wg_key(key):
        raise ValueError("wg_public_key isn't a WireGuard key")
    token = secrets.token_urlsafe(32)
    s = {"database_url": url, "nas_secret": sec, "sync_token_hash": _h(token)}  # code is used up
    row.secrets = s
    row.config = {**(row.config or {}), "public_ip": pub, "wg_public_key": key, "public_radius": bool(data.get("public_radius")),
                  "enrolled_at": timezone.now().isoformat(), "version": str(data.get("version", ""))[:20], "tested_ok_at": None}
    row.status = "degraded"
    row.last_error = "Registered. Press Test in NetPilot, then Go live."
    row.save()
    audit("network.radius_server_registered", category="network", target=row, metadata={"public_ip": pub})
    return token


def check_token(header):
    row = config_row()
    tok = (header or "").removeprefix("Bearer ").strip()
    h = _s(row).get("sync_token_hash")
    return row if (row and tok and h and secrets.compare_digest(_h(tok), h)) else None


def peers():
    from .models import Router

    return [{"public_key": r.wg_public_key, "address": tunnel_address(r), "name": r.name}
            for r in Router.objects.exclude(wg_public_key="").order_by("pk") if valid_wg_key(r.wg_public_key)]


def heartbeat(row, data):
    cfg = dict(row.config or {})
    cfg["heartbeat_at"] = timezone.now().isoformat()
    cfg["health"] = {k: data.get(k) for k in ("freeradius", "postgres", "wireguard", "peers_up", "disk_free_mb", "load") if k in data}
    row.config = cfg
    row.save(update_fields=["config", "updated_at"])


# ----------------------------------------------------------------------------------------------- status / test
def status(owner=False):
    from .models import Router

    row = config_row()
    cfg = row.config if row else {}
    s = _s(row)
    hb = cfg.get("heartbeat_at")
    fresh = bool(hb and timezone.now() - timezone.datetime.fromisoformat(hb) < HEARTBEAT_STALE)
    from apps.core.integrations import integration_mode

    return {
        "registered": bool(cfg.get("public_ip")), "env_configured": bool(settings.RADIUS.get("DATABASE_URL")),
        "mode": integration_mode("freeradius"), "public_ip": cfg.get("public_ip", ""), "public_radius": cfg.get("public_radius", False),
        "radius_host_for_wifi": public_host(), "wg_public_key": cfg.get("wg_public_key", ""), "wg_endpoint": f"{cfg.get('public_ip', '')}:51820" if cfg.get("public_ip") else "",
        "enrolled_at": cfg.get("enrolled_at"), "heartbeat_at": hb, "online": fresh, "health": cfg.get("health", {}),
        "tested_ok_at": cfg.get("tested_ok_at"), "last_error": row.last_error if row else "",
        "enrolment_open": bool(s.get("enroll_hash")) and bool(s.get("enroll_expires")) and timezone.datetime.fromisoformat(s["enroll_expires"]) > timezone.now(),
        "nas_secret": nas_secret() if owner else "", "has_secret": bool(nas_secret()),
        "routers": [{"id": r.pk, "name": r.name, "tunnel_ip": tunnel_address(r), "wg_public_key": r.wg_public_key,
                     "key_ok": valid_wg_key(r.wg_public_key)} for r in Router.objects.order_by("name")],
    }


def test(by=None):
    """Write a throw-away login into the RADIUS database, read it back, remove it."""
    import psycopg

    row = config_row(create=True)
    url = database_url()
    if not url:
        raise RuntimeError("No RADIUS server is connected yet.")
    probe = f"netpilot-test-{secrets.token_hex(4)}"
    try:
        with psycopg.connect(url, connect_timeout=8) as conn, conn.cursor() as cur:
            cur.execute("INSERT INTO radcheck (username, attribute, op, value) VALUES (%s,'Cleartext-Password',':=','x')", (probe,))
            cur.execute("SELECT count(*) FROM radcheck WHERE username=%s", (probe,))
            n = cur.fetchone()[0]
            cur.execute("DELETE FROM radcheck WHERE username=%s", (probe,))
            cur.execute("SELECT count(*) FROM radcheck")
            logins = cur.fetchone()[0]
    except psycopg.Error as exc:
        row.status, row.last_error, row.last_error_at = "error", f"Couldn't use the RADIUS database: {exc}"[:500], timezone.now()
        row.save(update_fields=["status", "last_error", "last_error_at", "updated_at"])
        raise RuntimeError(row.last_error) from exc
    if n != 1:
        raise RuntimeError("The test login wasn't saved.")
    cfg = dict(row.config or {})
    cfg["tested_ok_at"] = timezone.now().isoformat()
    row.config, row.status, row.last_error, row.last_success_at = cfg, "ok", "", timezone.now()
    row.save(update_fields=["config", "status", "last_error", "last_success_at", "updated_at"])
    audit("network.radius_tested", category="network", target=row, actor=by)
    return {"logins": logins}


def set_mode(mode, by=None):
    row = config_row(create=True)
    if mode == "live":
        cfg = row.config or {}
        if not cfg.get("tested_ok_at"):
            raise RuntimeError("Press Test first — RADIUS can only go live once NetPilot has written to it successfully.")
        if not database_url():
            raise RuntimeError("No RADIUS server is connected yet.")
    row.mode = mode
    row.save(update_fields=["mode", "updated_at"])
    audit("network.radius_mode", category="network", target=row, actor=by, metadata={"mode": mode})
    return mode
