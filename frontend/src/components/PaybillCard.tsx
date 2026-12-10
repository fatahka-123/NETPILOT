"use client";
import { Copy, Smartphone } from "lucide-react";
import { useState } from "react";
import { Alert, Badge, Button, Card, Field, Input, useToast } from "@/components/ui";
import { post } from "@/lib/api";
import { dt, kes, money } from "@/lib/format";
import { useApi } from "@/lib/hooks";

/** "Pay by M-Pesa Paybill" — the customer's unique account number and how account-number payments renew service. */
export default function PaybillCard({ compact = false, onPaid }: { compact?: boolean; onPaid?: () => void }) {
  const toast = useToast();
  const { data, reload } = useApi<any>("/payments/paybill/");
  const [amount, setAmount] = useState("");
  const [busy, setBusy] = useState(false);
  if (!data) return null;
  const copy = (v: string) => { navigator.clipboard?.writeText(v); toast("Copied"); };
  return (
    <Card title={<span className="flex items-center gap-2"><Smartphone className="h-5 w-5 text-electric-500" />Pay by M-Pesa Paybill</span>}
      action={data.mode === "demo" && <Badge tone="amber">Demo mode</Badge>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="rounded-xl bg-slate-50 p-3 dark:bg-white/5">
          <p className="text-xs text-slate-500">{data.payment_type === "Till" ? "Till number" : "Business (Paybill) number"}</p>
          <p className="font-mono text-xl font-bold">{data.business_number || "—"}</p>
          {data.business_number && data.account_name && <p className="text-xs text-slate-500">{data.account_name}</p>}
          {!data.business_number && <p className="text-xs text-slate-500">Shown once the M-Pesa Paybill is connected.</p>}
        </div>
        <div className="rounded-xl bg-electric-50 p-3 dark:bg-electric-500/10">
          <p className="text-xs text-slate-500">Your account number</p>
          <p className="flex items-center gap-2 font-mono text-xl font-bold text-electric-700 dark:text-electric-300">{data.account_number}
            <button aria-label="Copy account number" onClick={() => copy(data.account_number)}><Copy className="h-4 w-4" /></button></p>
        </div>
      </div>
      {data.subscription && (
        <p className="mt-3 text-sm">
          {data.subscription.package} · {kes(data.subscription.price)} · <Badge>{data.subscription.status}</Badge>
          {data.subscription.expires_at && <span className="text-slate-500"> · {data.subscription.status === "active" ? "renews" : "expired"} {dt(data.subscription.expires_at)}</span>}
        </p>
      )}
      <p className="mt-1 text-sm">Account balance: <b>{money(data.account_balance)}</b>{data.amount_to_renew != null && <> · Pay <b>{kes(data.amount_to_renew)}</b> to renew</>}</p>
      {!compact && <>
        <ol className="mt-3 list-decimal space-y-0.5 pl-5 text-sm text-slate-600 dark:text-slate-300">{data.steps.map((s: string) => <li key={s}>{s}</li>)}</ol>
        <p className="mt-2 text-xs text-slate-500">{data.how_it_works}</p>
      </>}
      {data.mode === "demo" && (
        <Alert tone="warning" className="mt-4">
          <b>Demo mode:</b> no real M-Pesa. Simulate a customer paying this account number on Paybill:
          <form className="mt-2 flex gap-2" onSubmit={async (e) => {
            e.preventDefault(); setBusy(true);
            try { const r = await post("/payments/paybill/simulate/", { amount }); toast(`Payment ${r.receipt} received`); setAmount(""); reload(); onPaid?.(); }
            catch (x: any) { toast(x.message, "error"); }
            setBusy(false);
          }}>
            <Field label="Amount (KES)" className="flex-1"><Input type="number" min={1} value={amount} onChange={(e) => setAmount(e.target.value)} placeholder={data.amount_to_renew || "1000"} required /></Field>
            <Button type="submit" loading={busy} className="self-end">Simulate Paybill payment</Button>
          </form>
        </Alert>
      )}
    </Card>
  );
}
