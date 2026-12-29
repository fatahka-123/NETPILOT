"use client";
import { AlertTriangle, CheckCircle2, Clock, Coins, RefreshCw, Search, ShieldAlert, XCircle } from "lucide-react";
import { useState } from "react";
import ResourcePage, { dateCol } from "@/components/ResourcePage";
import { Alert, Badge, Button, Card, Loading, Modal, Stat, Table, useToast, ErrorState } from "@/components/ui";
import { post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt, kes, money } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const STATUS_TONE: Record<string, string> = { completed: "green", processing: "blue", pending: "blue", review: "amber",
  failed: "red", cancelled: "slate", timeout: "slate", unmatched: "amber", refunded: "slate", partially_refunded: "slate" };
const PROV: Record<string, [string, string]> = { pending: ["Activating", "blue"], succeeded: ["Active", "green"], simulated: ["Active (demo)", "green"],
  retrying: ["Retrying", "amber"], failed: ["Needs attention", "red"] };
const FLAG_LABELS: Record<string, string> = {
  stuck_awaiting_confirmation: "Awaiting confirmation past the timeout", needs_review: "Need reconciliation (amount or record mismatch)",
  missing_callbacks: "Completed without Safaricom's callback (confirmed by query)", unmatched_paybill: "Paybill payments with an unknown account number",
  activation_retrying: "Paid — internet activation retrying", activation_failed: "Paid — activation needs attention",
  fulfilment_errors: "Paid — delivery error", duplicate_callbacks_30d: "Duplicate callbacks ignored (30 days)",
  unknown_callbacks_30d: "Callbacks for unknown transactions (30 days)", rejected_callbacks_30d: "Rejected callbacks — wrong secret address (30 days)",
};

/** NetPilot Pay & Finance → M-Pesa: collections, payment states, reconciliation and investigation. */
export default function MpesaDashboard() {
  const { can } = useAuth();
  const [env, setEnv] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [open, setOpen] = useState<any>(null);
  const { data: ov, reload, error: ovError } = useApi<any>(`/payments/mpesa-overview/${env ? `?environment=${env}` : ""}`, [env]);
  const qs = new URLSearchParams({ method: "mpesa_stk", ...(env ? { environment: env } : {}), ...(from ? { created_at__gte: from } : {}), ...(to ? { created_at__lte: `${to}T23:59:59` } : {}) }).toString();
  if (ovError) return <ErrorState error={ovError} retry={reload} />;
  if (!ov) return <Loading />;
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end gap-3">
        <label className="text-sm">Environment <select className="input ml-1 w-auto" value={env} onChange={(e) => setEnv(e.target.value)}>
          <option value="">All</option><option value="live">Live</option><option value="sandbox">Sandbox</option><option value="demo">Demo</option></select></label>
        <label className="text-sm">From <input type="date" className="input ml-1 w-auto" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
        <label className="text-sm">To <input type="date" className="input ml-1 w-auto" value={to} onChange={(e) => setTo(e.target.value)} /></label>
        <Button variant="ghost" onClick={reload}><RefreshCw className="h-4 w-4" />Refresh</Button>
        <span className="ml-auto text-xs text-slate-500">Active environment: <Badge tone={ov.environment === "live" ? "green" : "blue"}>{ov.environment}</Badge></span>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {ov.money_visible && <><Stat icon={Coins} label="Collected today" value={money(ov.collected.today)} hint={<>This week {money(ov.collected.this_week)}</>} tone="green" />
        <Stat icon={Coins} label="Collected this month" value={money(ov.collected.this_month)} hint={<>Average payment {money(ov.average_payment)}</>} /></>}
        <Stat icon={CheckCircle2} label="Successful" value={ov.counts.successful} hint={ov.money_visible ? <>Refunds {money(ov.refunds_total)}</> : undefined} tone="green" />
        <Stat icon={Clock} label="Pending" value={ov.counts.pending} hint={`Failed ${ov.counts.failed} · Cancelled ${ov.counts.cancelled} · Timed out ${ov.counts.timed_out}`} tone={ov.counts.pending ? "amber" : "slate"} />
      </div>

      <Card title={<span className="flex items-center gap-2"><ShieldAlert className="h-5 w-5" />Reconciliation</span>}
        subtitle="Anything here needs a look. NetPilot never marks money as received without Safaricom's confirmation.">
        {ov.attention_total === 0 ? <Alert tone="success">Everything reconciles: no stuck, mismatched or unactivated payments.</Alert> : null}
        <div className="mt-3 grid gap-2 sm:grid-cols-2">
          {Object.entries(ov.flags).map(([k, v]: any) => (
            <div key={k} className="flex items-center justify-between rounded-xl border border-slate-200 px-3 py-2 text-sm dark:border-white/10">
              <span>{FLAG_LABELS[k] || k}</span><Badge tone={v ? (k.endsWith("_30d") ? "slate" : "amber") : "green"}>{v}</Badge>
            </div>
          ))}
        </div>
        {ov.recent_problems.length > 0 && <div className="mt-4"><Table rows={ov.recent_problems} onRowClick={(r: any) => setOpen(r)} columns={[
          { key: "reference", label: "Reference", render: (r: any) => <span className="font-mono text-xs">{r.reference}</span> },
          { key: "account", label: "Account" }, { key: "amount", label: "Amount", render: (r: any) => money(r.amount) },
          { key: "status", label: "Status", render: (r: any) => <span className="space-x-1"><Badge tone={STATUS_TONE[r.status]}>{r.status}</Badge>{r.provisioning_status && <Badge tone={PROV[r.provisioning_status]?.[1]}>{PROV[r.provisioning_status]?.[0]}</Badge>}</span> },
          { key: "reason", label: "Why", render: (r: any) => <span className="text-xs">{r.reason}</span> }, dateCol("created_at", "When")]} /></div>}
      </Card>

      <ResourcePage key={qs} title="M-Pesa transactions" subtitle="Search by customer, phone, M-Pesa receipt, reference or checkout ID. Click a row to investigate."
        endpoint={`/payments/payments/?${qs}`} exportPath={can("payments.view") ? `/payments/payments/export/?${qs}` : undefined} onRowClick={(r: any) => setOpen(r)}
        filters={[{ name: "status", label: "Status", options: ["processing", "completed", "review", "failed", "cancelled", "timeout"] },
          { name: "provisioning_status", label: "Activation", options: ["pending", "succeeded", "retrying", "failed"] }]}
        columns={[dateCol("created_at", "Date"), { key: "reference", label: "Reference", render: (r: any) => <span className="font-mono text-xs">{r.reference}</span> },
          { key: "mpesa_receipt", label: "M-Pesa receipt", render: (r: any) => <span className="font-mono text-xs">{r.mpesa_receipt || "—"}</span> },
          { key: "customer_account", label: "Account" }, { key: "phone", label: "Phone" }, { key: "amount", label: "Amount", render: (r: any) => money(r.amount) },
          { key: "status", label: "Payment", render: (r: any) => <Badge tone={STATUS_TONE[r.status]}>{r.status}</Badge> },
          { key: "provisioning_status", label: "Internet", render: (r: any) => r.provisioning_status ? <Badge tone={PROV[r.provisioning_status]?.[1]}>{PROV[r.provisioning_status]?.[0]}</Badge> : "—" },
          { key: "environment", label: "Env", render: (r: any) => <Badge tone={r.environment === "live" ? "green" : "slate"}>{r.environment || "—"}</Badge> }]} />

      <Modal open={!!open} onClose={() => setOpen(null)} title={`Payment ${open?.reference || ""}`} wide>
        {open && <PaymentDetail id={open.id} onChanged={reload} />}
      </Modal>
    </div>
  );
}

function PaymentDetail({ id, onChanged }: { id: number; onChanged: () => void }) {
  const toast = useToast();
  const { can } = useAuth();
  const { data: p, reload, error: pError } = useApi<any>(`/payments/payments/${id}/`);
  const { data: cbs } = useApi<any[]>(can("payments.manage") ? `/payments/payments/${id}/callbacks/` : null);
  const [busy, setBusy] = useState("");
  if (pError) return <ErrorState error={pError} retry={reload} />;
  if (!p) return <Loading />;
  const act = async (a: string, label: string) => {
    setBusy(a);
    try { const r = await post(`/payments/payments/${id}/${a}/`); toast(`${label}: ${r.status || r.provisioning_status || "done"}`); reload(); onChanged(); }
    catch (x: any) { toast(x.message, "error"); }
    setBusy("");
  };
  const row = (k: string, v: any) => <><dt className="text-slate-500">{k}</dt><dd className="text-right">{v ?? "—"}</dd></>;
  return (
    <div className="space-y-4 text-sm">
      <dl className="grid grid-cols-2 gap-y-1">
        {row("Status", <Badge tone={STATUS_TONE[p.status]}>{p.status}</Badge>)}
        {row("Internet activation", p.provisioning_status ? <Badge tone={PROV[p.provisioning_status]?.[1]}>{PROV[p.provisioning_status]?.[0]}</Badge> : "Not applicable")}
        {row("Amount", money(p.amount))}{row("Purpose", p.purpose_label)}{row("Account", p.customer_account)}
        {row("Phone (requested)", p.phone)}{row("Phone (paid from)", p.payer_phone)}{row("Environment", p.environment)}
        {row("M-Pesa receipt", p.mpesa_receipt)}{row("Paid at (M-Pesa)", p.paid_at && dt(p.paid_at))}{row("Verified by", p.verification_method)}
        {row("CheckoutRequestID", <span className="font-mono text-xs">{p.checkout_request_id}</span>)}{row("Result", p.result_description)}
        {p.fulfilment_error && row("Problem", <span className="text-red-600">{p.fulfilment_error}</span>)}
        {p.provisioning_error && row("Activation error", <span className="text-red-600">{p.provisioning_error}</span>)}
        {p.provisioning_next_at && row("Next activation try", dt(p.provisioning_next_at))}
        {row("NetPilot receipt", p.receipt_number)}
      </dl>
      <div className="flex flex-wrap gap-2">
        {["processing", "pending", "timeout"].includes(p.status) && !p.is_demo && can("payments.manage") &&
          <Button size="sm" variant="outline" loading={busy === "verify"} onClick={() => act("verify", "Safaricom says")}><Search className="h-4 w-4" />Check with Safaricom</Button>}
        {p.status === "completed" && ["retrying", "failed"].includes(p.provisioning_status) &&
          <Button size="sm" loading={busy === "retry_activation"} onClick={() => act("retry_activation", "Activation")}><RefreshCw className="h-4 w-4" />Retry activation</Button>}
      </div>
      {p.status === "review" && <Alert tone="warning"><AlertTriangle className="mr-1 inline h-4 w-4" />Nothing was activated. Compare with the M-Pesa statement. If the customer paid, record it under <b>Record cash/bank</b> with the M-Pesa receipt as evidence (audited), or refund the difference.</Alert>}
      {cbs && <Card title="Messages from Safaricom">
        {cbs.length === 0 ? <p className="text-slate-500">No callback received for this payment{p.status === "processing" ? " yet" : ""}.</p> :
          <Table rows={cbs} columns={[dateCol("received_at", "Received"), { key: "kind", label: "Kind" },
            { key: "ok", label: "Outcome", render: (c: any) => c.is_duplicate ? <Badge tone="slate">duplicate ignored</Badge> : !c.token_valid ? <Badge tone="red"><XCircle className="h-3 w-3" />rejected</Badge> : c.processing_error ? <Badge tone="amber">{c.processing_error}</Badge> : <Badge tone="green">processed</Badge> },
            { key: "result", label: "ResultCode", render: (c: any) => `${c.result?.ResultCode ?? "—"} ${c.result?.ResultDesc ?? ""}` }]} />}
      </Card>}
    </div>
  );
}
