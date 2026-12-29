"use client";
import { Lines, Bars, MoneyChart } from "@/components/Charts";
import MpesaDashboard from "@/components/MpesaDashboard";
import MpesaSettings from "@/components/MpesaSettings";
import { CashUp, OverdueInvoices, ProfitByArea, ReceiptCell, StatementCheck } from "@/components/finance/MoneyTools";
import { SamplesNote } from "@/components/ops/Insights";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { Badge, Button, Card, DemoBadge, Loading, Stat, Table, ErrorState } from "@/components/ui";
import { download } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt, kes, money } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { Percent, TrendingUp, Wallet, XCircle } from "lucide-react";

const day = (d: string) => (d ? new Date(`${String(d).slice(0, 10)}T12:00:00`).toLocaleDateString("en-KE", { day: "numeric", month: "short", year: "numeric" }) : "—");

function Overview() {
  const { data: s, error: sError } = useApi<any>("/payments/summary/");
  const { can } = useAuth();
  const { data: cf } = useApi<any>(can("finance.view") ? "/payments/cash-flow/" : null);
  if (sError) return <ErrorState error={sError} />;
  if (!s) return <Loading />;
  return (
    <div className="space-y-6">
      <div className="flex justify-end gap-2"><DemoBadge show={s.has_demo_data} /><Button variant="outline" onClick={() => download("/payments/statement/?export=1", "income-statement.csv")}>Income statement CSV</Button><Button variant="outline" onClick={() => download("/payments/statement/?export=pdf&format_type=pdf", "income-statement.pdf")}>PDF</Button></div>
      <SamplesNote s={s.samples} />
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat icon={Wallet} label="Revenue (30d)" value={money(s.revenue)} hint={<>Today {money(s.daily_collections)}</>} />
        <Stat icon={TrendingUp} label="MRR" value={money(s.monthly_recurring_revenue)} tone="green" />
        <Stat icon={Percent} label="Payment success rate" value={s.payment_success_rate != null ? `${s.payment_success_rate}%` : "—"} hint={`Failed ${s.failed_payment_rate ?? "—"}%`} />
        <Stat icon={XCircle} label="Net operating income" value={money(s.net_operating_income)} hint={<>Expenses {money(s.expenses)} · Refunds {money(s.refunds)}</>} tone={Number(s.net_operating_income) >= 0 ? "green" : "red"} />
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        {can("finance.view") && <Card title="Cash flow (12 months)"><MoneyChart><Lines data={(cf ?? []).map((r: any) => ({ ...r, inflow: Number(r.inflow), outflow: Number(r.outflow) }))} x="month" ys={[{ key: "inflow", color: "#10B981", name: "Inflow" }, { key: "outflow", color: "#EF4444", name: "Outflow" }]} format={(v) => `${(v / 1000).toFixed(0)}k`} /></MoneyChart></Card>}
        <Card title="Revenue by customer segment"><MoneyChart><Bars data={s.by_segment.map((x: any) => ({ name: x.customer__customer_type, total: Number(x.total) }))} x="name" y="total" format={(v) => `${(v / 1000).toFixed(0)}k`} /></MoneyChart></Card>
        <Card title="Revenue by purpose"><Table rows={s.by_purpose} columns={[{ key: "purpose", label: "Purpose" }, { key: "count", label: "Payments" }, { key: "total", label: "Total", render: (r: any) => money(r.total) }]} /></Card>
        <Card title="Expenses by category"><Table rows={s.expenses_by_category} columns={[{ key: "category", label: "Category" }, { key: "total", label: "Total", render: (r: any) => money(r.total) }]} /></Card>
      </div>
    </div>
  );
}

export default function Finance() {
  const { can } = useAuth();
  return <TabbedPage title="NetPilot Pay & finance" tabs={[
    ...(can("finance.view") ? [{ value: "overview", label: "Overview", render: () => <Overview /> }] : []),
    ...(can("payments.view") ? [{ value: "mpesa-dashboard", label: "M-Pesa", render: () => <MpesaDashboard /> }] : []),
    { value: "payments", label: "Payments", render: () => <ResourcePage title="Payments" endpoint="/payments/payments/" exportPath="/payments/payments/export/"
      filters={[{ name: "status", label: "Status", options: ["pending", "processing", "completed", "failed", "cancelled", "timeout", "refunded", "unmatched"] }, { name: "method", label: "Method", options: ["mpesa_stk", "mpesa_c2b", "wallet", "cash", "bank"] }, { name: "purpose", label: "Purpose", options: ["subscription", "renewal", "hotspot", "installation", "invoice", "marketplace", "academy", "topup"] }]}
      columns={[dateCol("created_at", "Date"), { key: "reference", label: "Reference", render: (p: any) => <span className="font-mono text-xs">{p.reference}</span> }, { key: "mpesa_receipt", label: "M-Pesa", render: (p: any) => <span className="font-mono text-xs">{p.mpesa_receipt || "—"}</span> },
        { key: "customer_account", label: "Account" }, { key: "purpose_label", label: "For" }, { key: "amount", label: "Amount", render: (p: any) => money(p.amount) }, { key: "status", label: "Status", render: (p: any) => <span className="flex gap-1"><Badge>{p.status}</Badge>{p.is_demo && <Badge tone="violet">demo</Badge>}{p.fulfilment_error && <Badge tone="red">fulfilment</Badge>}</span> }]}
      actions={can("payments.manage") ? [{ label: "Re-verify", endpoint: (p: any) => `/payments/payments/${p.id}/verify/`, show: (p: any) => p.status === "processing" },
        { label: "Retry fulfilment", endpoint: (p: any) => `/payments/payments/${p.id}/refulfil/`, show: (p: any) => p.status === "completed" && !!p.fulfilment_error }] : []} /> },
    { value: "manual", label: "Record cash/bank", render: () => <ResourcePage title="Manual payments" subtitle="Cash or bank payments recorded by finance staff — fully audited." endpoint="/payments/payments/?method=cash" createEndpoint="/payments/payments/record_manual/" canCreate={can("finance.manage")} createLabel="Record payment"
      columns={[dateCol("created_at", "Date"), { key: "customer_account", label: "Account" }, { key: "amount", label: "Amount", render: (p: any) => money(p.amount) }, { key: "result_description", label: "Note" }]}
      fields={[{ name: "customer", type: "customer", required: true }, { name: "amount", type: "number", required: true }, { name: "method", type: "select", required: true, options: ["cash", "bank"] }, { name: "reference", required: true, hint: "Bank slip / receipt book number" }, { name: "subscription", label: "Plan to renew", type: "subscription", hint: "Pick a plan to renew it now, or leave it to add the money to the balance." }]} /> },
    ...(can("finance.view") ? [{ value: "cash-up", label: "Cash-up", render: () => <CashUp /> }] : []),
    ...(can("finance.view") ? [{ value: "overdue", label: "Overdue invoices", render: () => <OverdueInvoices /> }] : []),
    ...(can("finance.view") ? [{ value: "profit", label: "Profit by area", render: () => <ProfitByArea /> }] : []),
    { value: "invoices", label: "Invoices", render: () => <ResourcePage title="Invoices" endpoint="/payments/invoices/" canCreate={can("finance.manage")} filters={[{ name: "status", label: "Status", options: ["draft", "issued", "partially_paid", "paid", "overdue", "void"] }]}
      columns={[{ key: "number", label: "Invoice" }, { key: "customer", label: "Customer", render: (i: any) => i.customer_account ? `${i.customer_account} · ${i.customer_name || ""}` : "—" }, { key: "issue_date", label: "Issued", render: (i: any) => day(i.issue_date) }, { key: "due_date", label: "Due", render: (i: any) => day(i.due_date) }, { key: "total", label: "Total", render: (i: any) => money(i.total) }, { key: "balance", label: "Balance", render: (i: any) => money(i.balance) }, statusCol()]}
      actions={[{ label: "Issue", endpoint: (i: any) => `/payments/invoices/${i.id}/issue/`, show: (i: any) => i.status === "draft" && can("finance.manage") }, { label: "PDF", onClick: (i: any) => download(`/payments/invoices/${i.id}/pdf/`, `${i.number}.pdf`) }, { label: "Void", endpoint: (i: any) => `/payments/invoices/${i.id}/void/`, show: (i: any) => i.status !== "void" && can("finance.adjust"), confirm: "Void this invoice?" }]}
      fields={[{ name: "customer", type: "customer", required: true }, { name: "issue_date", type: "date", required: true }, { name: "due_date", type: "date", required: true }, { name: "lines", label: "Items", type: "lines", tax: true, required: true },
        { name: "is_recurring", type: "checkbox" }, { name: "recurrence", type: "select", options: ["month", "quarter", "year"] }, { name: "next_issue_date", type: "date" }, { name: "notes", type: "textarea" }]} /> },
    ...(can("finance.view") ? [{ value: "refunds", label: "Refunds", render: () => <ResourcePage title="Refunds" subtitle="Refunds need approval from a second person." endpoint="/payments/refunds/" canCreate={can("finance.adjust")} filters={[{ name: "status", label: "Status", options: ["requested", "approved", "rejected", "processing", "completed", "failed"] }]}
      columns={[{ key: "payment", label: "Payment" }, { key: "amount", label: "Amount", render: (r: any) => money(r.amount) }, { key: "method", label: "Method" }, { key: "reason", label: "Reason" }, statusCol(), dateCol("created_at", "Requested")]}
      actions={[{ label: "Approve", endpoint: (r: any) => `/payments/refunds/${r.id}/approve/`, show: (r: any) => r.status === "requested" && can("finance.adjust") }, { label: "Reject", endpoint: (r: any) => `/payments/refunds/${r.id}/reject/`, show: (r: any) => r.status === "requested" && can("finance.adjust"), prompt: { field: "notes", label: "Reason" } }]}
      fields={[{ name: "payment", type: "payment", required: true, hint: "Find it by M-Pesa receipt, reference, phone or account" }, { name: "amount", type: "number", required: true }, { name: "method", type: "select", options: ["wallet_credit", "mpesa_reversal", "mpesa_b2c", "manual"] }, { name: "reason", type: "textarea", required: true }]} /> }] : []),
    { value: "wallet", label: "Credit wallet", render: () => <ResourcePage title="Promotional credit ledger" subtitle="Not a stored-value wallet: credits come only from promotions, referrals, loyalty, service credits and audited adjustments." endpoint="/payments/wallet/" canCreate={false}
      columns={[dateCol("created_at", "Date"), { key: "customer", label: "Customer" }, { key: "source", label: "Source", render: (t: any) => <Badge tone="blue">{t.source}</Badge> }, { key: "description", label: "Description" }, { key: "amount", label: "Amount", render: (t: any) => money(t.amount) }, { key: "remaining", label: "Unspent", render: (t: any) => money(t.remaining) }]} /> },
    ...(can("finance.view") ? [{ value: "expenses", label: "Expenses", render: () => <ResourcePage title="Expenses" endpoint="/payments/expenses/" exportPath="/payments/expenses/export/" canCreate={can("expenses.manage") || can("finance.manage")} canEdit={can("expenses.manage") || can("finance.manage")} filters={[{ name: "category", label: "Category", options: ["upstream", "equipment", "power", "rent", "salaries", "transport", "marketing", "licensing", "software", "maintenance", "other"] }]}
      columns={[{ key: "expense_date", label: "Date", render: (e: any) => day(e.expense_date) }, { key: "category", label: "Category", render: (e: any) => <Badge tone="blue">{e.category}</Badge> }, { key: "description", label: "Description" }, { key: "amount", label: "Amount", render: (e: any) => money(e.amount) }, { key: "is_capital", label: "Capex", render: (e: any) => e.is_capital ? "Yes" : "" }, { key: "has_receipt", label: "Receipt", render: (e: any) => <ReceiptCell key={`${e.id}-${e.has_receipt}`} expense={e} /> }]}
      fields={[{ name: "category", type: "select", required: true, options: ["upstream", "equipment", "power", "rent", "salaries", "transport", "marketing", "licensing", "software", "maintenance", "other"] }, { name: "supplier", type: "select", optionsFrom: { endpoint: "/payments/suppliers/", label: "name" } }, { name: "description", required: true }, { name: "amount", type: "number", required: true }, { name: "tax_amount", type: "number" }, { name: "expense_date", type: "date", required: true }, { name: "is_capital", type: "checkbox", label: "Capital expenditure (equipment)" }, { name: "node", type: "select", optionsFrom: { endpoint: "/network/nodes/", label: "name" } }]} /> }] : []),
    ...(can("finance.view") ? [{ value: "suppliers", label: "Suppliers", render: () => <ResourcePage title="Suppliers" endpoint="/payments/suppliers/" canCreate={can("finance.manage")} canEdit={can("finance.manage")} columns={[{ key: "name", label: "Name" }, { key: "category", label: "Category" }, { key: "contact_name", label: "Contact" }, { key: "phone", label: "Phone" }]} fields={[{ name: "name", required: true }, { name: "category" }, { name: "contact_name" }, { name: "phone" }, { name: "email", type: "email" }, { name: "kra_pin" }, { name: "payment_terms" }]} /> }] : []),
    { value: "reconciliation", label: "Reconciliation", render: () => <div className="space-y-6">{can("payments.manage") && <StatementCheck />}<ResourcePage title="Reconciliation runs" subtitle="Re-verifies pending STK payments with Daraja and flags unfulfilled or unmatched transactions." endpoint="/payments/reconciliations/" canCreate={can("payments.manage")} createLabel="Run reconciliation"
      columns={[dateCol("created_at", "Run"), { key: "checked", label: "Checked" }, { key: "matched", label: "Matched" }, { key: "resolved", label: "Resolved" }, { key: "unmatched", label: "Unmatched" }, { key: "discrepancies", label: "Issues", render: (r: any) => r.discrepancies.length ? <Badge tone="red">{r.discrepancies.length}</Badge> : <Badge tone="green">0</Badge> }]}
      fields={[{ name: "days", type: "number", hint: "Look-back window (days)" }]} defaults={{ days: 2 }} /></div> },
    ...(can("payments.view") ? [{ value: "mpesa", label: "M-Pesa settings", render: () => <MpesaSettings /> }] : []),
    ...(can("payments.manage") ? [{ value: "callbacks", label: "M-Pesa callbacks", render: () => <ResourcePage title="Callback log" endpoint="/payments/callbacks/" filters={[{ name: "kind", label: "Kind", options: ["stk", "c2b_validation", "c2b_confirmation", "reversal", "demo"] }]}
      columns={[dateCol("received_at", "Received"), { key: "kind", label: "Kind" }, { key: "token_valid", label: "Token", render: (c: any) => <Badge>{c.token_valid ? "ok" : "rejected"}</Badge> }, { key: "is_duplicate", label: "Duplicate", render: (c: any) => c.is_duplicate ? "Yes" : "" }, { key: "processed", label: "Processed", render: (c: any) => c.processed ? "Yes" : "No" }, { key: "processing_error", label: "Error" }]} /> }] : []),
  ]} />;
}
