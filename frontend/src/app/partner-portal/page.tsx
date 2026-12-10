"use client";
import { Copy, Users, Wallet, Wifi } from "lucide-react";
import { useState } from "react";
import { Bars, MoneyChart } from "@/components/Charts";
import ResourcePage, { dateCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { Alert, Badge, Button, Card, Field, Input, Loading, Select, Stat, Table, Textarea, useToast } from "@/components/ui";
import { download, post } from "@/lib/api";
import { dt, kes, money } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { STAFF_ROLES, useAuth } from "@/lib/auth";

function Overview() {
  const { data, error, loading } = useApi<any>("/partners/partners/dashboard/");
  const { user } = useAuth();
  const toast = useToast();
  if (loading) return <Loading />;
  if (error) return user && STAFF_ROLES.includes(user.role)
    ? <Alert tone="info">This is the portal partners see. As staff you manage partners in <a className="link" href="/admin/partners">Admin → Partners & resellers</a>.</Alert>
    : <Alert tone="info">No partner profile is linked to your login. <a className="link" href="/partners">Apply to become a partner</a>.</Alert>;
  const p = data.partner;
  return (
    <div className="space-y-6">
      {p.status !== "active" && <Alert tone="warning">Your application is <b>{p.status}</b>. Our team will review it and contact you.</Alert>}
      <div className="grid gap-4 sm:grid-cols-4">
        <Stat icon={Users} label="Customers referred" value={data.customers} hint={`${data.active_customers} active`} />
        <Stat icon={Wallet} label="Commission pending" value={money(data.commission_pending)} tone="amber" />
        <Stat icon={Wallet} label="Commission paid" value={money(data.commission_paid)} tone="green" />
        <Stat icon={Wifi} label="Hotspot locations" value={data.hotspot_locations} />
      </div>
      <Card title="Your referral link" subtitle={`Partner code ${p.partner_code} · ${p.commission_percent}% commission${p.recurring_commission_months ? ` for ${p.recurring_commission_months} months` : ""}`}>
        <div className="flex gap-2"><Input readOnly value={data.referral_link} aria-label="Referral link" /><Button variant="outline" onClick={() => { navigator.clipboard.writeText(data.referral_link); toast("Copied"); }}><Copy className="h-4 w-4" /></Button></div>
      </Card>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Sales by source"><MoneyChart><Bars data={data.sales_by_source.map((s: any) => ({ name: s.source, total: +s.total }))} x="name" y="total" /></MoneyChart></Card>
        <Card title="Lead pipeline"><Table rows={data.leads} columns={[{ key: "stage", label: "Stage", render: (l: any) => <Badge>{l.stage}</Badge> }, { key: "n", label: "Leads" }]} /></Card>
      </div>
    </div>
  );
}

function Refer() {
  const toast = useToast();
  const leads = useApi<any[]>("/partners/partners/my_leads/");
  const [f, setF] = useState<any>({ interest: "residential" });
  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <Card title="Refer a customer">
        <form className="space-y-3" onSubmit={async (e) => { e.preventDefault(); try { await post("/partners/partners/refer/", f); toast("Lead submitted — sales will follow up"); setF({ interest: "residential" }); leads.reload(); } catch (x: any) { toast(x.message, "error"); } }}>
          <Field label="Name"><Input value={f.name || ""} onChange={(e) => setF({ ...f, name: e.target.value })} required /></Field>
          <Field label="Phone"><Input type="tel" value={f.phone || ""} onChange={(e) => setF({ ...f, phone: e.target.value })} required /></Field>
          <Field label="Business name (optional)"><Input value={f.business_name || ""} onChange={(e) => setF({ ...f, business_name: e.target.value })} /></Field>
          <Field label="Interest"><Select value={f.interest} onChange={(e) => setF({ ...f, interest: e.target.value })} options={["residential", "business", "hotspot", "smart_home", "cctv", "institution"]} /></Field>
          <Field label="Address / landmark"><Input value={f.address || ""} onChange={(e) => setF({ ...f, address: e.target.value })} /></Field>
          <Field label="Notes"><Textarea value={f.notes || ""} onChange={(e) => setF({ ...f, notes: e.target.value })} /></Field>
          <Button type="submit" className="w-full">Submit lead</Button>
        </form>
      </Card>
      <Card className="lg:col-span-2" title="My leads"><Table rows={leads.data ?? []} columns={[{ key: "name", label: "Name" }, { key: "phone", label: "Phone" }, { key: "interest", label: "Interest" }, { key: "stage", label: "Stage", render: (l: any) => <Badge>{l.stage}</Badge> }, { key: "created_at", label: "Submitted", render: (l: any) => dt(l.created_at) }]} /></Card>
    </div>
  );
}

export default function PartnerPortal() {
  return <TabbedPage title="Partner dashboard" tabs={[
    { value: "overview", label: "Overview", render: () => <Overview /> },
    { value: "refer", label: "Refer customers", render: () => <Refer /> },
    { value: "commissions", label: "Commissions", render: () => <ResourcePage title="Commissions" endpoint="/partners/commissions/" filters={[{ name: "status", label: "Status", options: ["pending", "approved", "paid", "reversed"] }]}
      extraHeader={<Button variant="outline" onClick={() => download("/partners/commissions/statement/?format_type=pdf", "commission-statement.pdf")}>Statement (PDF)</Button>}
      columns={[dateCol("created_at", "Date"), { key: "source", label: "Source" }, { key: "base_amount", label: "Sale", render: (c: any) => money(c.base_amount) }, { key: "percent", label: "%" }, { key: "amount", label: "Commission", render: (c: any) => money(c.amount) }, { key: "status", label: "Status", render: (c: any) => <Badge>{c.status}</Badge> }]} /> },
    { value: "settlements", label: "Payouts", render: () => <ResourcePage title="Settlements" endpoint="/partners/settlements/" columns={[{ key: "period_start", label: "From" }, { key: "period_end", label: "To" }, { key: "total", label: "Total", render: (s: any) => money(s.total) }, { key: "status", label: "Status", render: (s: any) => <Badge>{s.status}</Badge> }, { key: "payout_reference", label: "Reference" }]} /> },
    { value: "hotspots", label: "My hotspots", render: () => <ResourcePage title="Hotspot locations" endpoint="/hotspot/locations/" columns={[{ key: "name", label: "Location" }, { key: "venue_type", label: "Venue" }, { key: "status", label: "Status", render: (h: any) => <Badge>{h.status}</Badge> }, { key: "address", label: "Address" }]} /> },
    { value: "training", label: "Training & materials", render: () => <ResourcePage title="Training materials" endpoint="/partners/training/" columns={[{ key: "title", label: "Title" }, { key: "description", label: "Description" }, { key: "file", label: "", render: (t: any) => t.file ? <a className="link" href={t.file} target="_blank">Download</a> : t.video_url ? <a className="link" href={t.video_url} target="_blank">Watch</a> : null }]} /> },
  ]} />;
}
