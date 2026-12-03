"""WhatsApp endpoints: Meta's webhook, the customer's link card, the staff inbox and the admin settings."""
import json
import logging
from datetime import timedelta

import requests
from django.db.models import Q
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import decorators, permissions, response, serializers, views, viewsets
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.audit import audit

from . import whatsapp_bot as bot
from .models import WhatsAppConversation, WhatsAppMessage
from .whatsapp_config import (CONFIG_FIELDS, GRAPH, SECRET_FIELDS, chat_link, get_config,
                              resolve, valid_signature, webhook_url)

logger = logging.getLogger("netpilot.whatsapp")
REPLY_WINDOW = timedelta(hours=24)


# --------------------------------------------------------------------------- Meta webhook
class WebhookView(views.APIView):
    """GET: Meta's verification handshake. POST: incoming messages and delivery receipts (signed by Meta)."""

    authentication_classes = []
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        q = request.query_params
        if q.get("hub.mode") == "subscribe" and q.get("hub.verify_token") == resolve()["verify_token"]:
            return HttpResponse(q.get("hub.challenge", ""), content_type="text/plain")
        logger.warning("WhatsApp webhook verification refused (wrong verify token)")
        return HttpResponse("Verification failed", status=403)

    def post(self, request):
        raw = request.body
        if not valid_signature(raw, request.headers.get("X-Hub-Signature-256", "")):
            logger.warning("WhatsApp webhook refused: missing or invalid signature (check the app secret)")
            if resolve()["app_secret"]:
                audit("whatsapp.webhook_rejected", category="settings")
            return HttpResponse("Invalid signature", status=403)
        try:
            payload = json.loads(raw or b"{}")
        except ValueError:
            return HttpResponse("Bad JSON", status=400)
        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value", {}) or {}
                names = {c.get("wa_id"): (c.get("profile") or {}).get("name", "") for c in value.get("contacts", [])}
                for m in value.get("messages", []):
                    text = _text_of(m)
                    try:
                        bot.receive(m.get("from", ""), text, wa_id=m.get("id", ""), profile_name=names.get(m.get("from"), ""))
                    except Exception:  # noqa: BLE001 — always 200, or Meta retries the whole batch
                        logger.exception("WhatsApp message %s not processed", m.get("id"))
                for s in value.get("statuses", []):
                    WhatsAppMessage.objects.filter(wa_id=s.get("id"), direction="out").update(status=s.get("status", "sent")[:15])
        return response.Response({"ok": True})


def _text_of(m):
    t = m.get("type")
    if t == "text":
        return (m.get("text") or {}).get("body", "")
    if t == "interactive":
        i = m.get("interactive") or {}
        r = i.get("button_reply") or i.get("list_reply") or {}
        return r.get("id") or r.get("title", "")
    if t == "button":
        return (m.get("button") or {}).get("text", "")
    return f"[{t or 'message'}]"  # photos, voice notes … are recorded; the bot asks for text


# --------------------------------------------------------------------------- customer: link my WhatsApp
class CustomerLinkView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]

    def _customer(self, request):
        c = getattr(request.user, "customer", None)
        if c is None:
            raise PermissionDenied("Only customer accounts can link WhatsApp.")
        return c

    def get(self, request):
        c = self._customer(request)
        conf = resolve()
        return response.Response({
            "available": bool(conf["business_number"]), "business_number": conf["business_number"],
            "demo": conf["mode"] == "demo", "chat_link": chat_link("menu"),
            "registered_phone": request.user.phone,
            "linked": [{"phone": x.phone, "since": x.created_at, "last_message_at": x.last_message_at}
                       for x in WhatsAppConversation.objects.filter(customer=c)],
        })

    def post(self, request):
        c = self._customer(request)
        lc = bot.new_link_code(c)
        return response.Response({"code": lc.code, "expires_at": lc.expires_at, "chat_link": chat_link(f"LINK {lc.code}")})

    def delete(self, request):
        c = self._customer(request)
        phone = bot.normalize(request.data.get("phone") or request.query_params.get("phone", ""))
        n = WhatsAppConversation.objects.filter(customer=c, phone=phone).update(customer=None, state="menu")
        if not n:
            raise ValidationError({"phone": "That number isn't linked to your account."})
        audit("whatsapp.unlinked", target=c, actor=request.user, metadata={"phone": phone[-4:]})
        return response.Response(status=204)


# --------------------------------------------------------------------------- staff inbox
class MessageSerializer(serializers.ModelSerializer):
    author_name = serializers.SerializerMethodField()

    class Meta:
        model = WhatsAppMessage
        fields = ["id", "direction", "body", "is_bot", "status", "error", "author_name", "created_at"]

    def get_author_name(self, m):
        if m.direction == "in":
            return m.conversation.profile_name or "Customer"
        return "NetPilot bot" if m.is_bot else (m.author.get_full_name() or m.author.email if m.author else "Staff")


class ConversationSerializer(serializers.ModelSerializer):
    customer_name = serializers.SerializerMethodField()
    customer_account = serializers.CharField(source="customer.account_number", default="", read_only=True)
    assigned_name = serializers.SerializerMethodField()
    last_message = serializers.SerializerMethodField()
    can_reply = serializers.SerializerMethodField()
    ticket_number = serializers.CharField(source="ticket.number", default="", read_only=True)

    class Meta:
        model = WhatsAppConversation
        fields = ["id", "phone", "profile_name", "customer", "customer_name", "customer_account", "state",
                  "assigned_to", "assigned_name", "ticket", "ticket_number", "unread", "last_inbound_at",
                  "last_message_at", "last_message", "can_reply"]

    def get_customer_name(self, c):
        return c.customer.user.get_full_name() if c.customer else ""

    def get_assigned_name(self, c):
        return c.assigned_to.get_full_name() or c.assigned_to.email if c.assigned_to else ""

    def get_last_message(self, c):
        m = c.messages.order_by("-created_at").first()
        return m.body[:120] if m else ""

    def get_can_reply(self, c):
        return bool(c.last_inbound_at and timezone.now() - c.last_inbound_at < REPLY_WINDOW)


class ConversationViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = ConversationSerializer
    permission_classes = [permissions.IsAuthenticated]
    queryset = WhatsAppConversation.objects.none()

    def _need(self, code):
        if not self.request.user.has_code(code):
            raise PermissionDenied("You don't have access to WhatsApp conversations.")

    def get_queryset(self):
        self._need("support.view")
        qs = WhatsAppConversation.objects.select_related("customer__user", "assigned_to", "ticket")
        p = self.request.query_params
        if p.get("state"):
            qs = qs.filter(state=p["state"])
        if p.get("search"):
            s = p["search"].strip()
            qs = qs.filter(Q(phone__icontains=s) | Q(profile_name__icontains=s) | Q(customer__account_number__icontains=s)
                           | Q(customer__user__first_name__icontains=s) | Q(customer__user__last_name__icontains=s))
        if p.get("mine"):
            qs = qs.filter(assigned_to=self.request.user)
        # People waiting for a person first, then most recent.
        from django.db.models import Case, IntegerField, Value, When

        return qs.annotate(_w=Case(When(state="handover", then=Value(0)), default=Value(1), output_field=IntegerField())
                           ).order_by("_w", "-last_message_at")

    @decorators.action(detail=True, methods=["get"])
    def messages(self, request, pk=None):
        conv = self.get_object()
        if conv.unread:
            conv.unread = 0
            conv.save(update_fields=["unread"])
        msgs = conv.messages.select_related("author", "conversation").order_by("-created_at")[:200]
        return response.Response(MessageSerializer(list(reversed(msgs)), many=True).data)

    @decorators.action(detail=True, methods=["post"])
    def reply(self, request, pk=None):
        self._need("support.manage")
        conv = self.get_object()
        body = (request.data.get("body") or "").strip()
        if not body:
            raise ValidationError({"body": "Type a message."})
        if not ConversationSerializer().get_can_reply(conv):
            raise ValidationError("WhatsApp only allows free replies within 24 hours of the customer's last message. "
                                  "Ask them to message you, or call them.")
        if conv.state != "handover" or conv.assigned_to_id is None:
            conv.state, conv.assigned_to = "handover", conv.assigned_to or request.user
            conv.save(update_fields=["state", "assigned_to", "updated_at"])
        msg = bot.send(conv, body, author=request.user, is_bot=False)
        if conv.ticket_id and conv.ticket.first_response_at is None:
            conv.ticket.first_response_at = timezone.now()
            conv.ticket.save(update_fields=["first_response_at"])
        if msg.status == "failed":
            raise ValidationError(f"WhatsApp didn't accept the message: {msg.error}")
        return response.Response(MessageSerializer(msg).data)

    @decorators.action(detail=True, methods=["post"])
    def take(self, request, pk=None):
        self._need("support.manage")
        conv = self.get_object()
        conv.state, conv.assigned_to = "handover", request.user
        conv.save(update_fields=["state", "assigned_to", "updated_at"])
        return response.Response(ConversationSerializer(conv).data)

    @decorators.action(detail=True, methods=["post"])
    def return_to_bot(self, request, pk=None):
        self._need("support.manage")
        conv = self.get_object()
        conv.state, conv.assigned_to, conv.unread = "menu", None, 0
        conv.save(update_fields=["state", "assigned_to", "unread", "updated_at"])
        if ConversationSerializer().get_can_reply(conv):
            bot.send(conv, "Thanks for chatting with us 🙏 " + (bot.menu_text(conv) if conv.customer else bot.unlinked_text()))
        return response.Response(ConversationSerializer(conv).data)


# --------------------------------------------------------------------------- admin settings + simulator
class SettingsView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]

    def _need(self, request, code):
        if not request.user.has_code(code):
            raise PermissionDenied("You don't have access to WhatsApp settings.")

    def _state(self):
        cfg = get_config()
        conf, sec = resolve(), ((cfg.secrets if cfg else {}) or {})
        saved_conf = (cfg.config if cfg else {}) or {}
        return {
            "mode": conf["mode"], "status": cfg.status if cfg else "unconfigured",
            "last_error": cfg.last_error if cfg else "",
            "phone_number_id": conf["phone_number_id"], "business_number": conf["business_number"],
            "verify_token": conf["verify_token"], "verify_token_custom": bool(saved_conf.get("verify_token")),
            "webhook_url": webhook_url(),
            "secrets": {f: {"set": bool(conf[f]), "hint": (f"••••{conf[f][-4:]}" if conf[f] else ""),
                            "source": "saved" if sec.get(f) else ("server" if conf[f] else "")} for f in SECRET_FIELDS},
            "stats": {"conversations": WhatsAppConversation.objects.count(),
                      "waiting": WhatsAppConversation.objects.filter(state="handover").count(),
                      "linked": WhatsAppConversation.objects.filter(customer__isnull=False).count()},
        }

    def get(self, request):
        self._need(request, "integrations.view")
        return response.Response(self._state())

    def put(self, request):
        self._need(request, "integrations.manage")
        d = request.data
        cfg = get_config(create=True)
        if d.get("mode"):
            if d["mode"] not in ("disabled", "demo", "sandbox", "live"):
                raise ValidationError({"mode": "Choose demo, sandbox, live or disabled."})
            cfg.mode = d["mode"]
        conf, sec = dict(cfg.config or {}), dict(cfg.secrets or {})
        for f in CONFIG_FIELDS:
            if f in d:
                v = "".join(ch for ch in str(d[f]) if ch.isdigit()) if f in ("phone_number_id", "business_number") else str(d[f]).strip()
                conf[f] = v
        for f in SECRET_FIELDS:
            v = (d.get(f) or "").strip()
            if v:
                sec[f] = v
        cfg.config, cfg.secrets = conf, sec
        if cfg.status == "unconfigured":
            cfg.status = "degraded"
        cfg.save()
        audit("whatsapp.settings_changed", actor=request.user, target=cfg,
              metadata={"mode": cfg.mode, "changed": sorted(k for k in d if k in CONFIG_FIELDS + SECRET_FIELDS + ("mode",))})
        return response.Response(self._state())

    def post(self, request):
        """Check the credentials against Meta (reads the phone number's details; sends nothing)."""
        self._need(request, "integrations.manage")
        conf, cfg = resolve(), get_config(create=True)
        if conf["mode"] == "demo":
            return response.Response({"ok": True, "detail": "Demo mode: messages are simulated and nothing is sent. "
                                                            "Switch to live once your Meta details are saved."})
        if not (conf["phone_number_id"] and conf["access_token"]):
            raise ValidationError("Save the phone number ID and access token first.")
        try:
            r = requests.get(f"{GRAPH}/{conf['phone_number_id']}", timeout=15,
                             params={"fields": "display_phone_number,verified_name,quality_rating"},
                             headers={"Authorization": f"Bearer {conf['access_token']}"})
            data = r.json() if r.content else {}
        except requests.RequestException as exc:
            raise ValidationError(f"Couldn't reach Meta: {exc}")
        if r.status_code >= 400:
            cfg.status, cfg.last_error, cfg.last_error_at = "error", str(data.get("error", {}).get("message", r.status_code))[:500], timezone.now()
            cfg.save()
            logger.warning("WhatsApp test failed: %s", cfg.last_error)
            raise ValidationError(f"Meta refused the details: {cfg.last_error}")
        cfg.status, cfg.last_error, cfg.last_success_at = "ok", "", timezone.now()
        cfg.save()
        warn = "" if conf["app_secret"] else " Add the app secret too — without it incoming messages are refused."
        return response.Response({"ok": True, "detail": f"Connected to {data.get('verified_name', 'your business')} "
                                                        f"({data.get('display_phone_number', '')}).{warn}"})


class SimulateView(views.APIView):
    """Try the bot as if a message came from a WhatsApp number. Replies are recorded, never sent."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        if not request.user.has_code("integrations.manage"):
            raise PermissionDenied("You don't have access to the WhatsApp simulator.")
        phone, text = request.data.get("phone", ""), (request.data.get("text") or "").strip()
        if not phone or not text:
            raise ValidationError("Enter a phone number and a message.")
        start = timezone.now()
        conv = bot.receive(phone, text, simulate=True)
        replies = conv.messages.filter(direction="out", created_at__gte=start).order_by("created_at")
        return response.Response({"conversation": conv.id, "state": conv.state,
                                  "customer": conv.customer.account_number if conv.customer else "",
                                  "replies": [m.body for m in replies]})
