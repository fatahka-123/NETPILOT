# M-Pesa in NetPilot — administrator guide

This guide covers setting up Safaricom M-Pesa (Daraja) in NetPilot, testing it in the sandbox, going live, and
investigating payments. Everything is done in **Admin → NetPilot Pay & finance**:

- **M-Pesa settings** tab — credentials, environment, tests.
- **M-Pesa** tab — collections, reconciliation, transactions and investigation.

## How a payment works

1. A customer picks a package (or renews, pays an invoice, tops up, buys hotspot time). NetPilot reads the **price from
   its database** — an amount sent by the browser is never trusted.
2. NetPilot creates a payment record (reference like `NP261130…`) and sends an **STK push** to Safaricom. The customer
   gets a prompt on their phone and enters their PIN **on Safaricom's prompt only** — NetPilot never asks for a PIN.
3. Safaricom sends the result to NetPilot's private callback address. NetPilot checks the secret in the address, the
   amount, and then asks Safaricom again (STK query) before treating the money as received.
4. Only then: the subscription is renewed (exactly once, even if Safaricom repeats the message), a receipt is issued, the
   customer is notified, and the router is updated.
5. **Internet activation is tracked separately from the money.** If the router is offline, the payment stays paid, the
   activation is retried automatically (1, 2, 5, 10, 30, 60 … minutes) and staff are alerted.

Payment states: *Awaiting customer* (prompt sent) → *Completed*, or *Failed / Cancelled by customer / Timed out*, or
**Reconciliation required** (money moved but something didn't match — nothing is activated until finance decides).

## 1. Create a Daraja account

1. Go to <https://developer.safaricom.co.ke> and sign up (use the business email you'll keep).
2. Verify your email and sign in.

## 2. Create a sandbox app and get test credentials

1. In the Daraja portal open **My Apps → Create new app**.
2. Tick **Lipa na M-Pesa Sandbox** (and **M-Pesa Sandbox** if offered), give it a name, create it.
3. Open the app and copy the **Consumer Key** and **Consumer Secret**. These are your sandbox keys.
4. Safaricom's public sandbox values are built into NetPilot: test Paybill **174379**, its passkey, and the test phone
   **254708374149**.

## 3. Configure NetPilot (sandbox)

1. **M-Pesa settings → Daraja credentials → Sandbox (test)** tab.
2. Click **Fill Safaricom sandbox test values** (sets 174379 and the sandbox passkey).
3. Paste the **consumer key** and **consumer secret**.
4. In **Which M-Pesa to use**, choose **Sandbox** and click **Save settings**.
5. Click **Test sandbox connection** — it must say an access token was issued. If it says the keys were rejected,
   re-copy them from the same Daraja app.

Saving never claims it works: only *Test connection* and a real test payment prove it.

## 4. Callback (confirmation) addresses

NetPilot builds them from your website address (default: the site's own address) plus a long secret:

- STK callback: `https://<your-site>/api/v1/payments/pay/notify/stk/<secret>/` (the path avoids the word "mpesa", which Safaricom refuses in registered addresses)
- Paybill confirmation / validation: `…/c2b-confirmation/<secret>/`, `…/c2b-validation/<secret>/`

They must be **https**. The STK callback is sent with each payment automatically. For Paybill payments (customers
typing their account number), click **Register Paybill confirmations** once per environment.
**Rotate confirmation address** creates a new secret (the old one stops working at once); re-register afterwards.

## 5. Test an STK push

1. **Send test STK push** card: enter your Safaricom number (or the sandbox test number) and KES 1.
2. The prompt appears on the phone; enter the PIN. In the sandbox no real money moves.
3. The card follows the payment until Safaricom confirms it and shows the M-Pesa receipt. If nothing comes back, click
   **Check with Safaricom**.
4. Also try a real customer flow: sign in to the customer portal → Subscription → Renew / Change package.

## 6. Investigate failed payments

**M-Pesa** tab → click any payment. You see the amount, phone requested vs paid from, environment, Safaricom's
CheckoutRequestID, result, receipt, verification method, the internet-activation state, and **every message Safaricom
sent** for it (phone numbers masked).

| What you see | Meaning | What to do |
|---|---|---|
| Cancelled by customer (1032) | Customer cancelled the prompt | Nothing; they can try again |
| Timed out (1037) | No PIN entered in time | Customer tries again |
| Failed | Safaricom refused (e.g. insufficient funds, wrong PIN) | Read *Result* |
| Awaiting customer for long | No callback yet | **Check with Safaricom**; reconciliation also does this every 2 minutes |
| Reconciliation required | Amount or Safaricom's record didn't match | Compare with the M-Pesa statement (below) |
| Activation: Retrying / Needs attention | Paid, router didn't confirm | Fix the router, then **Retry activation** |

There is deliberately **no "mark as paid" button**. If a customer did pay and a payment needs correcting, record it under
**Record cash/bank** with the M-Pesa receipt number as evidence — this is restricted to finance and fully audited.

## 7. Reconcile transactions

- The **Reconciliation** card lists everything that needs a look: stuck payments, mismatches, payments completed
  without Safaricom's callback (confirmed by query), unmatched Paybill payments, activation problems, duplicate /
  unknown / rejected callbacks.
- Payments awaiting confirmation past the timeout are re-checked with Safaricom automatically; ones Safaricom never
  acknowledged are closed as timed out after 30 minutes.
- Export the transaction list (CSV/PDF) for a date range and compare it with the M-Pesa statement from the M-Pesa
  business portal (receipt numbers are unique in NetPilot).

## 8. Go live

1. In the Daraja portal choose **Go Live**, follow Safaricom's steps (business verification, Paybill/Till owner
   approval). Safaricom emails the **live passkey**; the live app gives the **live consumer key/secret**.
2. **Live (real money)** tab: enter the Paybill (or Till and store number), keys and passkey.
   NetPilot refuses the sandbox number 174379 and the sandbox passkey here, and keeps live and sandbox keys separate.
3. **Test live connection**, then **Register Paybill confirmations (live)**.
4. Use your own domain as the website address if you have one (see the domain notes in the deployment docs).
5. Choose **Live**, save, and send yourself a KES 1 test push.
6. Payments made in the sandbox are always checked against the sandbox later, so switching to live never mixes them.

To pause M-Pesa (e.g. during maintenance) click **Switch off M-Pesa**: customers get a clear message.

## 9. Troubleshooting

| Problem | Check |
|---|---|
| "Safaricom rejected the consumer key/secret" | Keys from the right app and the right environment |
| Prompt never arrives | Phone is Safaricom, format 07…/01…; sandbox apps must have Lipa na M-Pesa Sandbox |
| Payment completes in M-Pesa but stays *Awaiting* | Website address must be public https; on the free Render plan the server may have been asleep — reconciliation completes it |
| "Confirmations from Safaricom (24h)" stays 0 | Callback address not reachable or rotated without re-registering |
| Rejected callbacks | Something called an old/wrong secret address — rotate if you suspect a leak |
| Activation: Needs attention "No managed router" | Assign the customer's router/access point or mark the router managed |
| Activation retrying | Router unreachable from NetPilot: check the router API service, credentials, VPN/edge agent |

## 10. Production checklist

- Permanent database (PostgreSQL) — the free Render plan erases data on restart. If you stay on it, add
  `RENDER_API_KEY` so saved settings are kept in the service environment.
- HTTPS on your own domain; `MPESA_CALLBACK_BASE_URL` set to it.
- Background jobs: with Redis + Celery worker/beat, or the built-in scheduler (`python manage.py run_scheduler`, started
  automatically on the single-container Render image) — needed for reconciliation and activation retries.
- Secrets only in the server environment or the encrypted settings page; never in GitHub. `.env.example` has
  placeholders only.
- Daily database backups and a tested restore; uptime monitoring of `/health/` (or the home page).
- Optionally restrict callbacks to Safaricom's IPs with `MPESA_ALLOWED_CALLBACK_IPS`.
