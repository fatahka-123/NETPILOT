"""Router upkeep: RouterOS updates, RouterBOARD firmware, sending a settings template and restoring a backup.

The same RouterOS steps run in the site agent (edge-agent/agent.py, class Router) — keep them in step.
``api`` is a librouteros connection.
"""
import re

SCRIPT_PREFIX = "netpilot-job-"
MAX_SCRIPT = 60000
# Lines a template may never contain: they would lock NetPilot (or the owner) out, wipe the router or leak secrets.
FORBIDDEN = re.compile(r"(/system\s+reset-configuration|/system\s+reset|/user\s+(remove|set|add)|/file\s+remove|/system\s+script\s+remove"
                       r"|/ip\s+service\s+(disable|set)|/interface\s+wireguard\s+(remove|set)|/radius\s+remove|/export|/system\s+backup"
                       r"|/tool\s+fetch|/system\s+scheduler)", re.I)


def check_template(body):
    """Problems that stop a template from being sent (empty list = fine)."""
    body = str(body or "")
    problems = []
    if not body.strip():
        problems.append("The template is empty.")
    if len(body) > MAX_SCRIPT:
        problems.append("The template is too long (keep it under 60,000 characters).")
    for n, line in enumerate(body.splitlines(), 1):
        if FORBIDDEN.search(line):
            problems.append(f"Line {n} isn't allowed from NetPilot (it could lock you out or wipe the router): {line.strip()[:80]}")
    return problems


def run_script(api, job_id, source):
    """Add the lines as a one-off script, run it, remove it. Each line is wrapped so one failing line (e.g. an entry
    that already exists) doesn't stop the rest; the result lists how many lines failed."""
    name = f"{SCRIPT_PREFIX}{job_id}"
    wrapped = [":local npFailed 0"]
    for line in str(source).splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        wrapped.append(':do {' + s + '} on-error={:set npFailed ($npFailed + 1)}')
    wrapped.append(':log info ("NetPilot job ' + str(job_id) + ' finished, failed lines: " . $npFailed)')
    scripts = api.path("system", "script")
    for old in list(scripts):
        if old.get("name") == name:
            scripts.remove(old[".id"])
    scripts.add(name=name, source="\n".join(wrapped), policy="read,write,test")
    try:
        row = next(r for r in scripts if r.get("name") == name)
        tuple(api("/system/script/run", **{".id": row[".id"]}))
    finally:
        for old in list(scripts):
            if old.get("name") == name:
                scripts.remove(old[".id"])
    return f"{len(wrapped) - 2} line(s) sent; see the router's log for any that failed"


def check_update(api, channel="stable"):
    upd = api.path("system", "package", "update")
    row = next(iter(upd), {})
    if row.get("channel") != channel:
        upd.update(channel=channel)
    try:
        tuple(api("/system/package/update/check-for-updates"))
    except Exception:  # noqa: BLE001 — older RouterOS returns the status as a trap while it checks
        pass
    row = next(iter(api.path("system", "package", "update")), {})
    rb = next(iter(api.path("system", "routerboard")), {})
    return {"installed": row.get("installed-version"), "latest": row.get("latest-version"), "status": row.get("status"),
            "channel": row.get("channel"), "firmware": rb.get("current-firmware"), "firmware_latest": rb.get("upgrade-firmware")}


def install_update(api):
    try:
        tuple(api("/system/package/update/install"))
    except Exception:  # noqa: BLE001 — the router restarts and drops the connection
        pass
    return "installing; the router restarts by itself (2–5 minutes)"


def routerboard_upgrade(api):
    tuple(api("/system/routerboard/upgrade"))
    try:
        tuple(api("/system/reboot"))
    except Exception:  # noqa: BLE001
        pass
    return "firmware upgraded; restarting to finish"


RESTORE_SKIP = ("ppp/secret", "ip/hotspot/user", "radius")


def restore_lines(backup):
    """A NetPilot backup as router lines that only add what's missing (existing entries fail quietly and are kept).
    Logins with passwords and the RADIUS secret are never in a backup, so they're left out."""
    lines = []
    for sec, rows in (backup.data or {}).items():
        if sec in RESTORE_SKIP or not isinstance(rows, list):
            continue
        cmd = "set" if sec == "ip/dns" else "add"
        for r in rows:
            if not isinstance(r, dict):
                continue
            parts = []
            for k, v in r.items():
                if k in ("id", "simulated") or v in ("", None) or "••" in str(v) or "*" == str(v)[:1]:
                    continue
                if k.startswith(("bytes", "packets", "uptime", "running", "dynamic", "invalid", "active", "default",
                                 "last-", "status", "actual-", "servers-")) and not (sec == "ip/dns" and k == "servers"):
                    continue
                parts.append(f'{k}="{str(v).replace(chr(34), "")}"')
            if parts:
                lines.append(f"/{sec.replace('/', ' ')} {cmd} " + " ".join(parts))
    return "\n".join(lines)
