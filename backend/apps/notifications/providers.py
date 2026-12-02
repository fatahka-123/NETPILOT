"""Outbound channel providers. In demo mode nothing leaves the system and deliveries are marked 'simulated'."""
import logging

import requests
from django.conf import settings
from django.core.mail import send_mail

from apps.core.exceptions import IntegrationError
from apps.core.integrations import integration_mode, logged_call

logger = logging.getLogger("netpilot.notifications")


def send_sms(to, text):
    mode = integration_mode("sms")
    if mode == "demo":
        return {"status": "simulated"}
    if mode == "disabled":
        raise IntegrationError("SMS disabled", kind="sms", retryable=False)
    conf = settings.SMS
    if not (conf["USERNAME"] and conf["API_KEY"]):
        raise IntegrationError("SMS gateway credentials not configured", kind="sms", retryable=False)
    base = "https://api.sandbox.africastalking.com" if mode == "sandbox" else "https://api.africastalking.com"
    with logged_call("sms", "send", mode=mode, request_summary={"to": to[-4:]}) as rec:
        resp = requests.post(f"{base}/version1/messaging", timeout=20,
                             headers={"apiKey": conf["API_KEY"], "Accept": "application/json"},
                             data={"username": conf["USERNAME"], "to": f"+{to.lstrip('+')}", "message": text,
                                   **({"from": conf["SENDER_ID"]} if conf["SENDER_ID"] and mode == "live" else {})})
        data = resp.json() if resp.content else {}
        recips = data.get("SMSMessageData", {}).get("Recipients", [])
        rec["response"] = {"status": resp.status_code, "recipients": len(recips)}
        if resp.status_code >= 400 or not recips or recips[0].get("statusCode") not in (100, 101, 102):
            raise IntegrationError(f"SMS rejected: {data}", kind="sms")
        return {"status": "sent", "id": recips[0].get("messageId", "")}


def sms_balance(cfg):
    if cfg.mode == "demo":
        return "demo"
    conf = settings.SMS
    base = "https://api.sandbox.africastalking.com" if cfg.mode == "sandbox" else "https://api.africastalking.com"
    resp = requests.get(f"{base}/version1/user", params={"username": conf["USERNAME"]},
                        headers={"apiKey": conf["API_KEY"], "Accept": "application/json"}, timeout=15)
    resp.raise_for_status()
    return resp.json().get("UserData", {}).get("balance")


def send_whatsapp(to, text, template_name="", simulate=False):
    from .whatsapp_config import GRAPH, resolve

    conf = resolve()
    mode = conf["mode"]
    if mode == "demo" or simulate:
        return {"status": "simulated"}
    if mode == "disabled":
        raise IntegrationError("WhatsApp disabled", kind="whatsapp", retryable=False)
    if not (conf["phone_number_id"] and conf["access_token"]):
        raise IntegrationError("WhatsApp Business credentials not configured", kind="whatsapp", retryable=False)
    # Business-initiated messages outside the 24h window must use an approved template.
    body = ({"type": "template", "template": {"name": template_name, "language": {"code": "en"},
                                               "components": [{"type": "body", "parameters": [{"type": "text", "text": text[:1000]}]}]}}
            if template_name else {"type": "text", "text": {"body": text[:4096], "preview_url": False}})
    with logged_call("whatsapp", "send", mode=mode, request_summary={"to": to[-4:]}) as rec:
        resp = requests.post(f"{GRAPH}/{conf['phone_number_id']}/messages", timeout=20,
                             headers={"Authorization": f"Bearer {conf['access_token']}"},
                             json={"messaging_product": "whatsapp", "to": to.lstrip("+"), **body})
        data = resp.json() if resp.content else {}
        rec["response"] = {"status": resp.status_code}
        if resp.status_code >= 400:
            raise IntegrationError(f"WhatsApp error: {data.get('error', {}).get('message')}", kind="whatsapp")
        return {"status": "sent", "id": data.get("messages", [{}])[0].get("id", "")}


def send_email(to, subject, text):
    send_mail(subject, text, settings.DEFAULT_FROM_EMAIL, [to], fail_silently=False)
    return {"status": "sent"}


def send_push(user, title, body):
    """Web push requires VAPID keys + pywebpush; without them the in-app notification is the delivery."""
    vapid = getattr(settings, "WEBPUSH_VAPID_PRIVATE_KEY", "")
    if not vapid:
        return {"status": "skipped", "error": "Web push not configured (VAPID keys missing)"}
    try:
        from pywebpush import webpush
    except ImportError:
        return {"status": "skipped", "error": "pywebpush not installed"}
    import json

    sent = 0
    for sub in user.push_subscriptions.all():
        webpush(subscription_info={"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
                data=json.dumps({"title": title, "body": body}), vapid_private_key=vapid,
                vapid_claims={"sub": f"mailto:{settings.DEFAULT_FROM_EMAIL}"})
        sent += 1
    return {"status": "sent" if sent else "skipped"}
