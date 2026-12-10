"use client";
import { ask } from "@/components/Dialogs";
import { useState } from "react";
import PaymentFlow from "@/components/PaymentFlow";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { Button, Input, Modal, useToast } from "@/components/ui";
import { get, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt, kes, money } from "@/lib/format";

function Inquiries() {
  const [open, setOpen] = useState<any>(null);
  const [body, setBody] = useState("");
  return <>
    <ResourcePage title="Messages" endpoint="/market/inquiries/" onRowClick={(i: any) => setOpen(i)} columns={[{ key: "subject", label: "Subject" }, { key: "messages", label: "Messages", render: (i: any) => i.messages.length }, dateCol("created_at", "Started")]} />
    <Modal open={!!open} onClose={() => setOpen(null)} title={open?.subject || ""}>{open && <div>
      <div className="max-h-72 space-y-2 overflow-y-auto">{open.messages.map((m: any) => <div key={m.id} className="rounded-lg bg-slate-100 p-2 text-sm dark:bg-white/5"><p>{m.body}</p><p className="text-xs text-slate-500">{dt(m.created_at)}</p></div>)}</div>
      <form className="mt-3 flex gap-2" onSubmit={async (e) => { e.preventDefault(); await post(`/market/inquiries/${open.id}/reply/`, { body }); setBody(""); setOpen(await get(`/market/inquiries/${open.id}/`)); }}><Input value={body} onChange={(e) => setBody(e.target.value)} required aria-label="Reply" /><Button type="submit">Send</Button></form>
    </div>}</Modal>
  </>;
}

export default function Orders() {
  const { user } = useAuth();
  const toast = useToast();
  const [paying, setPaying] = useState<any>(null);
  return <>
    <TabbedPage title="My orders & quotes" tabs={[
      { value: "orders", label: "Orders", render: () => <ResourcePage title="Orders" endpoint={`/market/orders/?buyer=${user?.id ?? ""}`} filters={[{ name: "status", label: "Status", options: ["pending_payment", "paid", "processing", "shipped", "delivered", "cancelled", "disputed"] }]}
        columns={[{ key: "number", label: "Order" }, { key: "vendor_name", label: "Vendor" }, { key: "items", label: "Items", render: (o: any) => o.items.map((i: any) => `${i.quantity}× ${i.name}`).join(", ") }, { key: "total", label: "Total", render: (o: any) => money(o.total) }, statusCol(), { key: "tracking_reference", label: "Tracking" }, dateCol("created_at", "Placed")]}
        actions={[{ label: "Pay", onClick: (o: any) => setPaying(o), show: (o: any) => o.status === "pending_payment" },
          { label: "Confirm delivery", endpoint: (o: any) => `/market/orders/${o.id}/confirm_delivery/`, show: (o: any) => ["shipped", "processing", "paid"].includes(o.status), confirm: "Confirm you received this order? Payment will be released to the vendor." },
          { label: "Cancel", endpoint: (o: any) => `/market/orders/${o.id}/cancel/`, show: (o: any) => ["pending_payment", "paid"].includes(o.status), confirm: "Cancel this order?" },
          { label: "Open dispute", onClick: async (o: any) => { const d = await ask("Describe the problem", { multiline: true, okLabel: "Open dispute" }); if (!d) return; try { await post("/market/disputes/", { order: o.id, reason: "other", description: d }); toast("Dispute opened"); } catch (e: any) { toast(e.message, "error"); } }, show: (o: any) => ["paid", "processing", "shipped", "delivered"].includes(o.status) }]} /> },
      { value: "quotes", label: "Quotes", render: () => <ResourcePage title="Quote requests" endpoint="/market/quotes/" columns={[{ key: "details", label: "Request" }, { key: "quantity", label: "Qty" }, statusCol(), { key: "quoted_amount", label: "Quote", render: (q: any) => q.quoted_amount ? kes(q.quoted_amount) : "—" }, { key: "vendor_notes", label: "Vendor notes" }, { key: "valid_until", label: "Valid until" }]}
        actions={[{ label: "Accept & order", endpoint: (q: any) => `/market/quotes/${q.id}/accept/`, show: (q: any) => q.status === "quoted" && q.buyer === user?.id, prompt: { field: "delivery_address", label: "Delivery address" } }]} /> },
      { value: "messages", label: "Messages", render: () => <Inquiries /> },
      { value: "disputes", label: "Disputes", render: () => <ResourcePage title="Disputes" endpoint="/market/disputes/" columns={[{ key: "order", label: "Order" }, { key: "description", label: "Issue" }, statusCol(), { key: "resolution", label: "Resolution" }]} /> },
    ]} />
    <Modal open={!!paying} onClose={() => setPaying(null)} title={`Pay for order ${paying?.number}`}>{paying && <PaymentFlow amount={paying.total} start={(phone) => post(`/market/orders/${paying.id}/pay/`, { phone })} onDone={() => setPaying(null)} />}</Modal>
  </>;
}
