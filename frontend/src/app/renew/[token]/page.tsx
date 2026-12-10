"use client";
/** One-tap renew from an SMS: see the plan, pay by M-Pesa — no login needed. */
import { CheckCircle2, Smartphone, Wifi } from "lucide-react";
import { useParams } from "next/navigation";
import { useState } from "react";
import { Alert, Button, Field, Input, Loading, Spinner } from "@/components/ui";
import { get, post } from "@/lib/api";
import { kes } from "@/lib/format";
import { useApi, usePoll } from "@/lib/hooks";

export default function Renew() {
  const { token } = useParams<{ token: string }>();
  const { data, loading, error } = useApi<any>(`/ops/renew/${token}/`);
  const [phone, setPhone] = useState("");
  const [pay, setPay] = useState<any>(null);
  const [state, setState] = useState<"form" | "wait" | "done">("form");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  usePoll(async () => {
    if (!pay) return true;
    const s = await get(`/ops/renew/${token}/payments/${pay.payment_id}/`).catch(() => null);
    if (!s) return false;
    if (s.status === "completed") { setState("done"); setMsg(s.expires_at ? `Your plan now runs until ${new Date(s.expires_at).toLocaleString("en-KE")}.` : ""); return true; }
    if (["failed", "cancelled", "timeout"].includes(s.status)) { setState("form"); setMsg(`${s.reason || "Payment not completed."} No money was taken — try again.`); return true; }
    return false;
  }, 3000, state === "wait");
  if (loading) return <Loading />;
  return (
    <main className="min-h-screen bg-slate-50 px-4 py-10 dark:bg-charcoal-900">
      <div className="mx-auto max-w-md card p-6">
        <div className="mb-4 flex items-center gap-3"><div className="flex h-11 w-11 items-center justify-center rounded-xl bg-electric-500 text-white"><Wifi className="h-6 w-6" /></div><div><h1 className="text-xl font-bold">Renew your internet</h1><p className="text-sm text-slate-500">No login needed</p></div></div>
        {error || !data ? <Alert tone="error">{(error as any)?.message || "This link isn't valid any more. Open the NetPilot app or ask us for a new one."}</Alert> : <>
          <dl className="mb-4 space-y-1 text-sm"><div className="flex justify-between"><dt className="text-slate-500">Name</dt><dd>{data.first_name}</dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">Account</dt><dd>{data.account}</dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">Plan</dt><dd><b>{data.plan}</b></dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">Price</dt><dd><b>{kes(data.price)}</b></dd></div></dl>
          {msg && <Alert tone={state === "done" ? "success" : "warning"} className="mb-3">{msg}</Alert>}
          {state === "form" && <div className="space-y-3">
            <Field label="M-Pesa number" hint={data.phone_hint ? `Leave empty to use ${data.phone_hint}` : undefined}><Input type="tel" value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="0712 345 678" /></Field>
            <Button className="w-full" loading={busy} onClick={async () => { setBusy(true); setMsg(""); try { const r = await post(`/ops/renew/${token}/`, { phone }); setPay(r); setState("wait"); } catch (e: any) { setMsg(e.message); } setBusy(false); }}><Smartphone className="h-4 w-4" />Pay {kes(data.price)} with M-Pesa</Button>
          </div>}
          {state === "wait" && <div className="space-y-2 text-center"><Spinner /><p className="font-semibold">Check your phone</p><p className="text-sm text-slate-500">Enter your M-Pesa PIN. This page updates by itself.</p></div>}
          {state === "done" && <div className="text-center"><CheckCircle2 className="mx-auto h-12 w-12 text-emerald-500" /><p className="mt-2 font-semibold">Paid — you're back online</p></div>}
        </>}
      </div>
    </main>
  );
}
