"use client";
import { ask } from "@/components/Dialogs";
import { useParams } from "next/navigation";
import { useState } from "react";
import { AreaSeries } from "@/components/Charts";
import { ResourceForm } from "@/components/ResourcePage";
import { Badge, Button, Card, DemoBadge, Field, Loading, Modal, PageHeader, Table, Tabs, Textarea, useToast, ErrorState } from "@/components/ui";
import { patch, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt, kes } from "@/lib/format";
import { useApi } from "@/lib/hooks";

export default function CustomerDetail() {
  const { id } = useParams<{ id: string }>();
  const { can } = useAuth();
  const toast = useToast();
  const { data: d, loading, reload, error } = useApi<any>(`/customers/customers/${id}/overview/`);
  const docs = useApi<any>(`/customers/documents/?customer=${id}`);
  const [tab, setTab] = useState("overview");
  const [note, setNote] = useState("");
  const [modal, setModal] = useState("");
  if (error && !loading) return <ErrorState error={error} retry={reload} />;
  if (loading || !d) return <Loading />;
  const c = d.customer;
  const act = async (path: string, body: any = {}) => { try { await post(`/customers/customers/${id}/${path}/`, body); toast("Done"); reload(); } catch (e: any) { toast(e.message, "error"); } };
  return (
    <div>
      <PageHeader back="/admin/customers" title={<span className="flex items-center gap-3">{c.name}<Badge>{c.status}</Badge><DemoBadge show={c.is_demo} /></span>} subtitle={`${c.account_number} · ${c.phone} · ${c.email}`}
        actions={can("customers.manage") && <>
          {c.status !== "suspended" ? <Button variant="danger" onClick={async () => { const r = await ask("Reason for suspension", { okLabel: "Suspend" }); if (r) act("suspend", { reason: r }); }}>Suspend</Button> : <Button onClick={() => act("activate")}>Reactivate</Button>}
          <Button variant="outline" onClick={() => setModal("edit")}>Edit</Button></>} />
      <Tabs value={tab} onChange={setTab} tabs={[{ value: "overview", label: "Overview" }, { value: "subs", label: "Subscriptions" }, { value: "payments", label: "Payments" }, { value: "support", label: "Support" }, { value: "equipment", label: "Equipment & locations" }, { value: "comms", label: "Communications" }, { value: "kyc", label: "Identity" }]} />
      {tab === "overview" && <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Account">
          <dl className="space-y-2 text-sm">{[["Type", c.customer_type], ["Business", c.business_name || "—"], ["KYC", c.verification_status], ["Balance", kes(c.account_balance)], ["Churn risk", c.churn_risk != null ? `${c.churn_risk}/100` : "—"], ["Joined", dt(c.created_at)]].map(([k, v]) => <div key={k} className="flex justify-between"><dt className="text-slate-500">{k}</dt><dd className="font-medium">{v}</dd></div>)}</dl>
        </Card>
        <Card className="lg:col-span-2" title="Usage (30 days)" action={<DemoBadge show={d.usage.simulated} label="Simulated" />}>
          <AreaSeries data={d.usage.daily.map((x: any) => ({ ...x, date: x.date.slice(5) }))} x="date" y={["download_gb", "upload_gb"]} format={(v) => `${v}GB`} height={200} />
        </Card>
      </div>}
      {tab === "subs" && <Card><Table rows={d.subscriptions} columns={[{ key: "package_name", label: "Package" }, { key: "status", label: "Status", render: (s: any) => <Badge>{s.status}</Badge> }, { key: "expires_at", label: "Expires", render: (s: any) => dt(s.expires_at) }, { key: "pppoe_username", label: "PPPoE" },
        { key: "x", label: "", render: (s: any) => can("subscriptions.manage") && <div className="flex gap-1">
          {s.status === "active" && <Button size="sm" variant="outline" onClick={async () => { await post(`/subscriptions/subscriptions/${s.id}/suspend/`, { reason: "Admin action" }); reload(); }}>Suspend</Button>}
          {s.status === "suspended" && <Button size="sm" variant="outline" onClick={async () => { try { await post(`/subscriptions/subscriptions/${s.id}/restore/`); reload(); } catch (e: any) { toast(e.message, "error"); } }}>Restore</Button>}
          {can("finance.adjust") && <Button size="sm" variant="ghost" onClick={async () => { const reason = await ask("Reason for activating without payment (recorded)", { okLabel: "Activate" }); if (reason) { try { await post(`/subscriptions/subscriptions/${s.id}/manual_activate/`, { reason }); reload(); } catch (e: any) { toast(e.message, "error"); } } }}>Manual activate</Button>}</div> }]} /></Card>}
      {tab === "payments" && <Card><Table rows={d.payments} columns={[{ key: "created_at", label: "Date", render: (p: any) => dt(p.created_at) }, { key: "reference", label: "Ref" }, { key: "mpesa_receipt", label: "Receipt" }, { key: "amount", label: "Amount", render: (p: any) => kes(p.amount) }, { key: "status", label: "Status", render: (p: any) => <Badge>{p.status}</Badge> }]} /></Card>}
      {tab === "support" && <Card><Table rows={d.tickets} columns={[{ key: "number", label: "Ticket" }, { key: "subject", label: "Subject" }, { key: "status", label: "Status", render: (t: any) => <Badge>{t.status}</Badge> }, { key: "created_at", label: "Opened", render: (t: any) => dt(t.created_at) }]} /></Card>}
      {tab === "equipment" && <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Equipment"><Table rows={d.equipment} columns={[{ key: "equipment_type", label: "Type" }, { key: "make", label: "Make" }, { key: "model", label: "Model" }, { key: "serial_number", label: "Serial" }, { key: "ownership", label: "Ownership" }]} /></Card>
        <Card title="Service locations"><Table rows={d.locations} columns={[{ key: "label", label: "Label" }, { key: "address_line", label: "Address" }, { key: "town", label: "Town" }, { key: "gps_consent", label: "GPS", render: (l: any) => l.gps_consent ? `${l.latitude}, ${l.longitude}` : "No consent" }]} /></Card>
      </div>}
      {tab === "comms" && <Card title="Communication history">
        <form className="mb-4 flex gap-2" onSubmit={async (e) => { e.preventDefault(); await post("/customers/communications/", { customer: id, kind: "note", body: note }); setNote(""); reload(); }}>
          <Textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Log a call, visit or note…" required /><Button type="submit">Add</Button></form>
        <Table rows={d.communications ?? []} columns={[{ key: "kind", label: "Type", render: (n: any) => <Badge tone="blue">{n.kind}</Badge> }, { key: "body", label: "Note" }, { key: "created_at", label: "When", render: (n: any) => dt(n.created_at) }]} />
      </Card>}
      {tab === "kyc" && <Card title="Identity documents" subtitle="Only the last 4 characters of document numbers are stored.">
        <Table rows={docs.data?.results ?? []} columns={[{ key: "document_type", label: "Document" }, { key: "document_number_last4", label: "Last 4" }, { key: "status", label: "Status", render: (x: any) => <Badge>{x.status}</Badge> },
          { key: "file", label: "File", render: (x: any) => <a href={x.file} className="link" target="_blank">View</a> },
          { key: "x", label: "", render: (x: any) => can("customers.verify") && x.status === "pending" && <div className="flex gap-1"><Button size="sm" onClick={async () => { await post(`/customers/documents/${x.id}/review/`, { status: "verified" }); docs.reload(); reload(); }}>Verify</Button><Button size="sm" variant="outline" onClick={async () => { const notes = await ask("Why is this document rejected?", { okLabel: "Reject" }); if (notes === null) return; await post(`/customers/documents/${x.id}/review/`, { status: "rejected", notes }); docs.reload(); }}>Reject</Button></div> }]} />
      </Card>}
      <Modal open={modal === "edit"} onClose={() => setModal("")} title="Edit customer" wide>
        <ResourceForm initial={c} fields={[{ name: "customer_type", type: "select", options: ["residential", "business", "institutional", "hotspot"] }, { name: "status", type: "select", options: ["lead", "pending_installation", "active", "suspended", "expired", "closed"] }, { name: "business_name" }, { name: "kra_pin" },
          { name: "coverage_zone", type: "select", optionsFrom: { endpoint: "/coverage/zones/", label: "name" } }, { name: "partner", type: "select", optionsFrom: { endpoint: "/partners/partners/", label: "business_name" } }, { name: "notes", type: "textarea" }]}
          onSubmit={async (x) => { await patch(`/customers/customers/${id}/`, x); toast("Saved"); setModal(""); reload(); }} />
      </Modal>
    </div>
  );
}
