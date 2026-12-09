"use client";
import { ask } from "@/components/Dialogs";
import { useState, useEffect } from "react";
import ResourcePage, { dateCol } from "@/components/ResourcePage";
import { Badge, Button, Card, Field, Input, Loading, Modal, Select, Textarea, useToast, ErrorState } from "@/components/ui";
import { post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";

function TicketPanel({ id, close }: { id: number; close: () => void }) {
  const toast = useToast();
  const { can } = useAuth();
  const { data: t, reload, error: tError } = useApi<any>(`/support/tickets/${id}/`);
  const staff = useApi<any>("/accounts/users/?role=support_agent");
  const [body, setBody] = useState("");
  const [internal, setInternal] = useState(false);
  if (tError) return <ErrorState error={tError} retry={reload} />;
  if (!t) return <Loading />;
  const act = async (path: string, data: any = {}) => { try { await post(`/support/tickets/${id}/${path}/`, data); reload(); } catch (e: any) { toast(e.message, "error"); } };
  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <div className="lg:col-span-2">
        <div className="mb-3 flex flex-wrap gap-2"><Badge>{t.status}</Badge><Badge tone="blue">{t.category}</Badge><Badge tone={t.priority === "urgent" ? "red" : t.priority === "high" ? "amber" : "slate"}>{t.priority}</Badge>{t.network_incident && <Badge tone="amber">Linked incident</Badge>}</div>
        <p className="whitespace-pre-line text-sm">{t.description}</p>
        {t.diagnostic_report && <a className="link mt-2 inline-block text-sm" href={`/api/v1/quality/diagnostics/${t.diagnostic_report}/`} target="_blank">View attached diagnostic report</a>}
        <div className="mt-4 max-h-80 space-y-2 overflow-y-auto">{t.messages.map((m: any) => (
          <div key={m.id} className={`rounded-xl p-3 text-sm ${m.is_internal ? "border border-dashed border-amber-300 bg-amber-50 dark:bg-amber-500/10" : m.is_staff ? "bg-electric-50 dark:bg-electric-500/10" : "bg-slate-100 dark:bg-white/5"}`}>
            <p className="text-xs font-semibold">{m.author_name}{m.is_internal && " · internal note"} · {dt(m.created_at)}</p><p className="mt-1 whitespace-pre-line">{m.body}</p></div>))}</div>
        <form className="mt-4 space-y-2" onSubmit={async (e) => { e.preventDefault(); await act("reply", { body, is_internal: internal }); setBody(""); }}>
          <Textarea rows={3} value={body} onChange={(e) => setBody(e.target.value)} placeholder="Reply to customer…" required />
          <div className="flex items-center justify-between"><label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={internal} onChange={(e) => setInternal(e.target.checked)} />Internal note</label><Button type="submit">Send</Button></div>
        </form>
      </div>
      <div className="space-y-4">
        <Card title="Customer"><p className="font-medium">{t.customer_name}</p><p className="text-sm text-slate-500">{t.customer_account}</p>{t.customer && <a className="link text-sm" href={`/admin/customers/${t.customer}`}>Open profile</a>}</Card>
        <Card title="SLA"><p className="text-sm">Response due {dt(t.response_due_at)}</p><p className="text-sm">Resolution due {dt(t.resolution_due_at)}</p><p className="text-sm text-slate-500">First response {dt(t.first_response_at)}</p></Card>
        <Card title="Actions">
          <div className="space-y-2">
            {can("support.assign") && <Field label="Assign to"><Select value={t.assigned_to || ""} onChange={(e) => act("assign", { user: e.target.value })} placeholder="Unassigned" options={(staff.data?.results ?? []).map((u: any) => ({ value: u.id, label: u.full_name || u.email }))} /></Field>}
            <Field label="Status"><Select value={t.status} onChange={async (e) => { const status = e.target.value; let summary = ""; if (status === "resolved") { const s = await ask("Resolution summary", { multiline: true, okLabel: "Mark resolved" }); if (s === null) return; summary = s; } act("set_status", { status, summary }); }} options={["open", "assigned", "in_progress", "awaiting_customer", "escalated", "resolved", "closed"]} /></Field>
            <Button variant="outline" className="w-full" onClick={async () => { const reason = await ask("Escalation reason", { okLabel: "Escalate" }); if (reason !== null) act("escalate", { reason }); }}>Escalate</Button>
            <Button variant="outline" className="w-full" onClick={() => act("request_technician")}>Create technician job</Button>
            <Button variant="ghost" className="w-full" onClick={close}>Close panel</Button>
          </div>
        </Card>
      </div>
    </div>
  );
}

export default function Queue() {
  const [open, setOpen] = useState<number | null>(null);
  // Links such as /support-desk?ticket=12 (from Admin → Communications) open that ticket straight away.
  useEffect(() => {
    const id = Number(new URLSearchParams(window.location.search).get("ticket"));
    if (id) setOpen(id);
  }, []);
  return (
    <>
      <ResourcePage title="Ticket queue" endpoint="/support/tickets/" exportPath="/support/tickets/report/" canCreate createLabel="Log ticket for customer" onRowClick={(t: any) => setOpen(t.id)}
        filters={[{ name: "status", label: "Status", options: ["open", "assigned", "in_progress", "awaiting_customer", "escalated", "resolved", "closed"] }, { name: "priority", label: "Priority", options: ["low", "normal", "high", "urgent"] }, { name: "category", label: "Category", options: ["no_internet", "slow", "intermittent", "billing", "installation", "router", "account", "complaint", "hotspot", "security", "other"] }]}
        columns={[{ key: "number", label: "Ticket", render: (t: any) => <span className="font-mono">{t.number}</span> }, { key: "subject", label: "Subject", render: (t: any) => <span><span className="font-medium">{t.subject}</span><span className="block text-xs text-slate-500">{t.customer_name} · {t.channel}</span></span> },
          { key: "priority", label: "Priority", render: (t: any) => <Badge tone={t.priority === "urgent" ? "red" : t.priority === "high" ? "amber" : "slate"}>{t.priority}</Badge> }, { key: "status", label: "Status", render: (t: any) => <Badge>{t.status}</Badge> },
          { key: "assigned_to_name", label: "Agent" }, { key: "resolution_due_at", label: "Due", render: (t: any) => <span className={new Date(t.resolution_due_at) < new Date() && !["resolved", "closed"].includes(t.status) ? "font-semibold text-red-600" : ""}>{dt(t.resolution_due_at)}</span> }, dateCol("created_at", "Opened")]}
        fields={[{ name: "customer", type: "customer", required: true }, { name: "subject", required: true }, { name: "description", type: "textarea", required: true }, { name: "category", type: "select", options: ["no_internet", "slow", "intermittent", "billing", "installation", "router", "account", "relocation", "complaint", "hotspot", "security", "other"] }, { name: "priority", type: "select", options: ["low", "normal", "high", "urgent"] }, { name: "channel", type: "select", options: ["phone", "walk_in", "email", "whatsapp", "sms"] }]} />
      <Modal open={!!open} onClose={() => setOpen(null)} title="Ticket" wide>{open && <TicketPanel id={open} close={() => setOpen(null)} />}</Modal>
    </>
  );
}
