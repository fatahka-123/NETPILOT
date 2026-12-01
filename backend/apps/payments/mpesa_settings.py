"""M-Pesa settings managed from NetPilot Pay & Finance (GET/PUT /payments/mpesa-settings/ and actions).

Sandbox and live keep separate credential sets (see mpesa_config). Saved settings apply to every account at once.
Secrets are stored encrypted and never returned — only whether each is set and its last 4 characters.
"""
import re
import secrets as pysecrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework import permissions, response, views
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.audit import audit
from apps.core.exceptions import IntegrationError
from apps.core.hosting import persist_env, persistence_available
from apps.core.models import IntegrationConfig

import logging

from .mpesa_config import (ENV_FIELDS, ENVIRONMENTS, MODES, SANDBOX, SECRET_FIELDS, TYPES, _parts, active_environment,
                           environment_source, get_config, missing_for, resolve)

logger = logging.getLogger("netpilot.mpesa")

LABELS = {"shortcode": "Paybill/Till number", "consumer_key": "consumer key", "consumer_secret": "consumer secret",
          "passkey": "passkey"}


def mpesa_config(create=False, tenant=None):  # kept for existing callers
    return get_config(tenant, create=create)


def business_number(tenant=None):
    from .mpesa_config import business_number as bn

    return bn(tenant=tenant)


def _tenant(request):
    return getattr(request.user, "tenant", None)


def _ephemeral_storage():
    db = settings.DATABASES["default"]
    return bool(db["ENGINE"].endswith("sqlite3") and getattr(settings, "RENDER_EXTERNAL_HOSTNAME", ""))


def _hint(v):
    return f"••••{v[-4:]}" if v and len(v) > 6 else ("••••" if v else "")


def _callback_status():
    from .models import PaymentCallback

    since = timezone.now() - timedelta(hours=24)
    qs = PaymentCallback.objects.all()
    last = qs.order_by("-received_at").first()
    return {"last_received_at": last.received_at if last else None, "last_kind": last.kind if last else None,
            "last_24h": qs.filter(received_at__gte=since).count(),
            "rejected_24h": qs.filter(received_at__gte=since, token_valid=False).count(),
            "errors_24h": qs.filter(received_at__gte=since).exclude(processing_error="").count()}


def describe(cfg):
    conf, envs, senvs, sec = _parts(cfg)
    active = active_environment(cfg)
    shared = resolve("live", cfg)
    base = shared["callback_base_url"]
    out_envs = {}
    for e in ENVIRONMENTS:
        r = resolve(e, cfg)
        per_env = getattr(settings, "MPESA_ENVIRONMENTS", {}).get(e, {})
        out_envs[e] = {
            "shortcode": r["shortcode"], "store_number": r["store_number"], "transaction_type": r["transaction_type"],
            "initiator_name": r["initiator_name"],
            "secrets": {f: {"set": bool(r[f]), "hint": _hint(r[f]),
                            "source": "saved" if senvs[e].get(f) else ("server" if r[f] else "")} for f in SECRET_FIELDS},
            "using_public_sandbox_values": e == "sandbox" and r["shortcode"] == SANDBOX["shortcode"],
            "missing": [LABELS.get(m, m) for m in missing_for(e, cfg)],
            "c2b_registered_at": (conf.get("c2b_registered") or {}).get(e),
            "from_server": [f for f in ENV_FIELDS if per_env.get(f.upper()) and not envs[e].get(f)],
        }
    return {
        "mode": active, "mode_source": environment_source(cfg), "modes": [{"value": "disabled", "label": "Off (no M-Pesa payments)"},
                                  {"value": "demo", "label": "Demo (simulated)"},
                                  {"value": "sandbox", "label": "Sandbox (Safaricom test system)"},
                                  {"value": "live", "label": "Live (real money)"}],
        "environments": out_envs, "transaction_types": [{"value": k, "label": v} for k, v in TYPES.items()],
        "account_name": shared["account_name"], "account_reference": shared["account_reference"],
        "transaction_description": shared["transaction_description"], "timeout_minutes": shared["timeout_minutes"],
        "currency": "KES", "callback_base_url": base,
        "callback_urls": {k: f"{base}/api/v1/payments/pay/notify/{k}/••••••/"
                          for k in ("stk", "c2b-confirmation", "c2b-validation")},
        "callback_token_set": bool(shared["callback_token"]),
        "callback_status": _callback_status(),
        "status": cfg.status if cfg else "unconfigured", "last_error": cfg.last_error if cfg else "",
        "last_success_at": cfg.last_success_at if cfg else None, "updated_at": cfg.updated_at if cfg else None,
        "sandbox_test_phone": SANDBOX["test_phone"],
        "storage_resets_on_restart": _ephemeral_storage(),
        "kept_after_restart": (not _ephemeral_storage()) or persistence_available(),
        "paybill_number": out_envs[active]["shortcode"] if active in ENVIRONMENTS else out_envs["live"]["shortcode"],
    }


def _persist(cfg):
    """Also keep the settings in the host environment so they survive restarts (when the host allows it)."""
    conf, envs, senvs, sec = _parts(cfg)
    values = {"MPESA_ENVIRONMENT": cfg.mode, "MPESA_CALLBACK_TOKEN": sec.get("callback_token"),
              "MPESA_CALLBACK_BASE_URL": conf.get("callback_base_url"), "MPESA_ACCOUNT_NAME": conf.get("account_name"),
              "MPESA_ACCOUNT_REFERENCE": conf.get("account_reference"),
              "MPESA_TRANSACTION_DESCRIPTION": conf.get("transaction_description"),
              "MPESA_TIMEOUT_MINUTES": conf.get("timeout_minutes")}
    for e in ENVIRONMENTS:
        for f in ENV_FIELDS:
            values[f"MPESA_{e.upper()}_{f.upper()}"] = envs[e].get(f)
        for f in SECRET_FIELDS:
            values[f"MPESA_{e.upper()}_{f.upper()}"] = senvs[e].get(f)
    return persist_env(values)


def _save(cfg, conf, envs, senvs, sec):
    sec = {k: v for k, v in sec.items() if k not in SECRET_FIELDS and k not in ENVIRONMENTS}
    sec.update({e: senvs[e] for e in ENVIRONMENTS})
    conf = {k: v for k, v in conf.items() if k not in ENV_FIELDS}
    conf["environments"] = envs
    cfg.config, cfg.secrets = conf, sec


def _require(request, code):
    if not request.user.has_code(code):
        raise PermissionDenied("You don't have access to M-Pesa settings.")


class MpesaSettingsView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        _require(request, "payments.view")
        return response.Response(describe(get_config(_tenant(request))))

    @transaction.atomic
    def put(self, request):
        _require(request, "payments.manage")
        d = request.data or {}
        cfg = get_config(_tenant(request), create=True)
        cfg = IntegrationConfig.objects.select_for_update().get(pk=cfg.pk)
        conf, envs, senvs, sec = _parts(cfg)
        errors, changed = {}, []

        # Per-environment values: {"environments": {"sandbox": {...}}}, or flat fields for one "environment".
        updates = dict(d.get("environments") or {})
        if not updates and any(k in d for k in ENV_FIELDS + SECRET_FIELDS + ("paybill_number",)):
            cur = active_environment(cfg)
            target = d.get("environment") or (d.get("mode") if d.get("mode") in ENVIRONMENTS else
                                              cur if cur in ENVIRONMENTS else "live")
            updates = {target: {**{k: d[k] for k in ENV_FIELDS + SECRET_FIELDS if k in d},
                                **({"shortcode": d["paybill_number"]} if "paybill_number" in d else {})}}
        for e, vals in updates.items():
            if e not in ENVIRONMENTS or not isinstance(vals, dict):
                continue
            for f in ("shortcode", "store_number"):
                if f in vals:
                    num = re.sub(r"\s", "", str(vals.get(f) or ""))
                    if num and not re.fullmatch(r"\d{5,7}", num):
                        errors[f"{e}.{f}"] = ["Use the 5–7 digit number from Safaricom."]
                    elif e == "live" and num == SANDBOX["shortcode"]:
                        errors[f"{e}.{f}"] = ["174379 is Safaricom's sandbox test number — it can't take real payments."]
                    else:
                        envs[e][f] = num
                        changed.append(f"{e}.{f}")
            if "transaction_type" in vals:
                if vals["transaction_type"] not in TYPES:
                    errors[f"{e}.transaction_type"] = ["Choose Paybill or Till."]
                else:
                    envs[e]["transaction_type"] = vals["transaction_type"]
            if "initiator_name" in vals:
                envs[e]["initiator_name"] = str(vals.get("initiator_name") or "").strip()[:60]
            for f in SECRET_FIELDS:  # blank = keep the saved value
                v = str(vals.get(f) or "").strip()
                if v:
                    if e == "live" and f == "passkey" and v == SANDBOX["passkey"]:
                        errors[f"{e}.{f}"] = ["That is the public sandbox passkey. Use the live passkey Safaricom sent you."]
                        continue
                    senvs[e][f] = v
                    changed.append(f"{e}.{f}")

        if "account_name" in d:
            conf["account_name"] = str(d.get("account_name") or "").strip()[:60]
        if "account_reference" in d:
            if d["account_reference"] not in ("account_number", "payment_reference"):
                errors["account_reference"] = ["Choose the customer's account number or the payment reference."]
            else:
                conf["account_reference"] = d["account_reference"]
        if "transaction_description" in d:
            conf["transaction_description"] = re.sub(r"[^\w .-]", "", str(d.get("transaction_description") or ""))[:13]
        if "timeout_minutes" in d:
            try:
                t = int(d.get("timeout_minutes") or 3)
                if not 1 <= t <= 30:
                    raise ValueError
                conf["timeout_minutes"] = t
            except (TypeError, ValueError):
                errors["timeout_minutes"] = ["Use 1–30 minutes."]
        if "callback_base_url" in d:
            url = str(d.get("callback_base_url") or "").strip().rstrip("/")
            if url == settings.PUBLIC_SITE_URL.rstrip("/"):
                url = ""  # the site's own address is the default; don't pin it
            if url and not re.fullmatch(r"https?://[\w.-]+(:\d+)?", url):
                errors["callback_base_url"] = ["Use your site's address, e.g. https://netpilot.co.ke"]
            else:
                conf["callback_base_url"] = url
        if not sec.get("callback_token") and not settings.MPESA["CALLBACK_TOKEN"]:
            sec["callback_token"] = pysecrets.token_hex(32)  # hex: never contains words Safaricom blocks

        mode = d.get("mode") or active_environment(cfg)
        if mode not in MODES:
            errors["mode"] = ["Choose Off, Demo, Sandbox or Live."]
        _save(cfg, conf, envs, senvs, sec)  # in memory only until everything checks out
        if mode in ENVIRONMENTS:
            missing = missing_for(mode, cfg)
            if missing:
                errors["mode"] = [f"To use {mode}, fill in the {mode} " + ", ".join(LABELS.get(m, m) for m in missing) + "."]
            if not resolve(mode, cfg)["callback_base_url"].startswith("https://"):
                errors["callback_base_url"] = ["Safaricom only sends confirmations to an https address, e.g. https://netpilot.co.ke"]
        if errors:
            raise ValidationError(errors)
        if mode != active_environment(cfg):
            changed.append(f"mode:{active_environment(cfg)}->{mode}")
        if "mode" in d:  # the admin picked it here: from now on this page decides, not the server setting
            cfg.config = {**(cfg.config or {}), "mode_chosen": True}
        cfg.mode = mode
        if any(c.split(".")[-1] in ("consumer_key", "consumer_secret", "shortcode") or c.startswith("mode") for c in changed):
            cfg.status, cfg.last_error = ("ok" if mode in ("demo", "disabled") else "unconfigured"), ""
        cfg.save()
        audit("payments.mpesa_settings_updated", category="finance", target=cfg,
              changes={c: "updated" for c in changed})  # never the values themselves
        return response.Response({**describe(cfg), "persisted": _persist(cfg)})


class MpesaSettingsTestView(views.APIView):
    """Actions: test (OAuth token), stk-test, register-urls, sandbox-defaults, disable, rotate-callback-token."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, action):
        _require(request, "payments.manage")
        from .mpesa import DarajaClient

        cfg = get_config(_tenant(request), create=True)
        env = request.data.get("environment") or active_environment(cfg)
        try:
            if action == "test":
                if env not in ENVIRONMENTS:
                    return self._ok(cfg, action, f"{env.title()} mode: no connection to Safaricom is needed.")
                client = DarajaClient.from_settings(cfg=cfg, environment=env)
                client.access_token(fresh=True)
                minutes = getattr(client, "token_expires_in", 3599) // 60
                return self._ok(cfg, action, f"Connected to Safaricom {env}: the keys work and an access token was "
                                             f"issued (valid about {minutes} minutes).")
            if action == "stk-test":
                return self._stk_test(request, cfg)
            if action == "register-urls":
                if env not in ENVIRONMENTS:
                    raise ValidationError({"environment": ["Choose Sandbox or Live first."]})
                client = DarajaClient.from_settings(cfg=cfg, environment=env)
                if not client.callback_base.startswith("https://"):
                    raise ValidationError({"callback_base_url": ["Safaricom needs an https address."]})
                client.register_c2b_urls()
                conf = dict(cfg.config)
                conf["c2b_registered"] = {**(conf.get("c2b_registered") or {}), env: timezone.now().isoformat()}
                cfg.config = conf
                return self._ok(cfg, action, "Safaricom will now send Paybill payments to NetPilot.")
            if action == "sandbox-defaults":
                conf, envs, senvs, sec = _parts(cfg)
                envs["sandbox"].update(shortcode=SANDBOX["shortcode"], transaction_type="CustomerPayBillOnline",
                                       store_number="")
                senvs["sandbox"]["passkey"] = SANDBOX["passkey"]
                if not sec.get("callback_token") and not settings.MPESA["CALLBACK_TOKEN"]:
                    sec["callback_token"] = pysecrets.token_hex(32)  # hex: never contains words Safaricom blocks
                _save(cfg, conf, envs, senvs, sec)
                ready = not missing_for("sandbox", cfg)
                cfg.save()
                _persist(cfg)
                return self._ok(cfg, action, "Sandbox test Paybill 174379 and its passkey are filled in. " + (
                    "Your sandbox keys are saved — choose Sandbox and save to start." if ready else
                    "Now paste the consumer key and secret from your Daraja sandbox app and save."))
            if action == "disable":
                cfg.mode = "disabled"
                cfg.config = {**(cfg.config or {}), "mode_chosen": True}
                cfg.save()
                _persist(cfg)
                return self._ok(cfg, action, "M-Pesa payments are switched off. Customers see a clear message.")
            if action == "rotate-callback-token":
                sec = dict(cfg.secrets)
                sec["callback_token"] = pysecrets.token_hex(32)  # hex: never contains words Safaricom blocks
                cfg.secrets = sec
                conf = dict(cfg.config)
                conf.pop("c2b_registered", None)
                cfg.config = conf
                cfg.save()
                _persist(cfg)
                return self._ok(cfg, action, "New confirmation address created. STK payments use it at once; click "
                                             "Register Paybill confirmations so Paybill payments use it too.")
            raise ValidationError({"action": ["Unknown action."]})
        except IntegrationError as e:
            logger.warning("M-Pesa %s (%s) failed: %s", action, env, e)  # message only; keys are never logged
            cfg.status, cfg.last_error, cfg.last_error_at = "error", str(e)[:500], timezone.now()
            cfg.save(update_fields=["status", "last_error", "last_error_at", "updated_at"])
            return response.Response({"ok": False, "message": str(e), "settings": describe(cfg)}, status=400)

    def _ok(self, cfg, action, message, **extra):
        logger.info("M-Pesa %s ok: %s", action, message)
        cfg.status, cfg.last_error, cfg.last_success_at = "ok", "", timezone.now()
        cfg.save()
        audit(f"payments.mpesa_{action.replace('-', '_')}", category="finance", target=cfg)
        return response.Response({"ok": True, "message": message, "settings": describe(cfg), **extra})

    def _stk_test(self, request, cfg):
        from .serializers import PaymentSerializer
        from .services import initiate_payment

        try:
            amount = int(request.data.get("amount") or 1)
        except (TypeError, ValueError):
            raise ValidationError({"amount": ["Enter a whole number of shillings."]})
        if not 1 <= amount <= 1000:
            raise ValidationError({"amount": ["Use KES 1–1,000 for a test."]})
        pay = initiate_payment(purpose="other", amount=amount, phone=request.data.get("phone", ""),
                               initiated_by=request.user, description="Test", tenant=_tenant(request))
        if pay.status == "failed":
            raise IntegrationError(pay.result_description or "Safaricom did not accept the request.", kind="mpesa")
        msg = ("Demo mode: a simulated prompt was created." if pay.is_demo else
               "Safaricom accepted the request — the prompt should appear on the phone now. NetPilot shows the "
               "result as soon as Safaricom confirms it.")
        return self._ok(cfg, "stk-test", msg, payment=PaymentSerializer(pay).data)
