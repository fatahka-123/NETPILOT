"use client";
/**
 * M-Pesa STK Push flow: confirm number → prompt sent → poll status until Safaricom confirms.
 * Service is never shown as active until the backend reports a verified payment.
 * In demo mode (no real STK sent) a clearly-labelled "simulate" control is shown.
 */
import { CheckCircle2, Clock, Download, ShieldCheck, Smartphone, XCircle } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { download, get, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { kes, validKePhone } from "@/lib/format";
import { usePoll } from "@/lib/hooks";
import { Alert, Button, Field, Input, Spinner } from "./ui";

export default function PaymentFlow({ amount, start, onDone, label = "Pay with M-Pesa" }: {
  amount?: number | string; label?: string;
  start: (phone: string) => Promise<any>;  // must return a Payment (with id, status, is_demo)
  onDone?: (payment: any) => void;
}) {
  const { user } = useAuth();
  const [phone, setPhone] = useState(user?.phone ? "0" + user.phone.slice(3) : "");
  const [pay, setPay] = useState<any>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const pending = pay && ["pending", "processing"].includes(pay.status);
  // After the money is confirmed, keep watching the separate internet-activation step for a while.
  const activating = pay?.status === "completed" && ["pending", "retrying"].includes(pay.provisioning_status);
  const [polls, setPolls] = useState(0);
  // Once paid, fetch the final details (receipt, activation) even if the confirmation came from a simulation.
  const finalFetched = useRef<number | null>(null);
  // Tell the page exactly once per payment, however the confirmation arrived (status check, live update or demo button).
  const doneFor = useRef<number | null>(null);
  const onDoneRef = useRef(onDone);
  onDoneRef.current = onDone;
  const fireDone = (s: any) => {
    if (s?.id != null && doneFor.current !== s.id) { doneFor.current = s.id; onDoneRef.current?.(s); }
  };
  useEffect(() => {
    if (pay?.status === "completed" && finalFetched.current !== pay.id) {
      finalFetched.current = pay.id;
      const id = pay.id;
      get(`/payments/payments/${id}/status/`).then((s) => { setPay((p: any) => ({ ...p, ...s, is_demo: s.demo })); fireDone({ ...s, id }); })
        .catch(() => fireDone({ ...pay }));
    }
  }, [pay?.status, pay?.id]);

  usePoll(async () => {
    if (!pay) return true;
    setPolls((n) => n + 1);
    const s = await get(`/payments/payments/${pay.id}/status/`).catch(() => null);
    if (!s) return false;
    const wasDone = pay.status === "completed";
    setPay((p: any) => ({ ...p, ...s, is_demo: s.demo }));
    if (s.status === "completed" && !wasDone) fireDone({ ...s, id: pay.id });
    if (s.status === "completed") return !["pending", "retrying"].includes(s.provisioning_status) || polls > 40;
    return !["pending", "processing"].includes(s.status);
  }, 3000, !!pending || !!activating);

  // How long this prompt has been waiting, to offer help when it doesn't show up on the phone.
  const [sentAt, setSentAt] = useState(0);
  const [, tick] = useState(0);
  useEffect(() => { if (!pending) return; const t = setInterval(() => tick((n) => n + 1), 1000); return () => clearInterval(t); }, [pending]);
  const waited = sentAt ? Math.round((Date.now() - sentAt) / 1000) : 0;
  const [paybill, setPaybill] = useState<any>(null);
  useEffect(() => {
    if (pending && waited >= 30 && user && paybill === null) get("/payments/paybill/").then(setPaybill).catch(() => setPaybill(false));
  }, [pending, waited >= 30, user]); // eslint-disable-line react-hooks/exhaustive-deps
  // Safaricom's test system only sends prompts to its own test number, never to real phones.
  const testOnly = pay?.environment === "sandbox" && !/^(0|254|\+254)?708374149$/.test(phone.replace(/\s/g, ""));

  const send = async () => {
    if (!validKePhone(phone)) { setErr("Enter a valid Safaricom number, e.g. 0712345678."); return; }
    setBusy(true); setErr("");
    try {
      const p = await start(phone);
      setPay(p); setSentAt(Date.now()); setPolls(0);
      if (p.status === "failed") setErr(p.result_description || p.result || "Could not start the payment.");
    } catch (x: any) { setErr(x.message); }
    setBusy(false);
  };
  const begin = async (e: React.FormEvent) => { e.preventDefault(); await send(); };
  /** No prompt arrived (or it was closed): stop waiting on this one and send a fresh prompt. */
  const resend = async () => {
    try {
      const s = await post(`/payments/payments/${pay.id}/stop-waiting/`, {});
      if (s.status === "completed") { setPay((p: any) => ({ ...p, ...s })); return; }
    } catch (x: any) { setErr(x.message); return; }
    await send();
  };

  const Details = () => pay && (
    <dl className="mt-3 grid grid-cols-2 gap-y-1 text-left text-xs text-slate-600 dark:text-slate-300">
      {pay.reference && <><dt>Payment reference</dt><dd className="text-right font-mono">{pay.reference}</dd></>}
      {(pay.account_number || pay.customer_account) && <><dt>Account number</dt><dd className="text-right font-mono">{pay.account_number || pay.customer_account}</dd></>}
      <dt>Phone</dt><dd className="text-right">{phone}</dd>
      {(pay.amount || amount) && <><dt>Amount</dt><dd className="text-right">{kes(pay.amount || amount)}</dd></>}
    </dl>
  );

  if (pay?.status === "completed") return (
    <Alert tone="success"><span className="flex items-center gap-2 font-semibold"><CheckCircle2 className="h-4 w-4" />Payment successful{pay.receipt ? ` — M-Pesa receipt ${pay.receipt}` : ""}.</span>
      {pay.is_demo && <span className="block text-xs">Demo transaction — no real money moved.</span>}
      {pay.environment === "sandbox" && <span className="block text-xs">Safaricom sandbox (test) — no real money moved.</span>}
      {(pay.provisioning_status === "pending" || (pay.fulfilled === false && !pay.provisioning_status)) && <span className="mt-1 flex items-center gap-1 text-xs"><Clock className="h-3 w-3" />Switching your internet on…</span>}
      {pay.provisioning_status === "retrying" && <span className="mt-1 block text-xs">Your payment is safe. Your internet is taking a little longer to switch on — we're retrying automatically and will let you know.</span>}
      {pay.provisioning_status === "failed" && <span className="mt-1 block text-xs">Your payment is safe. Our team has been alerted to finish switching your internet on.</span>}
      {["succeeded", "simulated"].includes(pay.provisioning_status) && <span className="mt-1 block text-xs">Your internet is on.</span>}
      <Details />
      {pay.receipt_id && <Button size="sm" variant="outline" className="mt-3" onClick={() => download(`/payments/receipts/${pay.receipt_id}/pdf/`, `${pay.receipt_number}.pdf`)}><Download className="h-4 w-4" />Download receipt</Button>}
    </Alert>
  );

  if (pay?.status === "review") return (
    <Alert tone="warning"><span className="flex items-center gap-2 font-semibold"><ShieldCheck className="h-4 w-4" />We're checking this payment</span>
      <span className="block text-sm">M-Pesa's confirmation didn't match what we expected, so our team is reconciling it. Please don't pay again — we'll update you shortly.</span>
      <Details /></Alert>
  );

  return (
    <div className="space-y-4">
      {err && <Alert tone="error">{err}</Alert>}
      {!pending ? (
        <form onSubmit={begin} className="space-y-3">
          {amount !== undefined && <p className="text-sm text-slate-500">Amount: <span className="text-lg font-bold text-navy-800 dark:text-white">{kes(amount)}</span></p>}
          <Field label="M-Pesa phone number"><Input type="tel" value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="0712 345 678" autoComplete="tel" /></Field>
          <Button type="submit" loading={busy} className="w-full"><Smartphone className="h-4 w-4" />{label}</Button>
          {pay && ["failed", "cancelled", "timeout"].includes(pay.status) && <p className="flex items-center gap-1 text-sm text-red-600"><XCircle className="h-4 w-4" />{
            pay.result || (pay.status === "cancelled" ? "You cancelled the M-Pesa prompt." : pay.status === "timeout" ? "The M-Pesa prompt timed out before a PIN was entered." : "Payment failed.")}{/no money was taken/i.test(pay.result || "") ? "" : " No money was taken. You can try again."}</p>}
        </form>
      ) : (
        <div className="rounded-2xl border border-electric-200 bg-electric-50 p-5 text-center dark:border-electric-500/30 dark:bg-electric-500/10">
          <Spinner className="mx-auto h-8 w-8" />
          <p className="mt-3 font-semibold">{pay.unconfirmed_request ? "Waiting for M-Pesa" : "STK push sent — check your phone"}</p>
          {pay.reused && <Alert tone="info" className="mt-3 text-left">A payment prompt for this is already open on your phone, so we didn't send another (you won't be charged twice). Enter your PIN there. If you cancelled it, wait a minute and try again.</Alert>}
          <p className="text-sm text-slate-600 dark:text-slate-300">{pay.unconfirmed_request
            ? "Safaricom was slow to answer. If a prompt appears, enter your PIN — it will still be recorded. Please don't start another payment for a few minutes."
            : `Enter your M-Pesa PIN on the prompt sent to ${phone}. Only enter your PIN on the Safaricom prompt — NetPilot will never ask for it. We'll confirm automatically.`}</p>
          <ol className="mx-auto mt-3 max-w-xs space-y-1 text-left text-xs text-slate-500">
            <li>✓ Request sent to Safaricom</li>
            <li>{polls > 0 ? "…" : "○"} Waiting for your PIN</li>
            <li>○ Confirming the payment with Safaricom</li>
          </ol>
          <Details />
          {testOnly && (
            <Alert tone="warning" className="mt-3 text-left text-sm">
              <b>Test mode:</b> M-Pesa is connected to Safaricom's test system, which does not send prompts to real phones.
              Real customers will get the prompt once the live M-Pesa paybill is connected.
            </Alert>
          )}
          {!pay.is_demo && waited >= 30 && (
            <div className="mt-4 rounded-xl border border-slate-200 p-3 text-left text-sm dark:border-white/10" data-testid="no-prompt-help">
              <p className="font-semibold">No prompt on your phone?</p>
              <ul className="mt-1 list-disc space-y-0.5 pl-5 text-slate-600 dark:text-slate-300">
                <li>Make sure the phone is on, unlocked and has network.</li>
                <li>Close any other M-Pesa menu or prompt that's open, then send a new one.</li>
                <li>Check the number above is the M-Pesa line.</li>
              </ul>
              <Button size="sm" variant="outline" className="mt-2" onClick={resend}><Smartphone className="h-4 w-4" />Send a new prompt</Button>
              {paybill && paybill.mode === "live" && paybill.business_number && (
                <p className="mt-3 text-slate-600 dark:text-slate-300">Or pay directly: M-Pesa → Lipa na M-Pesa → {paybill.payment_type === "Till" ? "Buy Goods, Till" : "Pay Bill, business number"} <b>{paybill.business_number}</b>{paybill.payment_type !== "Till" && <>, account <b>{paybill.account_number}</b></>}, amount <b>{kes(pay.amount || amount)}</b>. It's added to your account automatically.</p>
              )}
              <p className="mt-2 text-xs text-slate-500">If you already paid, don't pay again — we'll still record it.</p>
            </div>
          )}
          {pay.is_demo && (
            <div className="mt-4 rounded-xl border border-dashed border-violet-300 p-3 text-left text-sm dark:border-violet-500/40">
              <p className="font-semibold text-violet-700 dark:text-violet-300">Demo mode</p>
              <p className="text-slate-600 dark:text-slate-300">M-Pesa isn't connected, so no real prompt was sent. Simulate the customer's response:</p>
              <div className="mt-2 flex gap-2">
                <Button size="sm" onClick={async () => setPay({ ...pay, ...(await post(`/payments/payments/${pay.id}/simulate/`, { success: true })).payment })}>Simulate success</Button>
                <Button size="sm" variant="outline" onClick={async () => setPay({ ...pay, ...(await post(`/payments/payments/${pay.id}/simulate/`, { success: false })).payment })}>Simulate cancel</Button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
