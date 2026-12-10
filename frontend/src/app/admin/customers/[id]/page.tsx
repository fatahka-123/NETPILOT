"use client";
import { ask } from "@/components/Dialogs";
import { useParams } from "next/navigation";
import { useState } from "react";
import { ResourceForm } from "@/components/ResourcePage";
import { CustomerProfile } from "@/components/ops/Customers";
import { Badge, Button, Card, Table, Textarea, useToast } from "@/components/ui";
import { patch, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";

/** The customer page: Fast-Hotspot-style profile and history tabs, plus NetPilot's subscriptions, support,
 *  equipment, notes, identity (KYC) and account settings. */
export default function CustomerDetail() {
  const { id } = useParams<{ id: string }>();
  const { can } = useAuth();
  const toast = useToast();
  const { data: d, reload } = useApi<any>(`/customers/customers/${id}/overview/`);
  const docs = useApi<any>(`/customers/documents/?customer=${id}`);
  const [note, setNote] = useState("");
  const c = d?.customer;
  const act = async (path: string, body: any = {}) => { try { await post(`/customers/customers/${id}/${path}/`, body); toast("Done"); reload(); } catch (e: any) { toast(e.message, "error"); } };
  const wait = <p className="text-sm text-slate-500">Loading…</p>;
  const extraTabs = [
    { value: "subs", label: "Subscriptions", render: () => !d ? wait : <Card><Table rows={d.subscriptions} columns={[{ key: "package_name", label: "Package" }, { key: "status", label: "Status", render: (s: any) => <Badge>{s.status}</Badge> }, { key: "expires_at", label: "Expires", render: (s: any) => dt(s.expires_at) }, { key: "pppoe_username", label: "PPPoE" },
      { key: "x", label: "", render: (s: any) => can("subscriptions.manage") && <div className="flex gap-1">
        {s.status === "active" && <Button size="sm" variant="outline" onClick={async () => { const r = await ask("Reason for suspending", { okLabel: "Suspend" }); if (r) { await post(`/subscriptions/subscriptions/${s.id}/suspend/`, { reason: r }); reload(); } }}>Suspend</Button>}
        {s.status === "suspended" && <Button size="sm" variant="outline" onClick={async () => { try { await post(`/subscriptions/subscriptions/${s.id}/restore/`); reload(); } catch (e: any) { toast(e.message, "error"); } }}>Restore</Button>}
        {can("finance.adjust") && <Button size="sm" variant="ghost" onClick={async () => { const reason = await ask("Reason for activating without payment (recorded)", { okLabel: "Activate" }); if (reason) { try { await post(`/subscriptions/subscriptions/${s.id}/manual_activate/`, { reason }); reload(); } catch (e: any) { toast(e.message, "error"); } } }}>Manual activate</Button>}</div> }]} /></Card> },
    { value: "support", label: "Support", render: () => !d ? wait : <Card><Table rows={d.tickets} columns={[{ key: "number", label: "Ticket" }, { key: "subject", label: "Subject" }, { key: "status", label: "Status", render: (t: any) => <Badge>{t.status}</Badge> }, { key: "created_at", label: "Opened", render: (t: any) => dt(t.created_at) }]} /></Card> },
    { value: "equipment", label: "Equipment", render: () => !d ? wait : <div className="grid gap-6 lg:grid-cols-2">
      <Card title="Equipment"><Table rows={d.equipment} columns={[{ key: "equipment_type", label: "Type" }, { key: "make", label: "Make" }, { key: "model", label: "Model" }, { key: "serial_number", label: "Serial" }, { key: "ownership", label: "Ownership" }]} /></Card>
      <Card title="Service locations"><Table rows={d.locations} columns={[{ key: "label", label: "Label" }, { key: "address_line", label: "Address" }, { key: "town", label: "Town" }, { key: "gps_consent", label: "GPS", render: (l: any) => l.gps_consent ? `${l.latitude}, ${l.longitude}` : "No consent" }]} /></Card></div> },
    { value: "notes", label: "Notes & calls", render: () => !d ? wait : <Card title="Calls, visits and notes">
      <form className="mb-4 flex gap-2" onSubmit={async (e) => { e.preventDefault(); await post("/customers/communications/", { customer: id, kind: "note", body: note }); setNote(""); reload(); }}>
        <Textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Log a call, visit or note…" required /><Button type="submit">Add</Button></form>
      <Table rows={d.communications ?? []} columns={[{ key: "kind", label: "Type", render: (n: any) => <Badge tone="blue">{n.kind}</Badge> }, { key: "body", label: "Note" }, { key: "created_at", label: "When", render: (n: any) => dt(n.created_at) }]} /></Card> },
    { value: "kyc", label: "Identity", render: () => <Card title="Identity documents" subtitle="Only the last 4 characters of document numbers are stored.">
      <Table rows={docs.data?.results ?? []} columns={[{ key: "document_type", label: "Document" }, { key: "document_number_last4", label: "Last 4" }, { key: "status", label: "Status", render: (x: any) => <Badge>{x.status}</Badge> },
        { key: "file", label: "File", render: (x: any) => <a href={x.file} className="link" target="_blank">View</a> },
        { key: "x", label: "", render: (x: any) => can("customers.verify") && x.status === "pending" && <div className="flex gap-1"><Button size="sm" onClick={async () => { await post(`/customers/documents/${x.id}/review/`, { status: "verified" }); docs.reload(); reload(); }}>Verify</Button><Button size="sm" variant="outline" onClick={async () => { const notes = await ask("Why is this document rejected?", { okLabel: "Reject" }); if (notes === null) return; await post(`/customers/documents/${x.id}/review/`, { status: "rejected", notes }); docs.reload(); }}>Reject</Button></div> }]} /></Card> },
    { value: "account", label: "Account settings", render: () => !c ? wait : <Card title="Account settings" subtitle={`Type ${c.customer_type} · KYC ${c.verification_status}${c.churn_risk != null ? ` · churn risk ${c.churn_risk}/100` : ""}`}
      action={can("customers.manage") && (c.status !== "suspended" ? <Button size="sm" variant="danger" onClick={async () => { const r = await ask("Reason for suspension", { okLabel: "Suspend" }); if (r) act("suspend", { reason: r }); }}>Suspend account</Button> : <Button size="sm" onClick={() => act("activate")}>Reactivate</Button>)}>
      {can("customers.manage") ? <ResourceForm initial={c} fields={[{ name: "customer_type", type: "select", options: ["residential", "business", "institutional", "hotspot"] }, { name: "status", type: "select", options: ["lead", "pending_installation", "active", "suspended", "expired", "closed"] }, { name: "business_name" }, { name: "kra_pin" },
        { name: "coverage_zone", type: "select", optionsFrom: { endpoint: "/coverage/zones/", label: "name" } }, { name: "partner", type: "select", optionsFrom: { endpoint: "/partners/partners/", label: "business_name" } }]}
        onSubmit={async (x) => { await patch(`/customers/customers/${id}/`, x); toast("Saved"); reload(); }} /> : <p className="text-sm text-slate-500">Read only.</p>}
    </Card> },
  ];
  return <CustomerProfile id={id} extraTabs={extraTabs} />;
}
