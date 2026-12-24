"""Configure fibre boxes (ONUs) on the OLT: authorise, remove, restart, read signal, find new boxes.

Three ways, chosen per OLT (`manage_via`):
  * "cli"      — NetPilot writes the OLT's own command lines. Behind Starlink the site agent (on the same LAN as the
                 OLT) signs in over Telnet/SSH and runs them; a router NetPilot reaches directly runs them from here.
  * "smartolt" — the same jobs through the SmartOLT API (if you already pay for SmartOLT).
  * "none"     — watch only.
Huawei (MA5608T / MA5683T / MA5800) and ZTE (C300 / C320 / C600) command lines are built in. V-SOL, Tenda, HiOSO and
other brands start from a template you check against the OLT's manual once (Devices → OLTs → Commands).
Every job is logged on the ONU (what was sent and what the OLT answered) and in the audit log.
"""
import re

from django.utils import timezone

from apps.core.audit import audit

from .models import OLT, OpticalUnit

JOBS = ("authorize", "remove", "reboot", "signal", "find_new")
JOB_LABEL = {"authorize": "Authorise", "remove": "Remove from OLT", "reboot": "Restart", "signal": "Read signal",
             "find_new": "Find new boxes"}

HUAWEI = {
    "authorize": [
        "enable", "config", "interface gpon {frame}/{slot}",
        'ont add {pon} {onu_id} sn-auth {sn} omci ont-lineprofile-id {line_profile} ont-srvprofile-id {service_profile} desc "{desc}"',
        "?bridge ont port native-vlan {pon} {onu_id} eth 1 vlan {vlan} priority 0",
        "quit",
        "service-port vlan {vlan} gpon {frame}/{slot}/{pon} ont {onu_id} gemport {gemport} multi-service user-vlan {vlan} tag-transform translate",
        "quit", "save"],
    "remove": ["enable", "config", "undo service-port port {frame}/{slot}/{pon} ont {onu_id}", "interface gpon {frame}/{slot}",
               "ont delete {pon} {onu_id}", "quit", "quit", "save"],
    "reboot": ["enable", "config", "interface gpon {frame}/{slot}", "ont reset {pon} {onu_id}", "quit", "quit"],
    "signal": ["enable", "config", "interface gpon {frame}/{slot}", "display ont optical-info {pon} {onu_id}", "quit", "quit"],
    "find_new": ["enable", "config", "display ont autofind all", "quit"],
}
ZTE = {
    "authorize": [
        "terminal length 0", "configure terminal", "interface gpon-olt_{frame}/{slot}/{pon}",
        "onu {onu_id} type {onu_type} sn {sn}", "exit",
        "interface gpon-onu_{frame}/{slot}/{pon}:{onu_id}", "name {desc}", "tcont 1 profile {line_profile}",
        "gemport {gemport} tcont 1", "service-port 1 vport 1 user-vlan {vlan} vlan {vlan}", "exit",
        "pon-onu-mng gpon-onu_{frame}/{slot}/{pon}:{onu_id}", "service internet gemport {gemport} vlan {vlan}",
        "?bridge vlan port eth_0/1 mode tag vlan {vlan}", "exit", "end", "write"],
    "remove": ["terminal length 0", "configure terminal", "interface gpon-olt_{frame}/{slot}/{pon}", "no onu {onu_id}", "end", "write"],
    "reboot": ["terminal length 0", "configure terminal", "pon-onu-mng gpon-onu_{frame}/{slot}/{pon}:{onu_id}", "reboot", "end"],
    "signal": ["terminal length 0", "show pon power attenuation gpon-onu_{frame}/{slot}/{pon}:{onu_id}"],
    "find_new": ["terminal length 0", "show gpon onu uncfg"],
}
# Starting point for brands whose command line differs between models and firmware: check it once against the
# OLT's manual (or a line the installer typed by hand) and save it under Devices → OLTs → Commands.
STARTER = {
    "authorize": ["enable", "configure terminal", "interface gpon {slot}/{pon}", "onu add {onu_id} profile {line_profile} sn {sn}",
                  "onu {onu_id} service-port 1 gemport {gemport} uservlan {vlan} vlan {vlan}", "exit", "exit", "write"],
    "remove": ["enable", "configure terminal", "interface gpon {slot}/{pon}", "onu delete {onu_id}", "exit", "exit", "write"],
    "reboot": ["enable", "configure terminal", "interface gpon {slot}/{pon}", "onu reboot {onu_id}", "exit", "exit"],
    "signal": ["enable", "configure terminal", "interface gpon {slot}/{pon}", "show onu {onu_id} optical-info", "exit", "exit"],
    "find_new": ["enable", "configure terminal", "show onu auto-find", "exit"],
}
BUILT_IN = {"huawei": HUAWEI, "zte": ZTE}
SAFE = re.compile(r"[\w .:/-]*")


class JobError(Exception):
    pass


def templates(olt):
    """Lines for every job: the OLT's own saved lines first, then the built-in ones for its brand."""
    base = BUILT_IN.get(olt.brand, STARTER)
    mine = olt.cli_templates or {}
    return {job: list(mine.get(job) or base.get(job) or []) for job in JOBS}


def needs_checking(olt):
    """Brands without built-in lines: jobs that change the OLT wait until the owner saved checked lines."""
    return olt.brand not in BUILT_IN and not all((olt.cli_templates or {}).get(j) for j in ("authorize", "remove"))


def split_port(port, olt):
    """'0/1/3' → frame 0, slot 1, pon 3 · '1/3' → slot 1, pon 3 (frame from the OLT) · '3' → slot 0, pon 3."""
    parts = [p for p in re.split(r"[/:]", str(port or "").strip()) if p != ""]
    if not parts or not all(p.isdigit() for p in parts):
        raise JobError("Set the ONU's PON port first, e.g. 0/1/3 (frame/slot/port) or 1/3 (slot/port).")
    nums = [int(p) for p in parts][:3]
    if len(nums) == 3:
        return {"frame": nums[0], "slot": nums[1], "pon": nums[2]}
    if len(nums) == 2:
        return {"frame": olt.gpon_frame, "slot": nums[0], "pon": nums[1]}
    return {"frame": olt.gpon_frame, "slot": 0, "pon": nums[0]}


def clean_serial(sn):
    sn = re.sub(r"[\s:-]", "", str(sn or "")).upper()
    if not re.fullmatch(r"[A-Z0-9]{8,16}", sn):
        raise JobError("The serial should be 8–16 letters and numbers, e.g. HWTC1A2B3C4D or ZTEGC0FFEE12.")
    return sn


def values(onu, olt, extra=None):
    extra = extra or {}
    v = {"sn": clean_serial(onu.serial), "vlan": int(extra.get("vlan") or onu.vlan or olt.default_vlan or 100),
         "onu_id": extra.get("onu_id") if extra.get("onu_id") not in (None, "") else onu.onu_id,
         "line_profile": str(extra.get("line_profile") or olt.line_profile or "1"),
         "service_profile": str(extra.get("service_profile") or olt.service_profile or "1"),
         "onu_type": str(extra.get("onu_type") or onu.onu_type or onu.model or "ALL"),
         "gemport": int(olt.gemport or 1),
         "desc": re.sub(r"[^\w .-]", "", str(extra.get("desc") or (onu.customer.display_name if onu.customer_id else onu.serial)))[:32],
         "mode": str(extra.get("mode") or onu.mode or "bridge")}
    if v["onu_id"] in (None, ""):
        raise JobError("Give the ONU a number on its port (ONU ID), e.g. the next free number 1–128.")
    v["onu_id"] = int(v["onu_id"])
    if not 0 <= v["onu_id"] <= 255 or not 1 <= v["vlan"] <= 4094:
        raise JobError("ONU ID must be 0–255 and VLAN 1–4094.")
    v.update(split_port(extra.get("port") or onu.port, olt))
    for k in ("line_profile", "service_profile", "onu_type", "desc"):
        if not SAFE.fullmatch(v[k]):
            raise JobError(f"{k.replace('_', ' ')} may only use letters, numbers, spaces and . : / -")
    return v


def render(lines, v):
    out = []
    for line in lines:
        if line.startswith("?bridge "):
            if v.get("mode") != "bridge":
                continue
            line = line[8:]
        if line.startswith("?router "):
            if v.get("mode") != "router":
                continue
            line = line[8:]
        try:
            out.append(line.format(**v))
        except (KeyError, IndexError, ValueError) as exc:
            raise JobError(f"A command line uses an unknown value: {line}") from exc
    return out


def preview(onu, job, extra=None):
    olt = _olt(onu)
    if job == "find_new":
        return render(templates(olt)["find_new"], {})
    return render(templates(olt)[job], values(onu, olt, extra))


def _olt(onu):
    olt = onu.olt or OLT.objects.filter(name=onu.olt_name).first()
    if not olt:
        raise JobError("Pick which OLT this box is on first.")
    return olt


def simulated(olt):
    """Demo OLTs/routers only. A router behind the site agent always uses the real agent (like router changes do)."""
    if (olt.target_host or "").startswith("demo") or olt.router.is_demo:
        return True
    if olt.router.management == "agent":
        return False
    from .olt import simulated as sim

    return sim(olt)


# ------------------------------------------------------------------------------------------------ run a job
def start(onu, job, by=None, extra=None):
    """Start ``job`` for ``onu`` (or for its OLT, for find_new). Returns {"state", "detail", "lines"}."""
    if job not in JOBS:
        raise JobError("Unknown job.")
    extra = extra or {}
    if onu is not None and onu.is_demo and not onu.olt_id and not OLT.objects.filter(name=onu.olt_name).exists():
        return _sample(onu, job, by, extra)
    olt = _olt(onu) if onu else None
    return _start(olt, onu, job, by, extra)


def _sample(onu, job, by, extra):
    """Sample boxes (demo data with no OLT behind them): only NetPilot's record changes, and it says so."""
    if job == "authorize":
        onu.status, onu.last_seen_at = "online", timezone.now()
        onu.vlan = int(extra.get("vlan") or onu.vlan or 100)
        onu.profile = str(extra.get("profile") or onu.profile or "internet")[:60]
        if extra.get("customer") not in (None, ""):
            onu.customer_id = int(extra["customer"]) or None
        if by is not None and getattr(by, "pk", None):
            onu.authorized_by = by
    elif job == "remove":
        onu.status = "waiting"
    detail = f"{JOB_LABEL[job]} (sample box — no OLT was changed)"
    _mark(onu, "done", detail)
    audit(f"ops.onu_{job}", category="network", target=onu, actor=by, metadata={"simulated": True})
    return {"state": "done", "detail": detail, "lines": []}


def start_for_olt(olt, job, by=None):
    if job != "find_new":
        raise JobError("Only 'find new boxes' runs on a whole OLT.")
    return _start(olt, None, job, by, {})


def _start(olt, onu, job, by, extra):
    if olt.manage_via == "none":
        raise JobError(f"{olt.name} is set to 'watch only'. Choose how NetPilot configures it (Edit OLT → Configure through).")
    if onu and job == "authorize":
        if extra.get("customer") not in (None, ""):
            onu.customer_id = int(extra["customer"]) or None
        for k in ("onu_id", "vlan"):
            if extra.get(k) not in (None, ""):
                setattr(onu, k, int(extra[k]))
        if extra.get("port"):
            onu.port = str(extra["port"])[:30]
        if extra.get("onu_type"):
            onu.onu_type = str(extra["onu_type"])[:60]
        if extra.get("mode") in ("bridge", "router"):
            onu.mode = extra["mode"]
        if extra.get("profile"):
            onu.profile = str(extra["profile"])[:60]
        onu.olt, onu.olt_name = olt, olt.name
        if by is not None and getattr(by, "pk", None):
            onu.authorized_by = by
    if olt.manage_via == "smartolt":
        return _smartolt(olt, onu, job, by, extra)
    if job in ("authorize", "remove") and needs_checking(olt) and not simulated(olt):
        raise JobError(f"{olt.get_brand_display()} OLTs differ between models: open Devices → OLTs → {olt.name} → Commands, "
                       "check the lines against the OLT's manual and save them once. Then try again.")
    lines = render(templates(olt)["find_new"], {}) if job == "find_new" else render(templates(olt)[job], values(onu, olt, extra))
    if onu:
        _mark(onu, "waiting", f"{JOB_LABEL[job]}: sent to the OLT…")
    audit(f"ops.onu_{job}", category="network", target=onu or olt, actor=by,
          metadata={"olt": olt.name, "lines": len(lines), **({"simulated": True} if simulated(olt) else {})})
    if simulated(olt):
        return finish(olt, onu, job, True, _demo_output(olt, onu, job), lines=lines)
    if olt.router.management == "agent":
        from apps.network.models import SiteCommand

        node = olt.node or olt.router.node
        SiteCommand.objects.filter(key=_key(olt, onu, job), status="queued").update(status="superseded")
        cmd = SiteCommand.objects.create(
            node=node, action="olt_cli", key=_key(olt, onu, job), label=f"{JOB_LABEL[job]} {onu.serial if onu else olt.name}", by=by,
            args={"olt_id": olt.pk, "onu_id": onu.pk if onu else None, "job": job, "host": olt.lan_ip, "port": olt.cli_port,
                  "protocol": olt.cli_protocol, "username": olt.cli_username, "password": olt.cli_password,
                  "enable_password": olt.enable_password, "lines": lines})
        return {"state": "waiting", "command": cmd.pk, "lines": lines,
                "detail": "Sent to the site agent: it runs this on the OLT within a minute. This page updates by itself."}
    from .cli_runner import CliError, run

    host = olt.public_address.split(":")[0] if olt.public_address else olt.lan_ip
    try:
        ok, out = run(host, olt.cli_port, olt.cli_protocol, olt.cli_username, olt.cli_password, lines,
                      enable_password=olt.enable_password)
    except (CliError, OSError) as exc:
        return finish(olt, onu, job, False, str(exc), lines=lines)
    return finish(olt, onu, job, ok, out, lines=lines)


def _key(olt, onu, job):
    return f"onu:{onu.pk}:{job}" if onu else f"olt:{olt.pk}:{job}"


def _mark(onu, state, detail):
    onu.job_state, onu.job_detail, onu.job_at = state, str(detail)[-4000:], timezone.now()
    onu.save()


# ------------------------------------------------------------------------------------------------ results
RX = re.compile(r"(?:rx\s*optical\s*power[^:\n]*|rx\s*power[^:\n]*|\brx\b[^:\n]*|down\s+rx)\s*[:=]?\s*(-?\d+(?:\.\d+)?)", re.I)
TX = re.compile(r"(?:tx\s*optical\s*power[^:\n]*|tx\s*power[^:\n]*|\btx\b[^:\n]*)\s*[:=]?\s*(-?\d+(?:\.\d+)?)", re.I)
SN_FOUND = re.compile(r"\b([A-Z]{4}[0-9A-F]{8}|[A-Z]{4}-[0-9A-F]{8}|48575443[0-9A-F]{8}|5A544547[0-9A-F]{8})\b")
PORT_FOUND = re.compile(r"(?:F/S/P\s*:\s*|gpon-onu_|gpon-olt_|GPON\s*)(\d+/\d+/\d+)", re.I)


def _hex_sn(sn):
    """Huawei prints 485754431A2B3C4D for HWTC1A2B3C4D: the first 8 hex digits are the vendor letters."""
    if len(sn) == 16 and re.fullmatch(r"[0-9A-F]{16}", sn):
        try:
            return bytes.fromhex(sn[:8]).decode("ascii") + sn[8:]
        except ValueError:
            return sn
    return sn.replace("-", "")


def parse_signal(out):
    rx = tx = None
    for m in RX.finditer(out):
        v = float(m.group(1))
        if -40 <= v <= 5:
            rx = v
            break
    for m in TX.finditer(out):
        v = float(m.group(1))
        if -10 <= v <= 10:
            tx = v
            break
    return rx, tx


def parse_new(out):
    found, port = [], ""
    for line in out.splitlines():
        p = PORT_FOUND.search(line)
        if p:
            port = p.group(1)
        for m in SN_FOUND.finditer(line.upper()):
            sn = _hex_sn(m.group(1))
            if sn not in [f["serial"] for f in found]:
                found.append({"serial": sn, "port": port})
    return found


def finish(olt, onu, job, ok, out, lines=None):
    """Record what the OLT answered and update NetPilot's copy of the ONU."""
    now = timezone.now()
    out = str(out or "")
    res = {"state": "done" if ok else "failed", "lines": lines or [], "output": out[-4000:]}
    if job == "find_new":
        new = parse_new(out) if ok else []
        made = 0
        for f in new:
            o, created = OpticalUnit.objects.get_or_create(serial=f["serial"], defaults={
                "olt": olt, "olt_name": olt.name, "port": f["port"], "status": "waiting", "last_seen_at": now})
            made += created
            if not created and o.status == "waiting" and f["port"] and not o.port:
                o.port, o.olt, o.olt_name = f["port"], olt, olt.name
                o.save(update_fields=["port", "olt", "olt_name", "updated_at"])
        res["detail"] = (f"{len(new)} box(es) waiting on {olt.name}, {made} new in NetPilot." if ok else f"The OLT answered with an error.")
        return res
    if not onu:
        return res
    if ok:
        if job == "authorize":
            onu.status, onu.last_seen_at = "online", now
        elif job == "remove":
            onu.status, onu.vlan, onu.onu_id = "waiting", None, None
        elif job == "signal":
            rx, tx = parse_signal(out)
            if rx is not None:
                onu.rx_power = rx
                onu._np_signal_read = True  # history: record this check even if the level hasn't changed
            if tx is not None:
                onu.tx_power = tx
            res["rx_power"], res["tx_power"] = rx, tx
        detail = {"authorize": "Authorised on the OLT", "remove": "Removed from the OLT", "reboot": "Restart sent",
                  "signal": f"Signal read: {onu.rx_power} dBm" if onu.rx_power is not None else "Read, but no signal value found"}[job]
    else:
        detail = f"{JOB_LABEL[job]} failed — the OLT said: " + (out.strip().splitlines()[-1][:200] if out.strip() else "nothing")
    res["detail"] = detail
    _mark(onu, res["state"], detail + "\n\n" + out[-3500:])
    return res


def on_agent_result(cmd, ok, detail):
    """Called when the site agent reports an olt_cli job."""
    a = cmd.args or {}
    olt = OLT.objects.filter(pk=a.get("olt_id")).first()
    onu = OpticalUnit.objects.filter(pk=a.get("onu_id")).first() if a.get("onu_id") else None
    if olt:
        finish(olt, onu, a.get("job"), ok, detail, lines=a.get("lines"))


def _demo_output(olt, onu, job):
    if job == "signal":
        return "Rx optical power(dBm)                  : -21.35\nTx optical power(dBm)                  : 2.11\n(demo)"
    if job == "find_new":
        return "F/S/P : 0/1/2\nOnt SN : 48575443A1B2C3D4 (HWTC-A1B2C3D4)\n(demo)"
    return f"{job} ok (demo — no OLT was changed)"


# ------------------------------------------------------------------------------------------------ SmartOLT
def _smartolt(olt, onu, job, by, extra):
    import requests

    from apps.core.crypto import decrypt_value
    from apps.core.models import SystemSetting

    cfg = SystemSetting.get("ops.smartolt", {}) or {}
    if not cfg.get("url"):
        if simulated(olt):
            return finish(olt, onu, job, True, _demo_output(olt, onu, job))
        raise JobError("Connect SmartOLT first (Settings → SmartOLT: address and API key).")
    base, head = cfg["url"].rstrip("/") + "/api", {"X-Token": decrypt_value(cfg.get("key", ""))}
    try:
        if job == "find_new":
            r = requests.get(f"{base}/onu/unconfigured_onus" + (f"_for_olt/{olt.smartolt_olt_id}" if olt.smartolt_olt_id else ""),
                             headers=head, timeout=30)
            r.raise_for_status()
            rows = r.json().get("response") or []
            text = "\n".join(f"F/S/P : 0/{x.get('board')}/{x.get('port')}\nOnt SN : {x.get('sn')}" for x in rows if isinstance(x, dict))
            return finish(olt, None, job, True, text)
        if job == "authorize":
            v = values(onu, olt, extra)
            data = {"olt_id": olt.smartolt_olt_id, "pon_type": "gpon", "board": v["slot"], "port": v["pon"], "sn": v["sn"],
                    "vlan": v["vlan"], "onu_type": v["onu_type"], "zone": extra.get("zone") or "Default",
                    "name": v["desc"], "onu_mode": "routing" if v["mode"] == "router" else "bridging"}
            r = requests.post(f"{base}/onu/authorize_onu", headers=head, data=data, timeout=60)
            r.raise_for_status()
            body = r.json()
            ok = bool(body.get("status", True))
            if ok and body.get("onu_external_id"):
                onu.external_id = str(body["onu_external_id"])[:80]
            return finish(olt, onu, job, ok, str(body.get("response") or body)[:2000])
        ext = onu.external_id or onu.serial
        path = {"remove": f"onu/delete/{ext}", "reboot": f"onu/reboot/{ext}", "signal": f"onu/get_onu_signal/{ext}"}[job]
        r = (requests.get if job == "signal" else requests.post)(f"{base}/{path}", headers=head, timeout=30)
        r.raise_for_status()
        body = r.json()
        if job == "signal":
            text = f"Rx power: {body.get('onu_signal_1490') or body.get('onu_signal_value') or ''}\nTx power: {body.get('onu_signal_1310') or ''}"
            return finish(olt, onu, job, bool(body.get("status", True)), text)
        return finish(olt, onu, job, bool(body.get("status", True)), str(body.get("response") or body)[:2000])
    except requests.RequestException as exc:
        return finish(olt, onu, job, False, f"SmartOLT didn't accept it: {exc}")
