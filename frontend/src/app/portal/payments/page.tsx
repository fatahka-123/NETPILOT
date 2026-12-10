"use client";
import { Download } from "lucide-react";
import { useState } from "react";
import PaymentFlow from "@/components/PaymentFlow";
import { Badge, Button, Card, Field, Input, Modal, PageHeader, Stat, Table, Tabs, useToast } from "@/components/ui";
import { download, post } from "@/lib/api";
import { date, dt, kes, money } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import PaybillCard from "@/components/PaybillCard";
import { Gift, Receipt, Wallet } from "lucide-react";

export default function Payments() {
  const toast = useToast();
  const [tab, setTab] = useState("payments");
  const pays = useApi<any>("/payments/payments/");
  const receipts = useApi<any>("/payments/receipts/");
  const invoices = useApi<any>("/payments/invoices/");
  const wallet = useApi<any>("/payments/wallet/balance/");
  const ledger = useApi<any>("/payments/wallet/");
  const [payInvoice, setPayInvoice] = useState<any>(null);
  const [topup, setTopup] = useState(false);
  const [amount, setAmount] = useState("500");
  const outstanding = (invoices.data?.results ?? []).filter((i: any) => ["issued", "partially_paid", "overdue"].includes(i.status));

  return (
    <div>
      <PageHeader title="Payments & bills" actions={<Button onClick={() => setTopup(true)}>Top up account</Button>} />
      <div className="mb-6 grid gap-4 sm:grid-cols-3">
        <Stat icon={Receipt} label="Outstanding invoices" value={money(outstanding.reduce((s: number, i: any) => s + Number(i.balance), 0))} tone={outstanding.length ? "amber" : "green"} />
        <Stat icon={Gift} label="Promotional credit" value={money(wallet.data?.balance)} hint={wallet.data?.note} />
        <Stat icon={Wallet} label="Payments made" value={pays.data?.count ?? "—"} />
      </div>
      <div className="mb-6"><PaybillCard onPaid={() => pays.reload()} /></div>
      <Tabs value={tab} onChange={setTab} tabs={[{ value: "payments", label: "Payment history" }, { value: "receipts", label: "Receipts" }, { value: "invoices", label: "Invoices" }, { value: "credit", label: "Credit history" }]} />
      <Card>
        {tab === "payments" && <Table rows={pays.data?.results ?? []} columns={[
          { key: "created_at", label: "Date", render: (p: any) => dt(p.created_at) }, { key: "purpose_label", label: "For" },
          { key: "amount", label: "Amount", render: (p: any) => money(p.amount) }, { key: "mpesa_receipt", label: "M-Pesa ref", render: (p: any) => <span className="font-mono">{p.mpesa_receipt || "—"}</span> },
          { key: "status", label: "Status", render: (p: any) => <span className="flex flex-wrap gap-1"><Badge tone={({ completed: "green", review: "amber", failed: "red" } as any)[p.status]}>{p.status === "review" ? "being checked" : p.status === "processing" ? "awaiting PIN" : p.status}</Badge>
            {p.status === "completed" && p.provisioning_status === "retrying" && <Badge tone="amber">switching on…</Badge>}
            {(p.is_demo || p.environment === "sandbox") && <Badge tone="violet">{p.environment === "sandbox" ? "test" : "demo"}</Badge>}</span> },
          { key: "receipt_number", label: "Receipt", render: (p: any) => p.receipt_number ? <Button size="sm" variant="ghost" onClick={() => {
            const r = (receipts.data?.results ?? []).find((x: any) => x.number === p.receipt_number);
            if (r) download(`/payments/receipts/${r.id}/pdf/`, `${r.number}.pdf`);
          }}><Download className="h-4 w-4" /></Button> : "—" }]} />}
        {tab === "receipts" && <Table rows={receipts.data?.results ?? []} columns={[
          { key: "number", label: "Receipt" }, { key: "created_at", label: "Date", render: (r: any) => dt(r.created_at) }, { key: "description", label: "Description" },
          { key: "amount", label: "Amount", render: (r: any) => money(r.amount) },
          { key: "x", label: "", render: (r: any) => <Button size="sm" variant="outline" onClick={() => download(`/payments/receipts/${r.id}/pdf/`, `${r.number}.pdf`)}><Download className="h-4 w-4" />PDF</Button> }]} />}
        {tab === "invoices" && <Table rows={invoices.data?.results ?? []} empty="No invoices — prepaid purchases have receipts." columns={[
          { key: "number", label: "Invoice" }, { key: "issue_date", label: "Issued", render: (i: any) => date(i.issue_date) }, { key: "due_date", label: "Due", render: (i: any) => date(i.due_date) },
          { key: "total", label: "Total", render: (i: any) => money(i.total) }, { key: "balance", label: "Balance", render: (i: any) => money(i.balance) }, { key: "status", label: "Status", render: (i: any) => <Badge>{i.status}</Badge> },
          { key: "x", label: "", render: (i: any) => <div className="flex gap-2"><Button size="sm" variant="outline" onClick={() => download(`/payments/invoices/${i.id}/pdf/`, `${i.number}.pdf`)}>PDF</Button>
            {Number(i.balance) > 0 && <Button size="sm" onClick={() => setPayInvoice(i)}>Pay</Button>}</div> }]} />}
        {tab === "credit" && <Table rows={ledger.data?.results ?? []} columns={[
          { key: "created_at", label: "Date", render: (t: any) => dt(t.created_at) }, { key: "source", label: "Source", render: (t: any) => <Badge tone="blue">{t.source}</Badge> },
          { key: "description", label: "Description" }, { key: "amount", label: "Amount", render: (t: any) => <span className={Number(t.amount) < 0 ? "text-red-600" : "text-emerald-600"}>{money(t.amount)}</span> },
          { key: "expires_at", label: "Expires", render: (t: any) => date(t.expires_at) }]} />}
      </Card>
      <Card className="mt-6" title="Billing question?"><p className="text-sm text-slate-500">If a charge looks wrong, open a billing ticket and we'll review it.</p><Button className="mt-3" variant="outline" href={`${typeof window !== "undefined" && window.location.pathname.startsWith("/business") ? "/business" : "/portal"}/support?category=billing`}>Request billing clarification</Button></Card>

      <Modal open={!!payInvoice} onClose={() => { setPayInvoice(null); invoices.reload(); }} title={`Pay ${payInvoice?.number}`}>
        {payInvoice && <PaymentFlow amount={payInvoice.balance} start={(phone) => post("/payments/payments/pay/", { phone, purpose: "invoice", invoice: payInvoice.id })} onDone={() => { toast("Invoice paid"); invoices.reload(); pays.reload(); }} />}
      </Modal>
      <Modal open={topup} onClose={() => { setTopup(false); pays.reload(); }} title="Top up account">
        <Field label="Amount (KES)"><Input type="number" min={10} value={amount} onChange={(e) => setAmount(e.target.value)} /></Field>
        <div className="mt-4"><PaymentFlow amount={amount} start={(phone) => post("/payments/payments/pay/", { phone, purpose: "topup", amount })} onDone={() => pays.reload()} /></div>
      </Modal>
    </div>
  );
}
