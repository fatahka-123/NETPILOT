"""Live mode: once NetPilot serves real, paying customers, nothing simulated may ever grant internet access.

Turned on with NETPILOT_LIVE=true on the server (survives database resets) or by the owner from Admin → Go live.
While live:
- payments must go through live M-Pesa: no simulated, demo or sandbox payment can start, be "completed" or
  activate anything (sandbox money isn't real money);
- the demo accounts (…@demo.netpilot.co.ke, whose passwords are public) can't sign in and are switched off;
- demo data is never seeded;
- anything still in demo mode raises an "Act now" alert to the owner.
"""
from django.conf import settings
from django.utils import timezone

DEMO_DOMAIN = "@demo.netpilot.co.ke"


def live_mode():
    if getattr(settings, "NETPILOT_LIVE", False):
        return True
    from .models import SystemSetting

    return bool(SystemSetting.get("system.live_mode", False))


def real_network():
    """True when NetPilot can switch real internet on: routers (MikroTik) or the RADIUS server are connected for real."""
    from .integrations import integration_mode

    if integration_mode("mikrotik") == "live" or integration_mode("freeradius") in ("live", "sandbox"):
        return True
    # A real router behind Starlink is driven by its site agent whatever the MikroTik setting says: once it's
    # registered, anything NetPilot activates can reach it, so only real money may switch internet on.
    from apps.network.models import Router

    return Router.objects.filter(is_demo=False, management="agent").exists()


def real_money_required():
    """Only real (live M-Pesa) money may give internet: when the system is live, AND whenever real routers or RADIUS
    are connected — even before "Go live" is switched on — so a Safaricom sandbox or demo payment (no real money)
    can never switch real internet on."""
    return live_mode() or real_network()


def scheduler_alive(beat=None, max_age_seconds=600):
    """True when the background scheduler reported in recently (it writes a heartbeat every minute)."""
    from datetime import datetime

    from .models import SystemSetting

    beat = beat if beat is not None else SystemSetting.get("scheduler.heartbeat")
    try:
        return (timezone.now() - datetime.fromisoformat(beat)).total_seconds() < max_age_seconds
    except (TypeError, ValueError):
        return False


def is_demo_email(email):
    return str(email or "").lower().endswith(DEMO_DOMAIN)


def demo_accounts_off():
    """Demo accounts can't sign in on a live system, or on the real server unless NETPILOT_DEMO_ACCOUNTS=true."""
    return live_mode() or not getattr(settings, "DEMO_ACCOUNTS_ENABLED", True)


def lock_demo_accounts():
    """Switch off every demo account (their passwords are published in the demo guide)."""
    from apps.accounts.models import User

    return User.objects.filter(email__iendswith=DEMO_DOMAIN, is_active=True).update(is_active=False)


def readiness():
    """What still stands between this system and real customers. blocking=True items must be fixed before going live."""
    from apps.core.integrations import integration_mode
    from apps.network.models import Router
    from apps.payments.mpesa_config import active_environment

    from .models import SystemSetting

    items = []

    def add(key, ok, label, detail, blocking=False):
        items.append({"key": key, "ok": bool(ok), "label": label, "detail": detail, "blocking": blocking and not ok})

    env = active_environment()
    add("mpesa", env == "live", "M-Pesa payments are live",
        "Payments use live Daraja keys." if env == "live" else
        f"M-Pesa is in {env} mode: payments there aren't real money. Enter the live keys in Admin → M-Pesa settings.",
        blocking=True)
    demo_routers = Router.objects.filter(is_managed=True).exclude(provisioning_method="radius")
    router_modes = {integration_mode("mikrotik"), integration_mode("freeradius")}
    add("network", "demo" not in router_modes, "Routers and RADIUS are connected for real",
        "MikroTik and RADIUS run live." if "demo" not in router_modes else
        "MikroTik/RADIUS are still simulated: customers would show as connected without the router being told.",
        blocking=True)
    add("routers", Router.objects.filter(is_managed=True).exists(), "At least one router is added",
        f"{Router.objects.filter(is_managed=True).count()} router(s) registered ({demo_routers.count()} managed directly).")
    sms = integration_mode("sms")
    add("sms", sms == "live", "SMS sending is live",
        "Codes and Wi-Fi vouchers are sent by SMS." if sms == "live" else
        "SMS is not live: customers won't receive sign-up codes or Wi-Fi codes by text.")
    email = getattr(settings, "EMAIL_BACKEND", "")
    add("email", "console" not in email and "locmem" not in email, "Email sending is set up",
        "Receipts and owner alerts are emailed." if "console" not in email else
        "Emails are only written to the server log: owner alerts and receipts won't arrive by email.")
    db = settings.DATABASES["default"]
    permanent = "sqlite" not in db.get("ENGINE", "") and not getattr(settings, "NETPILOT_EPHEMERAL_DB", False)
    add("database", permanent, "The database is permanent",
        "Customer and payment records are kept." if permanent else
        "The database is temporary: customers, payments and history could be lost on restart.", blocking=True)
    beat = SystemSetting.get("scheduler.heartbeat")
    fresh = scheduler_alive(beat)
    add("automation", fresh, "Automatic jobs are running",
        "Cut-offs, renewals, reminders and payment checks run on schedule." if fresh else
        "The automatic jobs haven't reported in the last 10 minutes: expired customers may not be cut off.")
    from apps.accounts.models import User

    demo_active = User.objects.filter(email__iendswith=DEMO_DOMAIN, is_active=True).count()
    add("demo_accounts", demo_active == 0, "Demo accounts are switched off",
        "No demo account can sign in." if not demo_active else
        f"{demo_active} demo accounts with published passwords can still sign in. Going live switches them off.")
    return {"live": live_mode(), "items": items, "can_go_live": not any(i["blocking"] for i in items)}
