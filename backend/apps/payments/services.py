"""
Payment orchestration.

Golden rule: a service is fulfilled ONLY when a payment is verified —
  * a callback that arrived on our secret callback URL, matches a pending payment by
    CheckoutRequestID, has ResultCode 0, and whose amount equals what we requested; and
  * in live/sandbox mode, confirmed again with Daraja's STK query API.
Screenshots, SMS forwards or customer claims never activate anything.
Fulfilment is idempotent: duplicate callbacks are recorded and ignored.
"""
import logging
import secrets
from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.validators import normalize_ke_phone, validate_ke_phone
from apps.core.audit import audit
from apps.core.consumers import broadcast
from apps.core.exceptions import IntegrationError

from .models import Invoice, Payment, PaymentCallback, Receipt, Refund
from .mpesa import DarajaClient

logger = logging.getLogger("netpilot.payments")


def new_reference(prefix="NP"):
    return f"{prefix}{timezone.now():%y%m%d}{secrets.token_hex(3).upper()}"


@transaction.atomic
def _in_flight(customer, purpose, subscription, invoice, amount):
    """A payment for the same purpose/target/amount whose prompt may still be open (within the payment timeout)."""
    from .mpesa_config import resolve

    window = timedelta(minutes=resolve("live")["timeout_minutes"] + 2)
    qs = Payment.objects.filter(customer=customer, purpose=purpose, amount=amount, status__in=["processing", "pending"],
                                created_at__gte=timezone.now() - window)
    if subscription is not None:
        qs = qs.filter(subscription=subscription)
    if invoice is not None:
        qs = qs.filter(invoice=invoice)
    return qs.order_by("-created_at").first()


def initiate_payment(*, customer=None, purpose, amount=None, product=None, subscription=None, phone, promo_code="",
                     invoice=None, hotspot_purchase=None, market_order=None, initiated_by=None, idempotency_key=None,
                     description=None, tenant=None):
    """Create a Payment and send an STK Push. Returns the Payment (status=processing on success)."""
    from django.core.exceptions import ValidationError as DjangoValidationError

    try:
        validate_ke_phone(phone)
    except DjangoValidationError:
        raise ValidationError({"phone": "Enter a valid Safaricom number, e.g. 0712345678."})
    phone = normalize_ke_phone(phone)
    from apps.core.live import real_money_required

    if real_money_required():
        from .mpesa_config import active_environment

        env = active_environment()
        if env != "live":
            # Live system but M-Pesa isn't on live keys: never send a demo/sandbox prompt that could "pay" for free.
            audit("payment.blocked_not_live", category="payment", metadata={"environment": env, "purpose": purpose})
            raise ValidationError("Payments are temporarily unavailable. Please try again shortly or contact support.")
    if idempotency_key:
        existing = Payment.objects.filter(idempotency_key=idempotency_key).first()
        if existing and existing.customer_id == getattr(customer, "pk", None):
            return existing
        if existing:
            idempotency_key = None  # someone else's key: never hand back their payment; this one gets its own key
    gross, discount, extra_days = amount, Decimal(0), 0
    if product is not None and amount is None:
        from apps.catalog.services import price_quote

        q = price_quote(product, customer, promo_code)
        gross, discount, amount, extra_days = q["base_price"], q["discount"], q["total"], q["extra_days"]
    amount = Decimal(amount)
    if amount <= 0:
        raise ValidationError("Amount must be greater than zero.")
    with transaction.atomic():
        if customer is not None:
            # One payment at a time per customer: serialises double taps and parallel tabs.
            from apps.customers.models import Customer

            Customer.objects.select_for_update().filter(pk=customer.pk).first()
            in_flight = _in_flight(customer, purpose, subscription, invoice, amount)
            if in_flight:
                # A prompt for the same thing is still waiting for the PIN: follow it, never send a second one.
                in_flight.reused = True
                return in_flight
        pay = Payment.objects.create(
            customer=customer, purpose=purpose, product=product, subscription=subscription, invoice=invoice,
            hotspot_purchase=hotspot_purchase, market_order=market_order, amount=amount, gross_amount=gross,
            discount_amount=discount, promo_code=promo_code or "", extra_days=extra_days, phone=phone,
            reference=new_reference(), initiated_by=initiated_by if getattr(initiated_by, "pk", None) else None,
            idempotency_key=idempotency_key or secrets.token_hex(16), method="mpesa_stk")
    client = DarajaClient.from_settings(tenant=tenant if tenant is not None else getattr(customer, "tenant", None))
    pay.environment = client.mode if client.mode in ("demo", "sandbox", "live") else ""
    conf = getattr(client, "settings", {}) or {}
    # What the customer sees on the prompt and statement: their account number (default) or our payment reference.
    account_ref = customer.account_number if (customer and conf.get("account_reference", "account_number") ==
                                              "account_number") else pay.reference
    try:
        resp = client.stk_push(phone=phone, amount=amount, reference=account_ref,
                               description=description or conf.get("transaction_description") or "NetPilot")
    except IntegrationError as exc:
        if getattr(exc, "ambiguous", False):
            # No answer from Safaricom: the prompt may still have gone out. Never resend; wait for M-Pesa to confirm.
            pay.status, pay.fulfilment_error = "processing", "unconfirmed_request"
            pay.result_description = "Safaricom didn't answer in time. If a prompt appears, complete it — it will be recorded."
            pay.save()
            audit("payment.stk_unconfirmed", category="payment", target=pay, metadata={"error": str(exc)})
            return pay
        pay.status, pay.result_description = "failed", str(exc)[:255]
        pay.save()
        logger.warning("STK push %s (%s) refused: %s", pay.reference, pay.environment or client.mode, exc)
        audit("payment.stk_failed", category="payment", target=pay, metadata={"error": str(exc)})
        return pay
    pay.merchant_request_id = resp.get("MerchantRequestID", "")
    pay.checkout_request_id = resp.get("CheckoutRequestID")
    pay.status = "processing"
    pay.is_demo = bool(resp.get("simulated"))
    if pay.is_demo:
        pay.environment = "demo"
    logger.info("STK push %s sent (%s): checkout %s, %s", pay.reference, pay.environment,
                resp.get("CheckoutRequestID"), resp.get("ResponseDescription") or resp.get("CustomerMessage") or "")
    pay.result_description = resp.get("CustomerMessage") or resp.get("ResponseDescription", "")
    pay.save()
    audit("payment.initiated", category="payment", target=pay, metadata={"amount": str(amount), "purpose": purpose,
                                                                        "demo": pay.is_demo})
    return pay


def _items(callback_metadata):
    return {i.get("Name"): i.get("Value") for i in (callback_metadata or {}).get("Item", [])}


def _payload_hash(payload):
    import hashlib
    import json

    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def _mpesa_time(value):
    """M-Pesa TransactionDate (YYYYMMDDHHMMSS, Kenyan time) → aware datetime."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    try:
        return datetime.strptime(str(value), "%Y%m%d%H%M%S").replace(tzinfo=ZoneInfo("Africa/Nairobi"))
    except (TypeError, ValueError):
        return None


def _match_unconfirmed(checkout_id, items):
    """A prompt whose request timed out on our side has no CheckoutRequestID. Match its confirmation by phone and amount
    within the last 30 minutes — only when exactly one such payment exists, never by guessing."""
    from apps.accounts.validators import normalize_ke_phone

    raw = str(items.get("PhoneNumber", "")).strip()
    amount = items.get("Amount")
    if not raw or amount is None:
        return None
    qs = Payment.objects.select_for_update().filter(
        status="processing", fulfilment_error="unconfirmed_request", checkout_request_id__isnull=True,
        amount=Decimal(str(amount)), created_at__gte=timezone.now() - timedelta(minutes=30))
    if "*" in raw:
        # Since 2026 Safaricom hides part of the number (e.g. 0722000***): match on the digits it does show.
        visible = raw.split("*")[0]
        if len(visible) < 6:
            return None
        prefix = "254" + visible[1:] if visible.startswith("0") else visible
        cands = list(qs.filter(phone__startswith=prefix))
    else:
        phone = normalize_ke_phone(raw)
        if not phone:
            return None
        cands = list(qs.filter(phone=phone))
    if len(cands) != 1:
        return None
    pay = cands[0]
    pay.checkout_request_id, pay.fulfilment_error = checkout_id, ""
    return pay


def process_stk_callback(payload, *, source_ip=None, token_valid=False, ip_allowed=True, kind="stk", config=None):
    """Handle Daraja STK callback. Returns (http_ok: bool, message).

    Order of checks: callback URL token (identifies the issuing configuration) → source IP → replay → structure →
    matching payment (CheckoutRequestID, then MerchantRequestID) → tenant → result → amount → independent STK query
    against the same environment → completion (atomic, unique receipt) → fulfilment once."""
    digest = _payload_hash(payload)
    cb = PaymentCallback.objects.create(kind=kind, payload=payload, source_ip=source_ip, token_valid=token_valid,
                                        ip_allowed=ip_allowed, payload_hash=digest)
    if not token_valid or not ip_allowed:
        cb.processing_error = "Rejected: invalid callback token or source IP"
        cb.save()
        logger.warning("Rejected M-Pesa callback from %s (token_valid=%s ip_allowed=%s)", source_ip, token_valid, ip_allowed)
        return False, "rejected"
    prior = PaymentCallback.objects.filter(payload_hash=digest, processed=True).exclude(pk=cb.pk).first()
    if prior:
        cb.is_duplicate, cb.processed, cb.processing_error = True, True, "Replay of an already processed callback"
        cb.payment_id = prior.payment_id
        cb.save()
        return True, "duplicate"
    try:
        body = payload["Body"]["stkCallback"]
        checkout_id = body["CheckoutRequestID"]
        result_code = str(body["ResultCode"])
    except (KeyError, TypeError):
        cb.processing_error = "Malformed payload"
        cb.save()
        return True, "malformed"  # acknowledge so Safaricom doesn't retry garbage

    with transaction.atomic():
        pay = Payment.objects.select_for_update().filter(checkout_request_id=checkout_id).first()
        if not pay and result_code == "0":
            pay = _match_unconfirmed(checkout_id, _items(body.get("CallbackMetadata")))
            if pay:
                pay.merchant_request_id = str(body.get("MerchantRequestID", ""))[:64]
                pay.save(update_fields=["checkout_request_id", "fulfilment_error", "merchant_request_id"])
        cb.payment = pay
        if not pay:
            cb.processing_error = "No matching payment"
            cb.save()
            return True, "unknown"
        merchant = str(body.get("MerchantRequestID", ""))
        if pay.merchant_request_id and merchant and merchant != pay.merchant_request_id:
            cb.processing_error = "MerchantRequestID does not match the payment"
            cb.save()
            logger.warning("M-Pesa callback merchant id mismatch for %s", pay.reference)
            return True, "mismatch"
        if config is not None and config.pk and config.tenant_id and \
                (not pay.customer_id or pay.customer.tenant_id != config.tenant_id):
            cb.processing_error = "Callback URL belongs to a different ISP"
            cb.save()
            logger.warning("Cross-tenant M-Pesa callback refused for %s", pay.reference)
            return False, "rejected"
        if pay.status in ("completed", "refunded", "partially_refunded"):
            cb.is_duplicate = True
            cb.processed = True
            cb.save()
            return True, "duplicate"
        pay.result_code = result_code
        pay.result_description = (str(body.get("ResultDesc", "")) if result_code == "0"
                                  else failure_reason(result_code, str(body.get("ResultDesc", ""))))[:255]
        if result_code != "0":
            pay.status = {"1032": "cancelled", "1037": "timeout"}.get(result_code, "failed")
            pay.save()
            cb.processed = True
            cb.save()
            broadcast(f"user-{pay.customer.user_id}" if pay.customer else "payments", {"type": "payment", "id": pay.id, "status": pay.status})
            _notify_failure(pay)
            return True, pay.status
        items = _items(body.get("CallbackMetadata"))
        receipt = str(items.get("MpesaReceiptNumber", ""))
        if receipt and Payment.objects.filter(mpesa_receipt=receipt).exclude(pk=pay.pk).exists():
            # One M-Pesa receipt can only ever pay for one thing. A confirmation reusing a receipt already recorded on
            # another payment is a replay or a forgery: nothing is activated, and staff are told.
            cb.is_duplicate, cb.processed = True, True
            cb.processing_error = f"M-Pesa receipt {receipt} is already recorded on another payment"
            cb.save()
            _alert_review(pay, f"a confirmation reused M-Pesa receipt {receipt}, already recorded on another payment")
            audit("payment.receipt_reused", category="payment", target=pay, metadata={"receipt": receipt})
            return True, "duplicate_receipt"
        paid_amount = Decimal(str(items.get("Amount", "0")))
        pay.payer_phone = str(items.get("PhoneNumber", ""))[:15]
        pay.paid_at = _mpesa_time(items.get("TransactionDate"))
        if paid_amount != Decimal(pay.amount).quantize(Decimal("1")) and paid_amount != pay.amount:
            pay.status = "review"  # money moved but not the amount asked for: finance decides, nothing is activated
            pay.mpesa_receipt = receipt or None
            _alert_review(pay, f"paid KES {paid_amount}, expected KES {pay.amount}")
            pay.fulfilment_error = f"Amount mismatch: expected {pay.amount}, callback {paid_amount}"
            pay.save()
            cb.processing_error = pay.fulfilment_error
            cb.processed = True
            cb.save()
            audit("payment.amount_mismatch", category="payment", target=pay, metadata={"callback_amount": str(paid_amount)})
            return True, "amount_mismatch"
        # Second, independent verification against Daraja (skipped only in demo mode).
        if not pay.is_demo:
            try:
                q = DarajaClient.for_payment(pay).stk_query(checkout_id)
                if str(q.get("ResultCode")) != "0":
                    pay.status = "review"  # the callback and Safaricom's own record disagree: never activate on this
                    pay.fulfilment_error = f"STK query did not confirm payment: {q.get('ResultDesc')}"[:255]
                    _alert_review(pay, "Safaricom's records did not confirm the payment the callback reported")
                    pay.save()
                    cb.processing_error = pay.fulfilment_error
                    cb.save()
                    return True, "unverified"
                pay.verification_method = "callback+stk_query"
            except IntegrationError as exc:
                # Keep it pending-verification; reconciliation task retries the query.
                pay.status = "processing"
                pay.fulfilment_error = f"Verification pending: {exc}"
                pay.mpesa_receipt = receipt or None
                pay.save()
                cb.processing_error = pay.fulfilment_error
                cb.save()
                return True, "verification_pending"
        else:
            pay.verification_method = "demo_simulation"
        pay.mpesa_receipt = receipt or None
        pay.payer_name = str(items.get("FirstName", ""))[:120]
        pay.status = "completed"
        pay.verified_at = timezone.now()
        try:
            with transaction.atomic():
                pay.save()
        except IntegrityError:
            # Same M-Pesa receipt already recorded on another payment → duplicate/replay.
            cb.is_duplicate, cb.processing_error = True, "Duplicate receipt"
            cb.save()
            return True, "duplicate_receipt"
        cb.processed = True
        cb.save()
        audit("payment.verified", category="payment", target=pay, metadata={"receipt": receipt, "method": pay.verification_method})
        transaction.on_commit(lambda: fulfil_payment(pay.pk))
    return True, "completed"


def _alert_review(pay, reason):
    from apps.notifications.services import notify_staff

    ref = pay.reference
    transaction.on_commit(lambda: notify_staff("payments.manage", "payment_review", {"reference": ref, "reason": reason},
                                               channels=("in_app", "email")))

    def phone():  # a reused receipt or a wrong amount may be fraud: the owner's phone hears about it too
        try:
            from apps.core.alerts import notify_owner

            notify_owner(f"Payment needs checking: {ref}", reason[:300], priority="high", tags="warning")
        except Exception:  # noqa: BLE001
            logger.exception("owner phone alert for %s", ref)

    transaction.on_commit(phone)


def _whatsapp_update(pay):
    pid = pay.pk

    def run():
        try:
            from apps.notifications.whatsapp_bot import payment_update

            payment_update(Payment.objects.select_related("subscription__package").get(pk=pid))
        except Exception:  # noqa: BLE001 — a chat message must never affect the payment
            logger.exception("WhatsApp payment update failed for %s", pid)

    transaction.on_commit(run)


# Safaricom's result codes for a prompt that wasn't paid, in words a customer understands.
FAILURE_REASONS = {
    "1": "Not enough money in the M-Pesa account (or above the daily limit).",
    "2001": "Wrong M-Pesa PIN entered.",
    "1032": "The M-Pesa prompt was cancelled.",
    "1037": "The phone didn't answer the M-Pesa prompt (switched off, out of reach or not answered in time).",
    "1019": "The M-Pesa prompt expired before it was completed.",
    "1001": "Another M-Pesa payment was already in progress on this phone. Wait a moment and try again.",
    "1025": "M-Pesa couldn't send the prompt. Please try again.",
    "9999": "M-Pesa couldn't send the prompt. Please try again.",
    "17": "M-Pesa is busy. Please try again in a minute.",
    "26": "M-Pesa is busy. Please try again in a minute.",
}
FINAL_FAILURE_CODES = set(FAILURE_REASONS)

# A prompt lives about a minute on the phone. If M-Pesa still hasn't given a final answer well after that, stop
# making the customer wait: tell them nothing was taken and let them try again. The payment stays watched for
# 30 more minutes, so if Safaricom later says it was paid after all, it still completes (nobody loses money).
NO_ANSWER = "NOANSWER"
NO_ANSWER_AFTER = 150  # seconds
NO_ANSWER_TEXT = ("M-Pesa didn't confirm this payment. If no prompt appeared on your phone, or you didn't enter your PIN, "
                  "no money was taken — please try again.")


def give_up_waiting(pay, reason=NO_ANSWER_TEXT, notify=True):
    """End the wait on a prompt M-Pesa never answered (no money moved as far as we know; late answers still count)."""
    with transaction.atomic():
        locked = Payment.objects.select_for_update().get(pk=pay.pk)
        if locked.status not in ("processing", "pending"):
            pay.refresh_from_db()
            return pay.status
        locked.status, locked.result_code, locked.result_description = "timeout", NO_ANSWER, reason[:255]
        locked.save()
    pay.refresh_from_db()
    logger.info("STK push %s: no answer from M-Pesa, customer told to try again", pay.reference)
    broadcast(f"user-{pay.customer.user_id}" if pay.customer else "payments", {"type": "payment", "id": pay.id, "status": pay.status})
    if notify:
        _notify_failure(pay)
    return pay.status


def _waiting_on_no_answer(pay):
    return pay.status == "timeout" and pay.result_code == NO_ANSWER


def failure_reason(code, desc=""):
    return FAILURE_REASONS.get(str(code), desc or "M-Pesa didn't complete the payment.")[:255]


def _notify_failure(pay):
    _whatsapp_update(pay)
    if pay.hotspot_purchase_id:
        from apps.hotspot.services import sync_failed_purchases

        sync_failed_purchases(pay)
    if pay.customer:
        from apps.notifications.services import notify

        notify(pay.customer.user, "payment_failed", {"amount": pay.amount, "reason": pay.result_description})


@transaction.atomic
def fulfil_payment(payment_id):
    """Deliver what was paid for. Idempotent via fulfilled_at."""
    pay = Payment.objects.select_for_update(of=("self",)).select_related("customer__user", "subscription", "product").get(pk=payment_id)
    if pay.status != "completed" or pay.fulfilled_at:
        return pay
    from apps.core.live import real_money_required

    if real_money_required() and (pay.is_demo or pay.environment in ("demo", "sandbox")) and pay.method in ("mpesa_stk", "mpesa_c2b"):
        # Not real money: hold it for a person to check instead of giving service.
        pay.status = "review"
        pay.result_description = "Held: not a live M-Pesa payment."
        pay.save(update_fields=["status", "result_description"])
        audit("payment.demo_blocked", category="payment", target=pay, metadata={"environment": pay.environment})
        return pay
    if pay.promo_code and pay.discount_amount:
        from apps.catalog.services import promo_still_allowed

        if not promo_still_allowed(pay):
            # The code was already used up by another payment (two started at once, or one paid late by Paybill):
            # the customer paid less than the price, so a person decides — nothing is given automatically.
            pay.status = "review"
            pay.result_description = f"Held: promotion code {pay.promo_code} was already used."[:255]
            pay.save(update_fields=["status", "result_description"])
            _alert_review(pay, f"promotion code {pay.promo_code} was already fully used when this discounted payment completed")
            audit("payment.promo_overused", category="payment", target=pay, metadata={"code": pay.promo_code})
            return pay
    try:
        if pay.purpose in ("subscription", "renewal") and pay.subscription:
            from apps.subscriptions.services import activate_or_extend, log

            if pay.subscription.status == "awaiting_payment":
                from apps.subscriptions.services import confirm_paid_order

                confirm_paid_order(pay.subscription, pay)
            elif pay.subscription.status == "pending_installation":
                # Prepaid before installation: service time starts when the technician completes the install.
                log(pay.subscription, "prepaid_awaiting_installation", payment=pay.pk)
            else:
                from apps.subscriptions.services import apply_renewal_payment

                apply_renewal_payment(pay.subscription, pay)
        elif pay.purpose == "hotspot" and pay.hotspot_purchase_id:
            from apps.hotspot.services import fulfil_purchase

            fulfil_purchase(pay.hotspot_purchase, pay)
        elif pay.purpose == "invoice" and pay.invoice_id:
            apply_to_invoice(pay.invoice, pay.amount)
        elif pay.purpose == "marketplace" and pay.market_order_id:
            from apps.market.services import mark_order_paid

            mark_order_paid(pay.market_order, pay)
        elif pay.purpose == "academy" and pay.academy_enrollments.exists():
            from apps.academy.services import activate_paid_enrollments

            activate_paid_enrollments(pay)
        elif pay.purpose == "topup" and pay.customer:
            from apps.customers.models import Customer
            from apps.subscriptions.services import apply_account_balance, home_subscription

            Customer.objects.filter(pk=pay.customer_id).update(account_balance=F("account_balance") + pay.amount)
            periods = apply_account_balance(pay.customer, payment=pay)
            if not periods:
                c = Customer.objects.get(pk=pay.customer_id)
                sub = home_subscription(c)
                if sub and sub.package.price:
                    from apps.notifications.services import notify

                    notify(c.user, "balance_received", {"amount": pay.amount, "account_number": c.account_number,
                                                        "balance": c.account_balance, "package": sub.package.name,
                                                        "needed": max(Decimal(0), Decimal(sub.package.price) - c.account_balance)})
        elif pay.purpose == "upgrade" and pay.subscription and pay.product:
            from apps.subscriptions.services import apply_paid_upgrade

            apply_paid_upgrade(pay.subscription, pay.product, pay)
        elif pay.product and pay.customer and pay.purpose in ("cloud", "academy", "security"):
            from apps.subscriptions.models import Subscription
            from apps.subscriptions.services import activate_or_extend

            sub = pay.subscription or Subscription.objects.create(customer=pay.customer, package=pay.product, status="pending")
            activate_or_extend(sub, payment=pay)
        if pay.promo_code and pay.customer:
            from apps.catalog.services import redeem_promotion

            redeem_promotion(pay.promo_code, pay.customer, pay.reference, pay.discount_amount)
        from apps.ops.services import on_payment_completed

        on_payment_completed(pay)  # device passes, shop sales, loyalty points
        try:
            from apps.notifications.services import notify_staff
            from apps.ops.extras import code_disabled

            if not code_disabled("payment_admin"):
                notify_staff("payments.view", "payment_admin", {"amount": pay.amount, "name": str(pay.customer or pay.phone or ""),
                                                                "purpose": pay.get_purpose_display(), "receipt": pay.mpesa_receipt or pay.reference},
                             channels=("in_app", "push"))  # staff note: no SMS cost per payment
        except Exception:  # noqa: BLE001
            pass
        issue_receipt(pay)
        pay.fulfilled_at = timezone.now()
        pay.fulfilment_error = ""
        from .provisioning_state import INTERNET_PURPOSES, needs_network, settle

        if pay.purpose in INTERNET_PURPOSES and needs_network(pay):
            pay.provisioning_status = "pending"
        pay.save(update_fields=["fulfilled_at", "fulfilment_error", "provisioning_status"])
        pid = pay.pk
        transaction.on_commit(lambda: settle(pid))  # after the router step (also on_commit) has run
    except Exception as exc:  # noqa: BLE001
        logger.exception("Fulfilment failed for payment %s", pay.pk)
        Payment.objects.filter(pk=pay.pk).update(fulfilment_error=str(exc)[:255])
        audit("payment.fulfilment_failed", category="payment", target=pay, metadata={"error": str(exc)})
        return pay
    if pay.customer:
        from apps.notifications.services import notify

        notify(pay.customer.user, "payment_confirmation", {"amount": pay.amount, "receipt": pay.mpesa_receipt or pay.reference,
                                                           "purpose": pay.get_purpose_display()})
        broadcast(f"user-{pay.customer.user_id}", {"type": "payment", "id": pay.id, "status": "completed"})
    _whatsapp_update(pay)
    if pay.customer and pay.customer.partner_id:
        from apps.partners.services import record_commission

        record_commission(pay)
    return pay


def issue_receipt(pay):
    if hasattr(pay, "receipt"):
        return pay.receipt
    from apps.core.models import CompanyProfile

    company = CompanyProfile.objects.first()
    vat = Decimal(company.vat_rate if company else 16)
    excise = Decimal(getattr(company, "excise_duty_rate", 0) or 0)
    # Prices include the taxes: excise duty is charged on the service, then VAT on top of both.
    gross = (1 + excise / 100) * (1 + vat / 100)
    tax = (pay.amount - pay.amount / gross).quantize(Decimal("0.01")) if (not company or company.prices_include_vat) else Decimal(0)
    # Numbered from the payment id: unique without counting rows (no clash when two payments complete at once).
    return Receipt.objects.create(number=f"RCT{timezone.now():%y%m}{pay.pk:06d}", payment=pay, customer=pay.customer,
                                  amount=pay.amount, tax_amount=tax,
                                  description=f"{pay.get_purpose_display()} — {pay.product.name if pay.product else pay.reference}")


def apply_to_invoice(invoice, amount):
    invoice.amount_paid += Decimal(amount)
    invoice.status = "paid" if invoice.amount_paid >= invoice.total else "partially_paid"
    invoice.save(update_fields=["amount_paid", "status"])


def process_c2b(payload, *, source_ip=None, token_valid=False, ip_allowed=True, confirm=True):
    """Paybill/Till payments: BillRefNumber = customer account number or a payment reference."""
    kind = "c2b_confirmation" if confirm else "c2b_validation"
    cb = PaymentCallback.objects.create(kind=kind, payload=payload, source_ip=source_ip, token_valid=token_valid,
                                        ip_allowed=ip_allowed)
    if not token_valid or not ip_allowed:
        cb.processing_error = "Rejected"
        cb.save()
        return {"ResultCode": "C2B00016", "ResultDesc": "Rejected"}
    ref = str(payload.get("BillRefNumber", "")).strip().upper()
    from apps.customers.models import Customer

    customer = Customer.objects.filter(account_number__iexact=ref).first()
    pending = Payment.objects.filter(reference__iexact=ref, status__in=["pending", "processing"]).first()
    amount = Decimal(str(payload.get("TransAmount", "0")))
    if not pending and customer:
        # The customer may pay an STK request they missed (e.g. an upgrade difference) via Paybill with their account
        # number: match their most recent unpaid request for exactly this amount from the last 48 hours.
        pending = (Payment.objects.filter(customer=customer, status__in=["pending", "processing", "failed", "cancelled", "timeout"],
                                          amount=amount, created_at__gte=timezone.now() - timedelta(hours=48),
                                          mpesa_receipt__isnull=True, fulfilled_at__isnull=True, promo_code="")
                   .exclude(purpose="topup").order_by("-created_at").first())
    if not confirm:
        ok = bool(customer or pending)
        cb.processed = True
        cb.save()
        return {"ResultCode": "0" if ok else "C2B00012", "ResultDesc": "Accepted" if ok else "Invalid account number"}
    receipt = str(payload.get("TransID", ""))
    if Payment.objects.filter(mpesa_receipt=receipt).exists():
        cb.is_duplicate = cb.processed = True
        cb.save()
        return {"ResultCode": "0", "ResultDesc": "Duplicate ignored"}
    with transaction.atomic():
        if pending and pending.amount == amount:
            pay = pending
            pay.method = "mpesa_c2b"
        else:
            # Account-number payment: credited to the customer's account balance, which renews their home internet
            # one full period at a time (see apply_account_balance) — exact, partial and advance payments all work.
            from apps.subscriptions.services import home_subscription

            pay = Payment(customer=customer, purpose="topup" if customer else "other", amount=amount, method="mpesa_c2b",
                          reference=new_reference("CB"), phone=normalize_ke_phone(str(payload.get("MSISDN", ""))[:15]),
                          subscription=home_subscription(customer) if customer else None)
        pay.mpesa_receipt = receipt
        if not pay.environment:
            # Record which M-Pesa (demo / sandbox / live) the money came through, so test money can never give
            # real internet (fulfil_payment refuses demo/sandbox money while real routers are connected).
            from .mpesa_config import active_environment

            pay.environment = active_environment() if active_environment() in ("demo", "sandbox", "live") else ""
        pay.payer_name = " ".join(filter(None, [payload.get("FirstName"), payload.get("LastName")]))[:120]
        pay.status = "completed" if pay.customer else "unmatched"
        pay.verified_at = timezone.now()
        pay.verification_method = "c2b_confirmation"
        pay.save()
        cb.payment = pay
        cb.processed = True
        cb.save()
        audit("payment.c2b_received", category="payment", target=pay, metadata={"ref": ref, "matched": bool(customer)})
        if pay.status == "unmatched" and pay.phone:
            try:
                from apps.notifications.providers import send_sms
                from apps.notifications.services import render
                from apps.ops.extras import code_disabled

                if not code_disabled("unknown_payment"):
                    send_sms(pay.phone, render("unknown_payment", "sms", "en", {"amount": amount, "receipt": receipt, "phone": pay.phone})[1])
            except Exception:  # noqa: BLE001
                pass
        if pay.status == "completed":
            transaction.on_commit(lambda: fulfil_payment(pay.pk))
    return {"ResultCode": "0", "ResultDesc": "Accepted"}


def simulate_demo_callback(pay, success=True):
    """DEMO MODE ONLY — builds a Safaricom-shaped callback with a DEMO receipt and processes it."""
    from apps.core.live import real_money_required

    if real_money_required():
        audit("payment.demo_blocked", category="payment", target=pay, metadata={"mode": "live system or real routers"})
        raise PermissionDenied("Real internet is connected: payments can't be simulated.")
    if not pay.is_demo:
        raise ValidationError("Simulation is only available for demo-mode payments.")
    from .mpesa_config import active_environment

    mode = active_environment()
    if mode != "demo":
        # A payment started while M-Pesa was in demo mode must not be "paid" for free after going live.
        audit("payment.demo_blocked", category="payment", target=pay, metadata={"mode": mode})
        raise PermissionDenied("Payments can only be simulated while M-Pesa is in demo mode.")
    payload = {"Body": {"stkCallback": {
        "MerchantRequestID": pay.merchant_request_id, "CheckoutRequestID": pay.checkout_request_id,
        "ResultCode": 0 if success else 1032,
        "ResultDesc": "Demo payment simulated" if success else "Request cancelled by user (demo)",
        **({"CallbackMetadata": {"Item": [
            {"Name": "Amount", "Value": float(pay.amount)},
            {"Name": "MpesaReceiptNumber", "Value": f"DEMO{secrets.token_hex(3).upper()}"},
            {"Name": "PhoneNumber", "Value": pay.phone}]}} if success else {})}}}
    return process_stk_callback(payload, token_valid=True, kind="demo")


def check_pending_now(pay, *, min_age=10, every=10):
    """Ask Safaricom about a payment the customer is waiting on, without waiting for the 2-minute job.

    Called while the customer's payment screen is open, so a lost or slow confirmation from Safaricom doesn't leave
    them waiting: at most one question per payment every few seconds, only after the prompt has had time to show."""
    from django.core.cache import cache

    if (pay.status not in ("processing", "pending") or not pay.checkout_request_id or pay.is_demo
            or pay.environment == "demo" or (timezone.now() - pay.created_at).total_seconds() < min_age):
        return pay.status
    age = (timezone.now() - pay.created_at).total_seconds()
    if cache.get("mpesa-query-backoff") or not cache.add(f"pay-check:{pay.pk}", 1, every):
        if age > NO_ANSWER_AFTER + 60:  # couldn't even ask Safaricom for a while: don't leave the customer hanging
            return give_up_waiting(pay)
        return pay.status
    # Stay under Safaricom's limit on status checks (the sandbox allows very few): share a small budget per minute
    # across all waiting payments; Safaricom's own message still reports the result the moment it arrives.
    budget = 6 if pay.environment == "sandbox" else 120
    key = f"mpesa-query-budget:{timezone.now():%Y%m%d%H%M}"
    cache.add(key, 0, 70)
    try:
        used = cache.incr(key)
    except ValueError:
        used = 1
    if used > budget:
        return give_up_waiting(pay) if age > NO_ANSWER_AFTER + 60 else pay.status
    return verify_pending(pay, early=True)


def verify_pending(pay, early=False):
    """Reconciliation: ask Daraja (in the payment's own environment) about a payment still awaiting confirmation.

    If Safaricom's confirmation never reached us but Safaricom's record says it was paid, the payment completes
    ("missing callback"); the receipt number is added when it arrives or from the M-Pesa statement."""
    late = _waiting_on_no_answer(pay)  # we stopped waiting, but Safaricom may still say it was paid
    if pay.is_demo or pay.environment == "demo" or not pay.checkout_request_id or \
            (pay.status not in ("processing", "pending") and not late):
        return pay.status
    age = (timezone.now() - pay.created_at).total_seconds()
    try:
        q = DarajaClient.for_payment(pay).stk_query(pay.checkout_request_id)
    except IntegrationError as exc:
        # e.g. "The transaction is being processed" — still waiting; try again on the next run.
        if "slow down" in str(exc):
            from django.core.cache import cache

            cache.set("mpesa-query-backoff", 1, 60)  # Safaricom's rate limit: pause direct checks for a minute
        logger.info("STK query %s: %s", pay.reference, exc)
        if late:
            return pay.status
        if age > NO_ANSWER_AFTER:
            return give_up_waiting(pay, notify=not early)
        pay.result_description = str(exc)[:255]
        pay.save(update_fields=["result_description", "updated_at"])
        return pay.status
    code = str(q.get("ResultCode", ""))
    logger.info("STK query %s: code %s (%s)", pay.reference, code or "-", str(q.get("ResultDesc", ""))[:80])
    if late and code != "0":
        if code in FINAL_FAILURE_CODES:  # now we know why: keep the plain reason for the customer and support
            pay.result_description = failure_reason(code, str(q.get("ResultDesc", "")))
            pay.save(update_fields=["result_description", "updated_at"])
        return pay.status
    if code == "0":
        with transaction.atomic():
            locked = Payment.objects.select_for_update().get(pk=pay.pk)
            if locked.status in ("processing", "pending") or _waiting_on_no_answer(locked):
                locked.status, locked.verified_at = "completed", timezone.now()
                locked.verification_method = "stk_query" if locked.mpesa_receipt else "stk_query_missing_callback"
                locked.result_description = str(q.get("ResultDesc", ""))[:255]
                locked.save()
                audit("payment.verified", category="payment", target=locked,
                      metadata={"method": locked.verification_method})
                transaction.on_commit(lambda: fulfil_payment(locked.pk))
            pay.refresh_from_db()
    elif code == "4999":
        # "The transaction is still under processing": not an answer yet. Once the prompt has had well over its
        # minute on the phone, stop the customer waiting (a later "paid" still completes it).
        if age > NO_ANSWER_AFTER:
            return give_up_waiting(pay, notify=not early)
        return pay.status
    elif code:
        if early and code not in FINAL_FAILURE_CODES:
            # Safaricom's sandbox sometimes reports "failed" for prompts that were paid: while the customer is still
            # within the payment window, only a clear answer (cancelled, no response, wrong PIN, no funds) ends it.
            return pay.status
        pay.status = {"1032": "cancelled", "1037": "timeout", "2001": "failed"}.get(code, "failed")
        pay.result_code = code
        pay.result_description = failure_reason(code, str(q.get("ResultDesc", "")))
        pay.save()
        _notify_failure(pay)
    return pay.status


@transaction.atomic
def record_manual_payment(*, customer, amount, method, reference, purpose="topup", subscription=None, recorded_by):
    """Cash/bank payments recorded by finance staff (finance.manage). Fully audited."""
    if method not in ("cash", "bank"):
        raise ValidationError({"method": "Manual payments must be cash or bank."})
    reference = (reference or "").strip()
    if len(reference) < 4:
        raise ValidationError({"reference": "Enter the receipt, bank slip or transaction number (at least 4 characters)."})
    # The same receipt can't pay twice: each cash receipt / bank reference is recorded once only.
    if Payment.objects.filter(verification_method="staff_recorded", method=method,
                              result_description__iexact=f"Recorded by staff: {reference}"[:255]).exists():
        raise ValidationError({"reference": "This receipt/reference has already been recorded."})
    pay = Payment.objects.create(customer=customer, amount=amount, method=method, purpose=purpose, subscription=subscription,
                                 product=subscription.package if subscription else None, status="completed",
                                 reference=new_reference("MN"), result_description=f"Recorded by staff: {reference}"[:255],
                                 verified_at=timezone.now(), verification_method="staff_recorded", initiated_by=recorded_by)
    audit("payment.manual_recorded", category="payment", target=pay, actor=recorded_by,
          metadata={"method": method, "external_reference": reference, "amount": str(amount)})
    transaction.on_commit(lambda: fulfil_payment(pay.pk))
    return pay


@transaction.atomic
def approve_refund(refund, approver):
    if refund.status != "requested":
        raise ValidationError("Only requested refunds can be approved.")
    if refund.requested_by_id == approver.pk:
        raise ValidationError("A refund must be approved by someone other than the requester.")
    pay = refund.payment
    if refund.amount > pay.amount - pay.refunded_amount:
        raise ValidationError("Refund exceeds the refundable amount.")
    refund.status, refund.approved_by = "approved", approver
    refund.save()
    audit("payment.refund_approved", category="payment", target=refund, actor=approver)
    return process_refund(refund)


def process_refund(refund):
    pay = refund.payment
    if refund.method == "wallet_credit" and pay.customer:
        from .wallet import add_credit

        add_credit(pay.customer, refund.amount, "refund", f"Refund for {pay.reference}", reference=f"refund-{refund.pk}",
                   created_by=refund.approved_by)
        refund.status = "completed"
    elif refund.method == "mpesa_reversal":
        try:
            resp = DarajaClient.from_settings().reversal(pay.mpesa_receipt, refund.amount, refund.reason)
            refund.provider_reference = resp.get("ConversationID", "")
            refund.status = "processing"  # final result arrives on the reversal callback
        except IntegrationError as exc:
            refund.status, refund.notes = "failed", str(exc)
    else:
        refund.status = "completed"  # manual: finance confirms off-system transfer
    refund.processed_at = timezone.now()
    refund.save()
    if refund.status == "completed":
        apply_completed_refund(refund)
    audit("payment.refund_processed", category="payment", target=refund, metadata={"status": refund.status})
    return refund


@transaction.atomic
def apply_completed_refund(refund):
    """Book a finished refund on its payment and, when the whole amount went back, take back what it paid for.

    Without this a customer could be refunded and still keep the Wi-Fi code or the extra home-internet time."""
    pay = Payment.objects.select_for_update().get(pk=refund.payment_id)
    pay.refunded_amount += refund.amount
    pay.status = "refunded" if pay.refunded_amount >= pay.amount else "partially_refunded"
    pay.save(update_fields=["refunded_amount", "status"])
    if pay.status == "refunded":
        transaction.on_commit(lambda: _take_back_service(pay.pk))
    return pay


def _take_back_service(payment_id):
    pay = Payment.objects.select_related("hotspot_purchase__voucher", "hotspot_purchase__location__router",
                                         "subscription__package", "product").get(pk=payment_id)
    if pay.purpose == "hotspot" and pay.hotspot_purchase_id:
        from apps.hotspot.models import HotspotPurchase, HotspotSession
        from apps.hotspot.services import cut_off

        p = pay.hotspot_purchase
        HotspotPurchase.objects.filter(pk=p.pk).update(status="refunded")
        v = p.voucher
        if v and v.status not in ("revoked", "expired"):
            v.status = "revoked"
            v.save(update_fields=["status"])
            HotspotSession.objects.filter(voucher=v, status="active").update(status="terminated", ended_at=timezone.now(),
                                                                            end_reason="refund")
            if p.location.router:
                try:
                    cut_off(v, p.location.router)
                except Exception:  # noqa: BLE001 — the 3-minute check kicks it if it's still online
                    logger.warning("Refunded code %s: router unreachable, will be removed by the next check", v.code)
        audit("hotspot.refunded_code_revoked", category="payment", target=pay, metadata={"code": v.code if v else ""})
    elif pay.purpose in ("renewal", "subscription") and pay.subscription_id and pay.fulfilled_at:
        from apps.subscriptions.services import take_back_paid_time

        take_back_paid_time(pay.subscription, pay)
    if pay.customer_id:
        try:
            from apps.rewards.services import reverse_rewards_for_payment

            reverse_rewards_for_payment(pay)
        except Exception:  # noqa: BLE001 — never blocks the refund itself
            logger.exception("Couldn't reverse rewards for refunded payment %s", pay.pk)


def next_invoice_number():
    n = Invoice.objects.filter(created_at__year=timezone.now().year).count() + 1
    return f"INV{timezone.now():%y}{n:06d}"


def recalc_invoice(invoice):
    subtotal = tax = Decimal(0)
    for line in invoice.lines.all():
        lt = line.line_total
        subtotal += lt
        tax += (lt * line.tax_rate / 100).quantize(Decimal("0.01"))
    invoice.subtotal, invoice.tax_amount, invoice.total = subtotal, tax, subtotal + tax
    invoice.save(update_fields=["subtotal", "tax_amount", "total"])
    return invoice
