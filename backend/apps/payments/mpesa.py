"""
Safaricom Daraja API client (M-Pesa Express / STK Push, STK query, C2B register, reversal).

Modes:
  live     https://api.safaricom.co.ke
  sandbox  https://sandbox.safaricom.co.ke   (Safaricom test credentials)
  demo     no network calls; returns simulated identifiers prefixed "DEMO-"

Credentials come only from environment variables or the encrypted IntegrationConfig.
"""
import base64
import uuid
from datetime import datetime
from decimal import Decimal

import requests
from django.conf import settings
from django.core.cache import cache

from apps.core.exceptions import IntegrationError
from apps.core.integrations import integration_mode, logged_call
from apps.core.models import IntegrationConfig

BASE_URLS = {"live": "https://api.safaricom.co.ke", "sandbox": "https://sandbox.safaricom.co.ke"}


class DarajaClient:
    def __init__(self, mode, consumer_key, consumer_secret, shortcode, passkey, callback_base, callback_token,
                 transaction_type="CustomerPayBillOnline", initiator_name="", security_credential=""):
        self.mode = mode
        self.consumer_key, self.consumer_secret = consumer_key, consumer_secret
        self.shortcode, self.passkey = shortcode, passkey
        self.callback_base = (callback_base or "").rstrip("/")
        self.callback_token = callback_token
        self.transaction_type = transaction_type
        self.initiator_name, self.security_credential = initiator_name, security_credential

    @classmethod
    def from_settings(cls):
        mode = integration_mode("mpesa")
        cfg = IntegrationConfig.objects.filter(kind="mpesa").order_by("-updated_at").first()
        s = settings.MPESA
        if cfg:
            sec = cfg.secrets
            return cls(mode, sec.get("consumer_key") or s["CONSUMER_KEY"], sec.get("consumer_secret") or s["CONSUMER_SECRET"],
                       cfg.config.get("shortcode") or s["SHORTCODE"], sec.get("passkey") or s["PASSKEY"],
                       cfg.config.get("callback_base_url") or s["CALLBACK_BASE_URL"],
                       sec.get("callback_token") or s["CALLBACK_TOKEN"],
                       cfg.config.get("transaction_type") or s["TRANSACTION_TYPE"],
                       cfg.config.get("initiator_name", ""), sec.get("security_credential", ""))
        return cls(mode, s["CONSUMER_KEY"], s["CONSUMER_SECRET"], s["SHORTCODE"], s["PASSKEY"], s["CALLBACK_BASE_URL"],
                   s["CALLBACK_TOKEN"], s["TRANSACTION_TYPE"])

    @classmethod
    def from_config(cls, cfg):
        sec = cfg.secrets
        return cls(cfg.mode, sec.get("consumer_key", ""), sec.get("consumer_secret", ""), cfg.config.get("shortcode", ""),
                   sec.get("passkey", ""), cfg.config.get("callback_base_url", ""), sec.get("callback_token", ""))

    @property
    def is_demo(self):
        return self.mode == "demo"

    @property
    def base_url(self):
        if self.mode not in BASE_URLS:
            raise IntegrationError(f"M-Pesa mode '{self.mode}' cannot make API calls", kind="mpesa", retryable=False)
        return BASE_URLS[self.mode]

    def _require_config(self):
        missing = [k for k in ("consumer_key", "consumer_secret", "shortcode", "passkey", "callback_base", "callback_token")
                   if not getattr(self, k)]
        if missing:
            raise IntegrationError(f"M-Pesa not configured: missing {', '.join(missing)}", kind="mpesa", retryable=False)

    def access_token(self):
        key = f"mpesa-token:{self.mode}:{self.consumer_key[:6]}"
        token = cache.get(key)
        if token:
            return token
        self._require_config()
        resp = requests.get(f"{self.base_url}/oauth/v1/generate?grant_type=client_credentials",
                            auth=(self.consumer_key, self.consumer_secret), timeout=15)
        if resp.status_code != 200:
            raise IntegrationError(f"Daraja auth failed ({resp.status_code})", kind="mpesa")
        data = resp.json()
        token = data["access_token"]
        cache.set(key, token, int(data.get("expires_in", 3599)) - 60)
        return token

    def _post(self, path, payload, action):
        with logged_call("mpesa", action, mode=self.mode, request_summary={"path": path,
                                                                         "ref": payload.get("AccountReference", "")}) as rec:
            resp = requests.post(f"{self.base_url}{path}", json=payload, timeout=30,
                                 headers={"Authorization": f"Bearer {self.access_token()}"})
            try:
                data = resp.json()
            except ValueError:
                data = {"raw": resp.text[:500]}
            rec["response"] = {k: data.get(k) for k in ("ResponseCode", "ResponseDescription", "errorCode", "errorMessage",
                                                        "ResultCode", "ResultDesc") if k in data}
            if resp.status_code >= 400 or data.get("errorCode"):
                raise IntegrationError(data.get("errorMessage") or f"Daraja error {resp.status_code}", kind="mpesa")
            return data

    def _password(self, ts):
        return base64.b64encode(f"{self.shortcode}{self.passkey}{ts}".encode()).decode()

    def callback_url(self, kind):
        return f"{self.callback_base}/api/v1/payments/mpesa/callback/{kind}/{self.callback_token}/"

    def stk_push(self, *, phone, amount: Decimal, reference, description):
        amount_int = int(Decimal(amount).quantize(Decimal("1")))
        if amount_int < 1:
            raise IntegrationError("Amount must be at least KES 1", kind="mpesa", retryable=False)
        if self.is_demo:
            demo_id = f"DEMO-{uuid.uuid4().hex[:20]}"
            with logged_call("mpesa", "stk_push", mode="demo", request_summary={"ref": reference}) as rec:
                rec["response"] = {"simulated": True}
            return {"MerchantRequestID": demo_id, "CheckoutRequestID": demo_id, "ResponseCode": "0",
                    "ResponseDescription": "Demo mode: no real STK prompt was sent", "CustomerMessage": "Demo mode",
                    "simulated": True}
        ts = datetime.now().strftime("%Y%m%d%H%M%S")
        payload = {"BusinessShortCode": self.shortcode, "Password": self._password(ts), "Timestamp": ts,
                   "TransactionType": self.transaction_type, "Amount": amount_int, "PartyA": phone,
                   "PartyB": self.shortcode, "PhoneNumber": phone, "CallBackURL": self.callback_url("stk"),
                   "AccountReference": reference[:12], "TransactionDesc": description[:13]}
        return self._post("/mpesa/stkpush/v1/processrequest", payload, "stk_push")

    def stk_query(self, checkout_request_id):
        """Authoritative status check used to verify a payment before fulfilment."""
        if self.is_demo:
            return {"ResultCode": None, "simulated": True}
        ts = datetime.now().strftime("%Y%m%d%H%M%S")
        return self._post("/mpesa/stkpushquery/v1/query", {"BusinessShortCode": self.shortcode,
                                                           "Password": self._password(ts), "Timestamp": ts,
                                                           "CheckoutRequestID": checkout_request_id}, "stk_query")

    def register_c2b_urls(self):
        if self.is_demo:
            return {"simulated": True}
        return self._post("/mpesa/c2b/v1/registerurl", {"ShortCode": self.shortcode, "ResponseType": "Completed",
                                                        "ConfirmationURL": self.callback_url("c2b-confirmation"),
                                                        "ValidationURL": self.callback_url("c2b-validation")}, "c2b_register")

    def reversal(self, receipt, amount, remarks):
        if self.is_demo:
            return {"simulated": True, "ConversationID": f"DEMO-{uuid.uuid4().hex[:12]}"}
        if not (self.initiator_name and self.security_credential):
            raise IntegrationError("Reversals need initiator_name and security_credential in the M-Pesa integration settings",
                                   kind="mpesa", retryable=False)
        return self._post("/mpesa/reversal/v1/request", {
            "Initiator": self.initiator_name, "SecurityCredential": self.security_credential, "CommandID": "TransactionReversal",
            "TransactionID": receipt, "Amount": int(amount), "ReceiverParty": self.shortcode, "RecieverIdentifierType": "11",
            "ResultURL": self.callback_url("reversal"), "QueueTimeOutURL": self.callback_url("reversal"),
            "Remarks": remarks[:100], "Occasion": "Refund"}, "reversal")
