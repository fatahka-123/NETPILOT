"""M-Pesa (Daraja) settings managed from NetPilot Pay & Finance.

One IntegrationConfig row of kind "mpesa" is the single source of truth. Every payment, Paybill instruction,
callback check and C2B registration reads it at the moment it runs, so a change applies to every account at once.
Secrets are stored encrypted and are never sent back to the browser — only whether each one is set.
"""
import re
import secrets as pysecrets

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from rest_framework import permissions, response, views
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.audit import audit
from apps.core.exceptions import IntegrationError
from apps.core.models import IntegrationConfig

SECRET_FIELDS = ("consumer_key", "consumer_secret", "passkey", "security_credential")
MODES = ("demo", "sandbox", "live")
TYPES = {"CustomerPayBillOnline": "Paybill", "CustomerBuyGoodsOnline": "Till (Buy Goods)"}


def mpesa_config(create=False):
    cfg = IntegrationConfig.objects.filter(kind="mpesa").order_by("-updated_at").first()
    if cfg is None and create:
        cfg = IntegrationConfig.objects.create(kind="mpesa", name="M-Pesa Daraja", mode=settings.MPESA["MODE"] or "demo")
    return cfg


def business_number():
    """The Paybill/Till customers pay to — the saved setting, or the server's environment value."""
    cfg = mpesa_config()
    return ((cfg and cfg.config.get("shortcode")) or settings.MPESA.get("SHORTCODE") or "").strip()


def _ephemeral_storage():
    db = settings.DATABASES["default"]
    return bool(settings.MPESA and db["ENGINE"].endswith("sqlite3") and (getattr(settings, "RENDER_EXTERNAL_HOSTNAME", "")))


def _last4(v):
    return f"••••{v[-4:]}" if v and len(v) > 6 else ("••••" if v else "")


def describe(cfg):
    from .mpesa import DarajaClient

    s = settings.MPESA
    sec = cfg.secrets if cfg else {}
    conf = cfg.config if cfg else {}
    client = DarajaClient.from_settings()
    base = client.callback_base or settings.PUBLIC_SITE_URL
    return {
        "mode": cfg.mode if cfg else (s["MODE"] or "demo"),
        "paybill_number": conf.get("shortcode") or s["SHORTCODE"] or "",
        "transaction_type": conf.get("transaction_type") or s["TRANSACTION_TYPE"],
        "transaction_types": [{"value": k, "label": v} for k, v in TYPES.items()],
        "account_name": conf.get("account_name", ""),
        "callback_base_url": conf.get("callback_base_url") or s["CALLBACK_BASE_URL"] or settings.PUBLIC_SITE_URL,
        "initiator_name": conf.get("initiator_name", ""),
        "secrets": {f: {"set": bool(sec.get(f) or s.get(f.upper(), "")), "hint": _last4(sec.get(f) or s.get(f.upper(), ""))}
                    for f in SECRET_FIELDS},
        "callback_token_set": bool(client.callback_token),
        "confirmation_url": f"{base.rstrip('/')}/api/v1/payments/mpesa/callback/c2b-confirmation/••••/",
        "status": cfg.status if cfg else "unconfigured", "last_error": cfg.last_error if cfg else "",
        "last_success_at": cfg.last_success_at if cfg else None, "updated_at": cfg.updated_at if cfg else None,
        "c2b_registered_at": conf.get("c2b_registered_at"),
        "ready_for_live": not _missing(cfg, "live"),
        "missing_for_live": _missing(cfg, "live"),
        "storage_resets_on_restart": _ephemeral_storage(),
    }


def _missing(cfg, mode):
    if mode == "demo":
        return []
    s = settings.MPESA
    sec = cfg.secrets if cfg else {}
    conf = cfg.config if cfg else {}
    need = {"paybill_number": conf.get("shortcode") or s["SHORTCODE"],
            "consumer_key": sec.get("consumer_key") or s["CONSUMER_KEY"],
            "consumer_secret": sec.get("consumer_secret") or s["CONSUMER_SECRET"],
            "passkey": sec.get("passkey") or s["PASSKEY"]}
    return [k for k, v in need.items() if not v]


class MpesaSettingsView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]

    def _check(self, request, code):
        if not request.user.has_code(code):
            raise PermissionDenied("You don't have access to M-Pesa settings.")

    def get(self, request):
        self._check(request, "payments.view")
        return response.Response(describe(mpesa_config()))

    @transaction.atomic
    def put(self, request):
        self._check(request, "payments.manage")
        d = request.data or {}
        cfg = mpesa_config(create=True)
        cfg = IntegrationConfig.objects.select_for_update().get(pk=cfg.pk)
        conf, sec = dict(cfg.config or {}), dict(cfg.secrets)
        errors, changed = {}, []

        mode = d.get("mode", cfg.mode)
        if mode not in MODES:
            errors["mode"] = ["Choose demo, sandbox or live."]
        if "paybill_number" in d:
            num = re.sub(r"\s", "", str(d.get("paybill_number") or ""))
            if num and not re.fullmatch(r"\d{5,7}", num):
                errors["paybill_number"] = ["A Paybill or Till number is 5–7 digits."]
            elif num != conf.get("shortcode", ""):
                conf["shortcode"] = num
                changed.append("paybill_number")
        if "transaction_type" in d:
            if d["transaction_type"] not in TYPES:
                errors["transaction_type"] = ["Choose Paybill or Till."]
            else:
                conf["transaction_type"] = d["transaction_type"]
        for key in ("account_name", "initiator_name"):
            if key in d:
                conf[key] = str(d.get(key) or "").strip()[:100]
        if "callback_base_url" in d:
            url = str(d.get("callback_base_url") or "").strip().rstrip("/")
            if url == settings.PUBLIC_SITE_URL.rstrip("/"):
                url = ""  # the site's own address is the default; don't pin it
            if url and not re.fullmatch(r"https?://[\w.-]+(:\d+)?", url):
                errors["callback_base_url"] = ["Use your site's address, e.g. https://netpilot.co.ke"]
            else:
                conf["callback_base_url"] = url
        effective = (conf.get("callback_base_url") or settings.MPESA["CALLBACK_BASE_URL"] or settings.PUBLIC_SITE_URL)
        if mode in ("sandbox", "live") and not str(effective).startswith("https://"):
            errors["callback_base_url"] = ["Safaricom only sends confirmations to an https address, e.g. https://netpilot.co.ke"]
        for f in SECRET_FIELDS:  # blank means "keep the saved value"
            v = str(d.get(f) or "").strip()
            if v:
                sec[f] = v
                changed.append(f)
        if not sec.get("callback_token") and not settings.MPESA["CALLBACK_TOKEN"]:
            sec["callback_token"] = pysecrets.token_urlsafe(32)
        cfg.config, cfg.secrets = conf, sec  # not saved unless everything checks out
        missing = _missing(cfg, mode) if mode in MODES else []
        if missing:
            errors["mode"] = [f"To use {mode} mode, fill in: {', '.join(m.replace('_', ' ') for m in missing)}."]
        if errors:
            raise ValidationError(errors)
        if mode != cfg.mode:
            changed.append("mode")
        cfg.mode = mode
        cfg.status = "ok" if mode == "demo" else ("unconfigured" if missing else cfg.status)
        if any(f in changed for f in ("consumer_key", "consumer_secret", "paybill_number", "mode")):
            cfg.status, cfg.last_error = ("ok" if mode == "demo" else "unconfigured"), ""
            conf.pop("c2b_registered_at", None)
            cfg.config = conf
        cfg.save()
        cache.delete_many([f"mpesa-token:{m}:{sec.get('consumer_key', '')[:6]}" for m in MODES])
        audit("payments.mpesa_settings_updated", category="finance", target=cfg,
              changes={k: ("updated" if k in SECRET_FIELDS else str(conf.get("shortcode") if k == "paybill_number" else mode))
                       for k in changed})
        return response.Response(describe(cfg))


class MpesaSettingsTestView(views.APIView):
    """Check the credentials with Safaricom (fetch an access token), or register the Paybill confirmation URLs."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, action):
        if not request.user.has_code("payments.manage"):
            raise PermissionDenied("You don't have access to M-Pesa settings.")
        from .mpesa import DarajaClient

        cfg = mpesa_config(create=True)
        client = DarajaClient.from_settings()
        try:
            if action == "test":
                if client.is_demo:
                    result = {"ok": True, "message": "Demo mode: no real money moves. Payments are simulated."}
                else:
                    cache.delete(f"mpesa-token:{client.mode}:{client.consumer_key[:6]}")
                    client.access_token()
                    result = {"ok": True, "message": f"Connected to Safaricom ({client.mode}). Your keys work."}
            elif action == "register-urls":
                client.register_c2b_urls()
                conf = dict(cfg.config)
                conf["c2b_registered_at"] = timezone.now().isoformat()
                cfg.config = conf
                result = {"ok": True, "message": "Simulated in demo mode." if client.is_demo else
                          "Safaricom will now send every Paybill payment to NetPilot."}
            else:
                raise ValidationError({"action": ["Unknown action."]})
        except IntegrationError as e:
            cfg.status, cfg.last_error, cfg.last_error_at = "error", str(e)[:500], timezone.now()
            cfg.save(update_fields=["status", "last_error", "last_error_at", "updated_at"])
            return response.Response({"ok": False, "message": str(e)}, status=400)
        cfg.status, cfg.last_error, cfg.last_success_at = "ok", "", timezone.now()
        cfg.save()
        audit(f"payments.mpesa_{action}", category="finance", target=cfg)
        return response.Response({**result, "settings": describe(cfg)})
