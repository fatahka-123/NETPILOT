"use client";
/**
 * M-Pesa STK Push flow: confirm number → prompt sent → poll status until Safaricom confirms.
 * Service is never shown as active until the backend reports a verified payment.
 * In demo mode (no real STK sent) a clearly-labelled "simulate" control is shown.
 */
import { CheckCircle2, Smartphone, XCircle } from "lucide-react";
import { useState } from "react";
import { get, post } from "@/lib/api";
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

  usePoll(async () => {
    if (!pay) return true;
    const s = await get(`/payments/payments/${pay.id}/status/`).catch(() => null);
    if (!s) return false;
    setPay((p: any) => ({ ...p, ...s, is_demo: s.demo }));
    if (!["pending", "processing"].includes(s.status)) { if (s.status === "completed") onDone?.(s); return true; }
    return false;
  }, 3000, !!pending);

  const begin = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!validKePhone(phone)) { setErr("Enter a valid Safaricom number, e.g. 0712345678."); return; }
    setBusy(true); setErr("");
    try {
      const p = await start(phone);
      setPay(p);
      if (p.status === "failed") setErr(p.result_description || "Could not start the payment.");
    } catch (x: any) { setErr(x.message); }
    setBusy(false);
  };

  if (pay?.status === "completed") return (
    <Alert tone="success"><span className="flex items-center gap-2 font-semibold"><CheckCircle2 className="h-4 w-4" />Payment confirmed{pay.receipt ? ` — receipt ${pay.receipt}` : ""}.</span>
      {pay.is_demo && <span className="block text-xs">Demo transaction — no real money moved.</span>}
      {pay.fulfilled === false && <span className="block text-xs">Activating your service…</span>}</Alert>
  );

  return (
    <div className="space-y-4">
      {err && <Alert tone="error">{err}</Alert>}
      {!pending ? (
        <form onSubmit={begin} className="space-y-3">
          {amount !== undefined && <p className="text-sm text-slate-500">Amount: <span className="text-lg font-bold text-navy-800 dark:text-white">{kes(amount)}</span></p>}
          <Field label="M-Pesa phone number"><Input type="tel" value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="0712 345 678" autoComplete="tel" /></Field>
          <Button type="submit" loading={busy} className="w-full"><Smartphone className="h-4 w-4" />{label}</Button>
          {pay && ["failed", "cancelled", "timeout"].includes(pay.status) && <p className="flex items-center gap-1 text-sm text-red-600"><XCircle className="h-4 w-4" />Payment {pay.status}. You can try again.</p>}
        </form>
      ) : (
        <div className="rounded-2xl border border-electric-200 bg-electric-50 p-5 text-center dark:border-electric-500/30 dark:bg-electric-500/10">
          <Spinner className="mx-auto h-8 w-8" />
          <p className="mt-3 font-semibold">Check your phone</p>
          <p className="text-sm text-slate-600 dark:text-slate-300">Enter your M-Pesa PIN on the prompt sent to {phone}. We'll confirm automatically.</p>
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
