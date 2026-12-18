"""Device actions beyond watching: Starlink dish restart / stow, router updates, settings templates and restore.

Starlink jobs go to the site agent next to the dish (the dish only answers on its own LAN, 192.168.100.1).
Router jobs go through the usual router client (directly, or queued for the site agent behind Starlink).
Everything is owner/manager-only and written to the audit log.
"""
import json

from django.utils import timezone

from apps.core.audit import audit

from . import mikrotik
from .models import ConfigTemplate, Router, SiteCommand, StarlinkTerminal

STARLINK_JOBS = {"reboot": "starlink_reboot", "stow": "starlink_stow", "unstow": "starlink_unstow"}
STARLINK_LABEL = {"reboot": "Restart dish", "stow": "Stow dish (flat, for moving or storms)", "unstow": "Unstow dish (back to work)"}


class ActionError(Exception):
    pass


def _agent_live(node_id):
    from datetime import timedelta

    from .models import AgentToken

    return bool(node_id) and AgentToken.objects.filter(node_id=node_id, is_active=True,
                                                         last_used_at__gte=timezone.now() - timedelta(minutes=10)).exists()


def _starlink_simulated(t):
    """A site agent reporting for the dish's site → the real dish. Otherwise only demo mode simulates."""
    from apps.core.integrations import integration_mode

    if _agent_live(t.node_id):
        return False
    return integration_mode("starlink") == "demo"


def starlink_action(t: StarlinkTerminal, what, by=None):
    if what not in STARLINK_JOBS:
        raise ActionError("Unknown dish action.")
    audit(f"network.starlink_{what}", category="network", target=t, actor=by,
          metadata={"simulated": True} if _starlink_simulated(t) else {})
    if _starlink_simulated(t):
        t.latest_metrics = {**(t.latest_metrics or {}), "last_action": {"what": what, "ok": True, "at": timezone.now().isoformat(),
                                                                         "detail": f"{STARLINK_LABEL[what]} (demo — no dish was changed)"}}
        t.save(update_fields=["latest_metrics", "updated_at"])
        return {"state": "done", "detail": f"{STARLINK_LABEL[what]}: done (demo)."}
    if not t.node_id:
        raise ActionError("Set the dish's site first (edit the terminal → Site), so NetPilot knows which site agent to ask.")
    if not _agent_live(t.node_id):
        raise ActionError("No site agent has reported from this dish's site in the last 10 minutes — start or check the agent first.")
    key = f"starlink:{t.pk}"
    SiteCommand.objects.filter(key=key, status="queued").update(status="superseded")
    cmd = SiteCommand.objects.create(node_id=t.node_id, action=STARLINK_JOBS[what], key=key, label=f"{STARLINK_LABEL[what]} — {t.name}",
                                     args={"terminal_id": t.pk, "dish": t.dish_ip or "192.168.100.1"}, by=by)
    return {"state": "waiting", "command": cmd.pk,
            "detail": "Sent to the site agent next to the dish: it does this within a minute."}


def starlink_job_done(cmd, ok, detail):
    t = StarlinkTerminal.objects.filter(pk=(cmd.args or {}).get("terminal_id")).first()
    if t:
        what = cmd.action.replace("starlink_", "")
        t.latest_metrics = {**(t.latest_metrics or {}), "last_action": {"what": what, "ok": ok, "at": timezone.now().isoformat(),
                                                                         "detail": str(detail)[:300]}}
        t.save(update_fields=["latest_metrics", "updated_at"])


# ------------------------------------------------------------------------------------------------ routers
def _result(router, res):
    if isinstance(res, dict) and res.get("queued"):
        return {"state": "waiting", "command": res.get("command"),
                "detail": f"Sent to the site agent for {router.name}: it does this within a minute."}
    return {"state": "done", "result": res, "detail": (res.get("detail") if isinstance(res, dict) else str(res)) or "Done."}


def check_update(router, by=None):
    res = mikrotik.call(router, "check_update", "stable")
    router_last = _result(router, res)
    if router_last["state"] == "done":
        _remember(router, "update_check", res)
    return router_last


def install_update(router, by=None):
    audit("network.router_update_install", category="network", target=router, actor=by)
    return _result(router, mikrotik.call(router, "install_update"))


def firmware_upgrade(router, by=None):
    audit("network.router_firmware_upgrade", category="network", target=router, actor=by)
    return _result(router, mikrotik.call(router, "routerboard_upgrade"))


def _remember(router, what, data):
    from django.core.cache import cache

    cache.set(f"router-upkeep:{router.pk}:{what}", {"at": timezone.now().isoformat(), "data": data}, 7 * 86400)


def upkeep_state(router):
    """Last update check and the latest upkeep jobs (for the router page)."""
    from django.core.cache import cache

    from .models import RouterCommand

    check = cache.get(f"router-upkeep:{router.pk}:update_check")
    jobs = []
    for c in RouterCommand.objects.filter(router=router, action__in=("check_update", "install_update", "routerboard_upgrade", "run_script")).order_by("-id")[:10]:
        detail = (c.result or {}).get("detail", "")
        if c.action == "check_update" and c.status == "done" and detail:
            try:
                data = json.loads(detail.replace("'", '"').replace("None", "null"))
                if not check or check.get("at", "") < c.done_at.isoformat():
                    check = {"at": c.done_at.isoformat(), "data": data}
            except ValueError:
                pass
        jobs.append({"id": c.pk, "action": c.action, "status": c.status, "detail": detail[:300], "at": (c.done_at or c.created_at).isoformat()})
    return {"update_check": check, "jobs": jobs}


def apply_template(tpl: ConfigTemplate, routers, by=None, dry_run=True):
    from .routeros_jobs import check_template

    problems = check_template(tpl.body)
    if problems:
        raise ActionError(" ".join(problems[:3]))
    lines = [x for x in tpl.body.splitlines() if x.strip() and not x.strip().startswith("#")]
    if dry_run:
        return {"dry_run": True, "routers": [r.name for r in routers], "lines": lines}
    out = []
    for r in routers:
        job = f"t{tpl.pk}-{int(timezone.now().timestamp())}"
        try:
            res = _result(r, mikrotik.call(r, "run_script", job, tpl.body))
        except Exception as exc:  # noqa: BLE001 — one router failing never stops the others
            res = {"state": "failed", "detail": str(exc)[:200]}
        out.append({"router": r.name, **res})
    audit("network.template_applied", category="network", target=tpl, actor=by, metadata={"routers": [r.name for r in routers]})
    return {"dry_run": False, "results": out}


def restore_backup(backup, by=None, dry_run=True):
    from .routeros_jobs import restore_lines

    body = restore_lines(backup)
    if not body:
        raise ActionError("This backup has nothing that can be put back.")
    if dry_run:
        return {"dry_run": True, "lines": body.splitlines()}
    audit("network.router_restore", category="network", target=backup.router, actor=by, metadata={"backup": backup.pk})
    return _result(backup.router, mikrotik.call(backup.router, "run_script", f"restore-{backup.pk}", body))


def routers_for(ids):
    rs = list(Router.objects.filter(pk__in=[int(i) for i in ids if str(i).isdigit()]))
    if not rs:
        raise ActionError("Pick at least one router.")
    return rs
