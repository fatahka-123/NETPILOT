# Payment integration (M-Pesa Daraja)

Code: `backend/apps/payments/mpesa.py` (Daraja client), `services.py` (initiate, callbacks, fulfilment, refunds),
`reconciliation.py`, `wallet.py`, `tasks.py`, `views.py`. Modes: `MPESA_MODE=demo | sandbox | live`.

> **Verification status:** implemented against Safaricom's published Daraja API and tested end-to-end in demo mode
> (simulated callbacks). It has **not yet been run against the Daraja sandbox or a live shortcode**; do the sandbox
> checklist below first.

## Supported flows
| Flow | Daraja API | Notes |
|---|---|---|
| M-Pesa Express (STK Push) | `/mpesa/stkpush/v1/processrequest` | Subscriptions, renewals, top-ups, hotspot, Academy, Market orders, invoices |
| STK status query | `/mpesa/stkpushquery/v1/query` | Independent verification of every successful callback; retried by the reconciliation task |
| C2B paybill/till | `/mpesa/c2b/v1/registerurl` + validation/confirmation callbacks | Account number = customer account number or invoice number; unmatched payments go to a review queue |
| Reversal | `/mpesa/reversal/v1/request` | Refunds after two-person approval (`finance.refund` + approver) |

## Security of callbacks
1. Callback URLs contain a long random secret: `MPESA_CALLBACK_BASE_URL/api/v1/payments/mpesa/callback/<kind>/<MPESA_CALLBACK_TOKEN>/`.
   Wrong token → stored as rejected, never processed.
2. Optional source-IP allow-list (`MPESA_ALLOWED_CALLBACK_IPS`).
3. Every raw callback is stored (`PaymentCallback`) for audit, including rejected and duplicate ones.
4. Amount in the callback must equal the expected amount, otherwise the payment is failed and audited.
5. **Second verification:** STK Query must return `ResultCode 0` before the payment is marked `completed`. If Daraja is
   unreachable the payment stays `processing` and is retried — service is not activated meanwhile.
6. **Idempotency:** row lock on the payment, duplicate callbacks acknowledged without re-processing, fulfilment runs under a row
   lock and is skipped once `fulfilled_at` is set, so a payment can only activate/extend service once.

## Fulfilment
`fulfil_payment` (Celery) by purpose: activate/extend subscription (or hold until installation is complete), apply to
invoice, top up promotional credit, issue hotspot voucher, enrol in course, mark market order paid. Then issue a receipt
(downloadable as PDF), notify the customer (in-app/SMS/WhatsApp/email per preferences), award renewal reward points and record
partner commission.

## Account-number payments (Paybill)
Every customer has a unique account number (e.g. `NP26000001`, shown in the portal with a copy button). When a customer
pays the Paybill with that account number, the C2B confirmation is matched to them (case-insensitive) and:

1. If they have an unpaid request for **exactly** that amount from the last 48 hours (e.g. an upgrade difference whose STK
   prompt they missed), the payment completes that request.
2. Otherwise the amount is added to their **account balance**, and the home internet subscription is renewed one full
   period at a time while the balance covers the price (`apply_account_balance`):
   - exact amount → renewed; partial → held, the customer is told how much more is needed; instalments add up;
   - extra → several periods ahead (max 12), the remainder stays as balance.
   Service time for installs not yet completed is held until the technician finishes.
3. Unknown account numbers are stored as **unmatched** for finance to assign; duplicate Safaricom retries are ignored.

Endpoints: `GET /api/v1/payments/paybill/` (business number, account number, balance, amount to renew) and, in demo mode
only, `POST /api/v1/payments/paybill/simulate/ {amount}` which runs the exact C2B confirmation path.

## Package upgrades (pay the difference)
`GET /api/v1/subscriptions/subscriptions/{id}/upgrade_quote/?to={package}` prices a change:
- **Upgrade** on a running plan: `ceil((new price per minute − old price per minute) × minutes left)`, at least KES 1.
  Example: 15 days left of 30 on KES 1,999 → KES 2,999 = **KES 500**. The renewal date does not change.
- **Downgrade**: free, scheduled for the next renewal.
- **Not running**: switch now, then renew at the new price.

`POST …/upgrade/ {package, phone}` sends an STK prompt for the difference (purpose `upgrade`). Nothing changes until the
payment is verified; fulfilment then switches the package, pushes the new speed to the router/RADIUS and notifies the
customer. If the prompt is missed, paying the same amount by Paybill with the account number completes it. Customers can
no longer change packages for free; staff can still use `change_package`.

## Promotional credit wallet
Credit (refund credits, outage credits, rewards, promotions) can only be spent on NetPilot services; it is **not**
stored value/e-money and cannot be withdrawn. Expiry supported.

## Reconciliation
Finance → Reconciliation: compares NetPilot payments to an uploaded M-Pesa statement (CSV) or, without a file, re-queries
pending ones; flags missing, extra and mismatched transactions.

## Going to sandbox / live
1. Create an app on developer.safaricom.co.ke; note Consumer Key/Secret, test shortcode `174379` and passkey.
2. Set `MPESA_MODE=sandbox`, credentials, `MPESA_CALLBACK_BASE_URL` (public HTTPS — use the staging domain) and a long
   random `MPESA_CALLBACK_TOKEN`. Admin → Settings → Integrations → M-Pesa → **Test connection** (gets an OAuth token).
3. Sandbox checklist: successful STK; user-cancelled (1032); timeout (1037); wrong PIN; duplicate callback; callback with
   wrong token; amount mismatch; Daraja down during verification; C2B with valid and invalid account numbers; reversal.
4. Live: go-live approval from Safaricom, production shortcode/passkey, `MPESA_TRANSACTION_TYPE` (`CustomerPayBillOnline`
   for paybill, `CustomerBuyGoodsOnline` for till), register C2B URLs, set `MPESA_MODE=live`, run one small real payment.
