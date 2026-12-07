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
from zoneinfo import ZoneInfo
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
                 transaction_type="CustomerPayBillOnline", initiator_name="", security_credential="", store_number=""):
        self.mode = mode
        self.consumer_key, self.consumer_secret = consumer_key, consumer_secret
        self.shortcode, self.passkey = shortcode, passkey
        self.callback_base = (callback_base or getattr(settings, "PUBLIC_SITE_URL", "") or "").rstrip("/")
        self.callback_token = callback_token
        self.transaction_type = transaction_type
        self.initiator_name, self.security_credential = initiator_name, security_credential
        # Buy Goods: the STK request is made by the store (head office) number and paid to the Till (PartyB).
        self.store_number = store_number or shortcode

    @classmethod
    def from_settings(cls, *, tenant=None, environment=None, cfg=None):
        """Client for the active environment (or the one a payment was made in), never mixing environments."""
        from .mpesa_config import ENVIRONMENTS, active_environment, get_config, resolve

        cfg = cfg if cfg is not None else get_config(tenant)
        mode = environment or active_environment(cfg)
        r = resolve(mode if mode in ENVIRONMENTS else "live", cfg)
        c = cls(mode, r["consumer_key"], r["consumer_secret"], r["shortcode"], r["passkey"], r["callback_base_url"],
                r["callback_token"], r["transaction_type"], r["initiator_name"], r["security_credential"],
                store_number=r["store_number"])
        c.settings = r
        return c

    @classmethod
    def for_payment(cls, pay):
        """The client for the environment this payment ran in (a sandbox payment is always checked in sandbox)."""
        tenant = pay.customer.tenant if pay.customer_id and pay.customer else None
        env = pay.environment or ("demo" if pay.is_demo else None)
        return cls.from_settings(tenant=tenant, environment=env)

    @property
    def is_demo(self):
        return self.mode == "demo"

    @property
    def base_url(self):
        if self.mode == "disabled":
            raise IntegrationError("M-Pesa payments are switched off in M-Pesa settings", kind="mpesa", retryable=False)
        if self.mode not in BASE_URLS:
            raise IntegrationError(f"M-Pesa mode '{self.mode}' cannot make API calls", kind="mpesa", retryable=False)
        return BASE_URLS[self.mode]

    @property
    def is_disabled(self):
        return self.mode == "disabled"

    def _require_config(self):
        missing = [k for k in ("consumer_key", "consumer_secret", "shortcode", "passkey", "callback_base", "callback_token")
                   if not getattr(self, k)]
        if missing:
            raise IntegrationError(f"M-Pesa not configured: missing {', '.join(missing)}", kind="mpesa", retryable=False)

    def _token_key(self):
        import hashlib

        return "mpesa-token:" + hashlib.sha256(f"{self.mode}:{self.consumer_key}:{self.consumer_secret}".encode()).hexdigest()[:32]

    def access_token(self, fresh=False):
        key = self._token_key()  # rotating the key or secret always gets a new token
        token = None if fresh else cache.get(key)
        if token:
            return token
        self._require_config()
        try:
            resp = requests.get(f"{self.base_url}/oauth/v1/generate?grant_type=client_credentials",
                                auth=(self.consumer_key, self.consumer_secret), timeout=15)
        except requests.RequestException as exc:
            raise IntegrationError(f"Could not reach Safaricom ({type(exc).__name__})", kind="mpesa") from exc
        if resp.status_code in (400, 401, 403):
            raise IntegrationError(f"Safaricom rejected the consumer key/secret for {self.mode} ({resp.status_code}). "
                                   "Check you copied them from the right Daraja app and environment.", kind="mpesa",
                                   retryable=False)
        if resp.status_code != 200:
            raise IntegrationError(f"Daraja sign-in failed ({resp.status_code})", kind="mpesa")
        try:
            data = resp.json()
        except ValueError:
            raise IntegrationError("Daraja returned an unreadable sign-in response", kind="mpesa")
        self.token_expires_in = int(data.get("expires_in", 3599))
        token = data["access_token"]
        cache.set(key, token, int(data.get("expires_in", 3599)) - 60)
        return token

    def _post(self, path, payload, action):
        with logged_call("mpesa", action, mode=self.mode, request_summary={"path": path,
                                                                         "ref": payload.get("AccountReference", "")}) as rec:
            try:
                resp = requests.post(f"{self.base_url}{path}", json=payload, timeout=30,
                                     headers={"Authorization": f"Bearer {self.access_token()}"})
                if resp.status_code == 401:  # token expired/revoked: the request was not accepted, so one retry is safe
                    resp = requests.post(f"{self.base_url}{path}", json=payload, timeout=30,
                                         headers={"Authorization": f"Bearer {self.access_token(fresh=True)}"})
            except requests.Timeout as exc:
                # Safaricom may have accepted it; never resend automatically.
                raise IntegrationError("Safaricom did not answer in time", kind="mpesa", retryable=False,
                                       ambiguous=True) from exc
            except requests.RequestException as exc:
                raise IntegrationError(f"Could not reach Safaricom ({type(exc).__name__})", kind="mpesa") from exc
            try:
                data = resp.json()
            except ValueError:
                data = {"raw": resp.text[:500]}
            if not isinstance(data, dict) or "raw" in data:
                # A web page instead of an answer: Safaricom's gateway is blocking, busy or under maintenance.
                # Nothing was accepted, so the customer can safely try again.
                rec["response"] = {"status": resp.status_code, "non_json": True}
                raise IntegrationError("M-Pesa is not responding properly right now (Safaricom returned a web page "
                                       "instead of an answer). Please try again in a minute.", kind="mpesa")
            rec["response"] = {k: data.get(k) for k in ("ResponseCode", "ResponseDescription", "errorCode", "errorMessage",
                                                        "ResultCode", "ResultDesc") if k in data}
            if resp.status_code >= 400 or data.get("errorCode"):
                msg = data.get("errorMessage")
                if not msg and resp.status_code == 429:
                    msg = "Safaricom asked NetPilot to slow down (too many checks); trying again shortly"
                if not msg and resp.status_code >= 500:
                    msg = "Safaricom hasn't finished with this request yet; NetPilot checks again automatically"
                raise IntegrationError(msg or f"Safaricom refused the request (error {resp.status_code})", kind="mpesa")
            return data

    def _password(self, ts):
        return base64.b64encode(f"{self.store_number}{self.passkey}{ts}".encode()).decode()

    @staticmethod
    def _timestamp():
        from django.utils import timezone

        return timezone.localtime(timezone=ZoneInfo("Africa/Nairobi")).strftime("%Y%m%d%H%M%S")

    def callback_url(self, kind):
        return f"{self.callback_base}/api/v1/payments/pay/notify/{kind}/{self.callback_token}/"

    def stk_push(self, *, phone, amount: Decimal, reference, description):
        amount_int = int(Decimal(amount).quantize(Decimal("1")))
        if amount_int < 1:
            raise IntegrationError("Amount must be at least KES 1", kind="mpesa", retryable=False)
        if self.is_disabled:
            raise IntegrationError("M-Pesa payments are switched off at the moment. Please try again later or pay at "
                                   "the office.", kind="mpesa", retryable=False)
        if self.is_demo:
            demo_id = f"DEMO-{uuid.uuid4().hex[:20]}"
            with logged_call("mpesa", "stk_push", mode="demo", request_summary={"ref": reference}) as rec:
                rec["response"] = {"simulated": True}
            return {"MerchantRequestID": demo_id, "CheckoutRequestID": demo_id, "ResponseCode": "0",
                    "ResponseDescription": "Demo mode: no real STK prompt was sent", "CustomerMessage": "Demo mode",
                    "simulated": True}
        ts = self._timestamp()  # Daraja expects Kenyan time
        payload = {"BusinessShortCode": self.store_number, "Password": self._password(ts), "Timestamp": ts,
                   "TransactionType": self.transaction_type, "Amount": amount_int, "PartyA": phone,
                   "PartyB": self.shortcode, "PhoneNumber": phone, "CallBackURL": self.callback_url("stk"),
                   "AccountReference": reference[:12], "TransactionDesc": (description or "NetPilot")[:13]}
        return self._post("/mpesa/stkpush/v1/processrequest", payload, "stk_push")

    def stk_query(self, checkout_request_id):
        """Authoritative status check used to verify a payment before fulfilment."""
        if self.is_demo:
            return {"ResultCode": None, "simulated": True}
        ts = self._timestamp()
        return self._post("/mpesa/stkpushquery/v1/query", {"BusinessShortCode": self.store_number,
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
