import hmac
import logging

from rest_framework import permissions, response, views
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.audit import audit
from apps.core.exceptions import IntegrationError

from . import telegram as tg
from .models import NotificationPreference

logger = logging.getLogger("netpilot.notifications")


class WebhookView(views.APIView):
    """Messages people send to the bot. Telegram signs each call with the secret NetPilot gave it."""

    authentication_classes = []
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        sent = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not hmac.compare_digest(sent, tg.webhook_secret()):
            return response.Response(status=403)
        try:
            tg.handle_update(request.data)
        except Exception:  # noqa: BLE001 — never make Telegram retry forever
            logger.exception("telegram update failed")
        return response.Response({"ok": True})


class SettingsView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]

    def _need(self, request, code):
        if not request.user.has_code(code):
            raise PermissionDenied("You don't have access to Telegram settings.")

    def _state(self):
        conf, cfg = tg.resolve(), tg.get_config()
        tok = conf["bot_token"]
        return {"mode": conf["mode"], "bot_username": conf["bot_username"], "status": cfg.status if cfg else "unconfigured",
                "last_error": cfg.last_error if cfg else "", "token": {"set": bool(tok), "hint": f"••••{tok[-4:]}" if tok else ""},
                "webhook_url": tg.webhook_url(),
                "connected_people": NotificationPreference.objects.exclude(telegram_chat_id="").count()}

    def get(self, request):
        self._need(request, "integrations.view")
        return response.Response(self._state())

    def put(self, request):
        """Save the bot token (checked with Telegram) and/or the mode. Live mode points the bot at NetPilot."""
        self._need(request, "integrations.manage")
        d, cfg = request.data, tg.get_config(create=True)
        conf, sec = dict(cfg.config or {}), dict(cfg.secrets or {})
        token = (d.get("bot_token") or "").strip()
        if token:
            if ":" not in token or len(token) < 30:
                raise ValidationError({"bot_token": "That doesn't look like a bot token (it looks like 123456789:AAE...). "
                                                    "Copy it from @BotFather."})
            try:
                conf["bot_username"] = tg.check_bot(token)
            except (IntegrationError, Exception) as exc:  # noqa: BLE001
                raise ValidationError({"bot_token": f"Telegram didn't accept this token: {str(exc)[:150]}"})
            sec["bot_token"] = token
        mode = d.get("mode")
        if mode:
            if mode not in ("disabled", "demo", "live"):
                raise ValidationError({"mode": "Choose demo, live or disabled."})
            cfg.mode = mode
        cfg.config, cfg.secrets = conf, sec
        if cfg.mode == "live":
            if not sec.get("bot_token"):
                raise ValidationError({"bot_token": "Save the bot token first."})
            try:
                tg.set_webhook(sec["bot_token"])
                cfg.status, cfg.last_error = "healthy", ""
            except Exception as exc:  # noqa: BLE001
                cfg.status, cfg.last_error = "degraded", str(exc)[:255]
        elif cfg.status == "unconfigured" and sec.get("bot_token"):
            cfg.status = "degraded"
        cfg.save()
        audit("telegram.settings_changed", actor=request.user, target=cfg,
              metadata={"mode": cfg.mode, "token_changed": bool(token)})
        return response.Response(self._state())


class LinkView(views.APIView):
    """A person's connect link: their own (portal), or a customer's (staff, ?customer=<id>)."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        user = request.user
        cid = request.query_params.get("customer")
        if cid:
            if not (user.has_code("customers.view") or user.has_code("customers.manage")):
                raise PermissionDenied()
            from apps.customers.models import Customer

            c = Customer.objects.select_related("user").filter(pk=cid).first()
            if not c:
                raise ValidationError("Customer not found.")
            user = c.user
        conf = tg.resolve()
        return response.Response({"link": tg.connect_link(user), "connected": bool(tg.chat_id_for(user)),
                                  "bot_username": conf["bot_username"], "mode": conf["mode"],
                                  "ready": bool(conf["bot_username"])})

    def delete(self, request):
        NotificationPreference.objects.filter(user=request.user).update(telegram_chat_id="")
        return response.Response({"connected": False})
