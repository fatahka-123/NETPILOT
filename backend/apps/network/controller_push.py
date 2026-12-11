"""Automatic setup for Omada / Ruijie: push the paid Wi-Fi portal (hotspot), the WAN PPPoE uplink and static-IP DHCP
reservations to the controller, so nobody types them in by hand.

How it works: each action is a list of HTTP steps (method, path, body) with {placeholders}. A step can save values
from the controller's answer (e.g. the site ID) for later steps, and can repeat for every static customer. Runs stop
at the first failed step and keep the controller's answer, so problems are easy to see.

Safety:
  * Off until the owner switches it on for that controller ("push_enabled"); a preview (no calls) is always allowed.
  * Secrets (admin password, RADIUS secret, WAN password) are filled in only at the moment of the call and are
    masked everywhere they are shown or stored.
  * Static reservations are pushed only for customers whose static plan is paid and running.
  * Access is still decided by NetPilot's RADIUS (payment / valid code) — the portal push only points the Wi-Fi at it.

The built-in steps follow each vendor's controller API as documented, but haven't been run against a real controller
from here: run a Preview, then the push, and adjust the steps under "Advanced" if your controller version differs.
"""
import copy
import json
import re

import requests
from django.conf import settings
from django.utils import timezone

from apps.core.audit import audit

TIMEOUT = 15
ACTIONS = ("hotspot", "wan", "static")
SECRET_VARS = {"admin_password", "radius_secret", "wan_password", "token", "client_secret", "access_token"}

OMADA = {
    "_login": [
        {"name": "Sign in to the controller", "method": "POST", "path": "/{omadac_id}/api/v2/login",
         "body": {"username": "{admin_username}", "password": "{admin_password}"}, "save": {"token": "result.token"},
         "set_headers": {"Csrf-Token": "{token}"}},
        {"name": "Find the site", "method": "GET", "path": "/{omadac_id}/api/v2/sites?currentPage=1&currentPageSize=1000",
         "save": {"site_id": "result.data[name={site}].id"}, "skip_if": "site_is_id"},
    ],
    "hotspot": [
        {"name": "Find the Wi-Fi group", "method": "GET", "path": "/{omadac_id}/api/v2/sites/{site_id}/setting/wlans",
         "save": {"wlan_id": "result.data[0].id"}},
        {"name": "Find the SSID", "method": "GET", "path": "/{omadac_id}/api/v2/sites/{site_id}/setting/wlans/{wlan_id}/ssids",
         "save": {"ssid_id": "result.data[name={ssid}].id"}},
        {"name": "Add NetPilot's RADIUS server", "method": "POST", "path": "/{omadac_id}/api/v2/sites/{site_id}/setting/radiusProfiles",
         "body": {"name": "NetPilot RADIUS", "authServer": [{"ip": "{radius_host}", "port": 1812, "pwd": "{radius_secret}"}],
                  "acctEnable": True, "acctServer": [{"ip": "{radius_host}", "port": 1813, "pwd": "{radius_secret}"}]},
         "save": {"radius_profile_id": "result.id"}},
        {"name": "Create the NetPilot portal on the SSID", "method": "POST", "path": "/{omadac_id}/api/v2/sites/{site_id}/setting/portals",
         "body": {"name": "NetPilot {venue_name}", "enable": True, "ssidList": ["{ssid_id}"], "networkList": [], "authType": 2,
                  "radiusProfileId": "{radius_profile_id}", "httpsRedirectEnable": False,
                  "externalPortal": {"hostType": 2, "serverUrl": "{portal_url}"},
                  "landingPage": 1, "authTimeout": {"customTimeout": 1, "customTimeoutUnit": 2}}},
        {"name": "Allow the portal before sign-in", "method": "POST", "path": "/{omadac_id}/api/v2/sites/{site_id}/setting/portal/accessControl/rules",
         "body": {"name": "NetPilot portal", "type": 1, "urlFilter": "{portal_host}", "status": True}},
    ],
    "wan": [
        {"name": "Read the gateway WAN ports", "method": "GET", "path": "/{omadac_id}/api/v2/sites/{site_id}/setting/wan/networks",
         "save": {"wan_id": "result.wanPortSettings[0].portUuid"}},
        {"name": "Set PPPoE on the WAN port", "method": "PATCH", "path": "/{omadac_id}/api/v2/sites/{site_id}/setting/wan/networks",
         "body": {"wanPortSettings": [{"portUuid": "{wan_id}", "wanPortIpv4Setting": {"protocol": "pppoe",
                  "pppoe": {"userName": "{wan_username}", "password": "{wan_password}", "connectionMode": 1}}}]}},
    ],
    "static": [
        {"name": "Find the LAN network", "method": "GET", "path": "/{omadac_id}/api/v2/sites/{site_id}/setting/lan/networks",
         "save": {"lan_id": "result.data[name={lan_network}].id"}},
        {"name": "Reserve {name}'s IP", "method": "POST", "path": "/{omadac_id}/api/v2/sites/{site_id}/setting/service/dhcp",
         "for_each": "reservations",
         "body": {"netId": "{lan_id}", "clientMac": "{mac}", "ip": "{ip}", "description": "NetPilot {name}", "status": True}},
    ],
}

RUIJIE = {
    "_login": [
        {"name": "Get an access token", "method": "POST", "path": "/service/api/oauth20/client/access_token?token=d63dss0a81e4415a889ac5b78fsc904a",
         "body": {"appid": "{client_id}", "secret": "{client_secret}"}, "save": {"access_token": "accessToken"}, "skip_if": "personal_token"},
    ],
    # Ruijie Cloud's configuration API differs per account/region. These steps are left for you to fill in from the
    # API documentation Ruijie gives you (Advanced → steps), using the same {placeholders}.
    "hotspot": [], "wan": [], "static": [],
}
DEFAULTS = {"omada": OMADA, "ruijie": RUIJIE}


class PushError(Exception):
    pass


# ----------------------------------------------------------------------------------------------- helpers
def _fill(value, ctx):
    """Replace {placeholders}. A string that is exactly one placeholder keeps the value's type (lists, numbers)."""
    if isinstance(value, str):
        m = re.fullmatch(r"\{([a-z_]+)\}", value)
        if m and m.group(1) in ctx:
            return ctx[m.group(1)]
        return re.sub(r"\{([a-z_]+)\}", lambda m: str(ctx.get(m.group(1), m.group(0))), value)
    if isinstance(value, dict):
        return {k: _fill(v, ctx) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, ctx) for v in value]
    return value


def _mask(value, ctx):
    secrets = [str(ctx[k]) for k in SECRET_VARS if ctx.get(k)]
    text = json.dumps(value) if not isinstance(value, str) else value
    for s in sorted(secrets, key=len, reverse=True):
        text = text.replace(s, "•••")
    try:
        return json.loads(text) if not isinstance(value, str) else text
    except ValueError:
        return text


def pick(data, path):
    """Tiny path reader: "result.data[name=Main].id", "result.data[0].id", "accessToken"."""
    cur = data
    for part in re.findall(r"[^.\[\]]+|\[[^\]]*\]", path):
        if part.startswith("["):
            inner = part[1:-1]
            if not isinstance(cur, list):
                return None
            if inner.isdigit():
                i = int(inner)
                cur = cur[i] if i < len(cur) else None
            else:
                k, _, v = inner.partition("=")
                cur = next((x for x in cur if isinstance(x, dict) and str(x.get(k)) == v), None)
        else:
            cur = cur.get(part) if isinstance(cur, dict) else None
        if cur is None:
            return None
    return cur


def steps_for(c, action):
    over = (c.push_steps or {}).get(action)
    base = DEFAULTS.get(c.vendor, {})
    return copy.deepcopy(over if isinstance(over, list) else base.get(action, []))


def reservations():
    """Paid, running static customers with an IP and a device MAC (from their equipment)."""
    from apps.customers.models import CustomerEquipment
    from apps.network.models import PPPoEAccount

    rows = []
    for a in (PPPoEAccount.objects.filter(subscription__status__in=("active", "grace"), subscription__package__internet__service_type="static",
                                          remote_address__isnull=False).select_related("subscription__customer")):
        cust = a.subscription.customer
        eq = CustomerEquipment.objects.filter(customer=cust, returned_at__isnull=True).exclude(mac_address="").order_by("-installed_at").first()
        if eq:
            rows.append({"name": cust.display_name, "ip": a.remote_address, "mac": eq.mac_address.upper().replace(":", "-")})
    return rows


def context(c, action):
    from apps.hotspot.models import HotspotLocation

    from . import radius_server

    ps = c.push_settings or {}
    loc = HotspotLocation.objects.filter(pk=ps.get("venue")).first() if ps.get("venue") else None
    site_url = settings.PUBLIC_SITE_URL
    ctx = {
        "base_url": c.url.rstrip("/"), "omadac_id": (c.extra or {}).get("omadac_id", ""), "site": c.site, "site_id": c.site,
        "client_id": c.username, "client_secret": c.password, "admin_username": c.admin_username, "admin_password": c.admin_password,
        "ssid": ps.get("ssid", ""), "venue_name": loc.name if loc else "", "portal_url": f"{site_url}/wifi/{loc.slug}" if loc else "",
        "portal_host": site_url.split("://", 1)[-1].split("/", 1)[0], "radius_host": radius_server.public_host(), "radius_secret": radius_server.nas_secret(),
        "wan_username": ps.get("wan_username", ""), "wan_password": c.wan_password, "lan_network": ps.get("lan_network", "LAN"),
    }
    if (c.extra or {}).get("token_type") == "personal":
        ctx["access_token"] = c.password
    ctx["reservations"] = reservations() if action == "static" else []
    return ctx


def missing(c, action, ctx):
    need = {"hotspot": ["ssid", "portal_url", "radius_host", "radius_secret"], "wan": ["wan_username", "wan_password"], "static": []}[action]
    if c.vendor == "omada":
        need = ["omadac_id", "admin_username", "admin_password"] + need
    labels = {"ssid": "the SSID name", "portal_url": "the Wi-Fi venue", "radius_host": "RADIUS_PUBLIC_HOST (Render setting)",
              "radius_secret": "RADIUS_NAS_SECRET (Render setting)", "wan_username": "the WAN PPPoE username", "wan_password": "the WAN PPPoE password",
              "omadac_id": "the controller ID", "admin_username": "the controller admin username", "admin_password": "the controller admin password"}
    out = [labels[k] for k in need if not ctx.get(k)]
    if action == "static" and not ctx["reservations"]:
        out.append("at least one paid static customer with an IP and a device MAC")
    return out


# ----------------------------------------------------------------------------------------------- run
def run(c, action, *, dry_run=True, by=None):
    from .models import ControllerPushRun

    if action not in ACTIONS:
        raise PushError("Unknown action.")
    ctx = context(c, action)
    steps = steps_for(c, action)
    log = []
    if not steps:
        raise PushError(f"No automatic steps are set for {c.get_vendor_display()} {action} yet — add them under Advanced.")
    gaps = missing(c, action, ctx)
    if gaps and not dry_run:
        raise PushError("Fill in first: " + ", ".join(gaps) + ".")
    if not dry_run and not c.push_enabled:
        raise PushError("Automatic setup is switched off for this controller. The owner can switch it on.")
    if c.url.startswith("demo"):
        ctx["_demo"] = True
    if ctx.get("site", "") and re.fullmatch(r"[0-9a-f]{24}", ctx["site"]):
        ctx["site_is_id"] = True
    if ctx.get("access_token"):
        ctx["personal_token"] = True

    session = requests.Session()
    session.verify = c.verify_tls
    headers = {"Content-Type": "application/json"}

    def expand(step):
        if step.get("for_each"):
            items = ctx.get(step["for_each"]) or []
            return [({**ctx, **it}, step) for it in items]
        return [(ctx, step)]

    status = "preview" if dry_run else "ok"
    for step in steps_for(c, "_login") + steps:
        if step.get("skip_if") and ctx.get(step["skip_if"]):
            log.append({"name": step["name"], "skipped": True})
            continue
        for local, st in expand(step):
            name = _fill(st["name"], local)
            path = _fill(st["path"], local)
            if c.vendor == "ruijie" and ctx.get("access_token") and "access_token=" not in path:
                path += ("&" if "?" in path else "?") + "access_token={access_token}"
                path = _fill(path, local)
            body = _fill(st.get("body"), local) if st.get("body") is not None else None
            entry = {"name": name, "method": st["method"], "path": _mask(path, ctx), "body": _mask(body, ctx) if body is not None else None}
            if dry_run or ctx.get("_demo"):
                entry["ok"] = True
                entry["answer"] = "preview — nothing sent" if dry_run else "demo controller — simulated"
                for var, p in (st.get("save") or {}).items():
                    ctx.setdefault(var, f"<{var}>")
                log.append(entry)
                continue
            try:
                r = session.request(st["method"], ctx["base_url"] + path, json=body, headers=headers, timeout=TIMEOUT)
                try:
                    data = r.json()
                except ValueError:
                    data = {"text": r.text[:300]}
                vendor_ok = data.get("errorCode", 0) in (0, None) and data.get("code", 0) in (0, None) if isinstance(data, dict) else True
                entry.update({"status_code": r.status_code, "ok": r.ok and vendor_ok, "answer": _mask(data, ctx) if isinstance(data, (dict, list)) else str(data)[:300]})
                if isinstance(entry["answer"], (dict, list)) and len(json.dumps(entry["answer"])) > 1500:
                    entry["answer"] = json.dumps(entry["answer"])[:1500] + "…"
            except requests.RequestException as exc:
                entry.update({"ok": False, "answer": f"Couldn't reach the controller: {exc}"[:300]})
                data = {}
            log.append(entry)
            if not entry["ok"]:
                status = "failed"
                break
            for var, p in (st.get("save") or {}).items():
                val = pick(data, _fill(p, local))
                if val is None:
                    entry["ok"], status = False, "failed"
                    entry["answer"] = f"Couldn't find {p} in the controller's answer."
                    break
                ctx[var] = val
            if status == "failed":
                break
            if st.get("set_headers"):
                headers.update(_fill(st["set_headers"], ctx))
        if status == "failed":
            break
    if dry_run and gaps:
        log.append({"name": "Still to fill in before pushing", "ok": False, "answer": ", ".join(gaps)})
    run_row = ControllerPushRun.objects.create(controller=c, action=action, dry_run=dry_run, status=status, steps=log, by=by)
    if not dry_run:
        audit("network.controller_push", category="network", target=c, actor=by,
              metadata={"action": action, "status": status, "steps": len(log), **({"simulated": True} if ctx.get("_demo") else {})})
    return {"id": run_row.pk, "status": status, "steps": log, "missing": gaps, "at": timezone.now()}
