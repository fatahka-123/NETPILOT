"use client";
import dynamic from "next/dynamic";
import ResourcePage, { dateCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { Badge, Card, Loading, Table, ErrorState } from "@/components/ui";
import { kes, money } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useAuth } from "@/lib/auth";

const CoverageMap = dynamic(() => import("@/components/CoverageMap"), { ssr: false, loading: () => <div className="h-[420px] animate-pulse rounded-2xl bg-slate-100 dark:bg-white/5" /> });

function NetworkMap() {
  const { data, error } = useApi<any>("/coverage/map/");
  if (error) return <ErrorState error={error} />;
  if (!data) return <Loading />;
  const points = [...data.nodes.map((n: any) => ({ lat: +n.latitude, lng: +n.longitude, label: `Node: ${n.name}`, status: n.status })),
    ...data.access_points.map((a: any) => ({ lat: +a.latitude, lng: +a.longitude, label: `AP: ${a.name} (${a.connected_clients} clients)`, status: a.status })),
    ...data.installations.map((i: any) => ({ lat: +i.latitude, lng: +i.longitude, label: `Customer (${i.customer__status})`, status: i.customer__status === "active" ? "online" : "offline" }))];
  return <div className="space-y-4"><CoverageMap zones={data.zones} points={points} height={520} /><p className="text-xs text-slate-500">Precise infrastructure and customer locations are visible only to authorised staff. Customer pins appear only where GPS consent was given.</p></div>;
}

function Expansion() {
  const { data } = useApi<any>("/coverage/expansion/");
  return <Card title="Expansion priorities" subtitle="Ranked by interested households, open leads and planned status."><Table rows={data?.priorities ?? []} columns={[{ key: "zone", label: "Area" }, { key: "status", label: "Status", render: (r: any) => <Badge>{r.status}</Badge> }, { key: "households_interested", label: "Households" }, { key: "open_leads", label: "Leads" }, { key: "priority_score", label: "Score" }]} /></Card>;
}

function LeadStats() {
  const { data } = useApi<any>("/coverage/leads/stats/");
  if (!data) return null;
  return <Card className="mb-4" title="Pipeline"><div className="flex flex-wrap gap-6 text-sm"><span>Total leads <b>{data.total}</b></span><span>Won <b>{data.won}</b></span><span>Conversion <b>{data.conversion_rate ?? "—"}%</b></span>{data.by_stage.filter((s: any) => s.stage !== "won").map((s: any) => <span key={s.stage}>{({ new: "New", contacted: "Contacted", survey: "Survey", quoted: "Quoted", lost: "Lost" } as any)[s.stage] || s.stage} <b>{s.n}</b></span>)}</div></Card>;
}

export default function Sales() {
  const { can } = useAuth();
  return <TabbedPage title="Sales, coverage & expansion" tabs={[
    ...(can("sales.manage") ? [{ value: "leads", label: "Leads", render: () => <><LeadStats /><ResourcePage title="Leads" endpoint="/coverage/leads/" canCreate canEdit filters={[{ name: "stage", label: "Stage", options: ["new", "contacted", "survey", "quoted", "won", "lost"] }, { name: "source", label: "Source", options: ["website", "coverage_check", "referral", "partner", "walk_in", "field", "phone"] }]}
      columns={[{ key: "name", label: "Name", render: (l: any) => <span><span className="font-medium">{l.name}</span><span className="block text-xs text-slate-500">{l.phone}</span></span> }, { key: "interest", label: "Interest" }, { key: "source", label: "Source" }, { key: "stage", label: "Stage", render: (l: any) => <Badge>{l.stage}</Badge> }, dateCol("appointment_at", "Appointment"), dateCol("created_at", "Created")]}
      fields={[{ name: "name", required: true }, { name: "phone", required: true }, { name: "email", type: "email" }, { name: "business_name" }, { name: "interest" }, { name: "address" }, { name: "zone", type: "select", optionsFrom: { endpoint: "/coverage/zones/", label: "name" } }, { name: "source", type: "select", options: ["website", "coverage_check", "referral", "partner", "walk_in", "field", "phone"] },
        { name: "stage", type: "select", options: ["new", "contacted", "survey", "quoted", "won", "lost"] }, { name: "assigned_to", type: "select", label: "Sales agent", optionsFrom: { endpoint: "/accounts/users/?role=sales_agent&is_active=true", label: "full_name" } }, { name: "appointment_at", type: "datetime-local" }, { name: "notes", type: "textarea" }, { name: "lost_reason" }]} /></> }] : []),
    { value: "map", label: "Network map", render: () => <NetworkMap /> },
    { value: "zones", label: "Coverage zones", render: () => <ResourcePage title="Coverage zones" endpoint="/coverage/zones/" canCreate canEdit columns={[{ key: "name", label: "Zone" }, { key: "status", label: "Status", render: (z: any) => <Badge>{z.status}</Badge> }, { key: "county", label: "County" }, { key: "radius_km", label: "Radius km" }, { key: "capacity_subscribers", label: "Capacity" }]}
      fields={[{ name: "name", required: true }, { name: "slug", required: true }, { name: "county" }, { name: "status", type: "select", options: ["live", "limited", "planned", "survey"] }, { name: "center_lat" }, { name: "center_lng" }, { name: "radius_km", type: "number" }, { name: "polygon", type: "json", hint: "GeoJSON polygon [[lng,lat],…]" }, { name: "capacity_subscribers", type: "number" }, { name: "expected_launch", type: "date" }, { name: "public_description" }]} /> },
    { value: "demand", label: "Demand & interest", render: () => <ResourcePage title="Service demand requests" endpoint="/coverage/demand/" canEdit columns={[{ key: "name", label: "Name" }, { key: "address", label: "Address" }, { key: "households_represented", label: "Households" }, { key: "distance_km", label: "Distance km" }, { key: "status", label: "Status", render: (d: any) => <Badge>{d.status}</Badge> }]}
      fields={[{ name: "status", type: "select", options: ["registered", "under_review", "planned", "in_progress", "available", "declined"] }, { name: "project", type: "select", optionsFrom: { endpoint: "/coverage/projects/", label: "name" } }]} /> },
    { value: "expansion", label: "Expansion planning", render: () => <Expansion /> },
    { value: "surveys", label: "Site surveys", render: () => <ResourcePage title="Site surveys" endpoint="/coverage/surveys/" canCreate canEdit columns={[dateCol("created_at", "Date"), { key: "feasible", label: "Feasible", render: (s: any) => s.feasible == null ? "—" : s.feasible ? "Yes" : "No" }, { key: "signal_dbm", label: "Signal dBm" }, { key: "recommended_equipment", label: "Equipment" }, { key: "estimated_cost", label: "Cost", render: (s: any) => money(s.estimated_cost) }]}
      fields={[{ name: "lead", type: "number" }, { name: "installation", type: "number" }, { name: "latitude" }, { name: "longitude" }, { name: "line_of_sight", type: "checkbox" }, { name: "signal_dbm", type: "number" }, { name: "nearest_access_point", type: "select", optionsFrom: { endpoint: "/network/access-points/", label: "name" } }, { name: "feasible", type: "checkbox" }, { name: "recommended_equipment" }, { name: "estimated_cost", type: "number" }, { name: "findings", type: "textarea" }]} /> },
    { value: "projects", label: "Infrastructure projects", render: () => <ResourcePage title="Projects" endpoint="/coverage/projects/" canCreate canEdit columns={[{ key: "name", label: "Project" }, { key: "status", label: "Status", render: (p: any) => <Badge>{p.status}</Badge> }, { key: "estimated_customers", label: "Est. customers" }, { key: "estimated_cost", label: "Cost", render: (p: any) => money(p.estimated_cost) }, { key: "target_date", label: "Target" }, { key: "is_public", label: "Public", render: (p: any) => p.is_public ? "Yes" : "" }]}
      fields={[{ name: "name", required: true }, { name: "zone", type: "select", optionsFrom: { endpoint: "/coverage/zones/", label: "name" } }, { name: "status", type: "select", options: ["proposed", "approved", "in_progress", "completed", "on_hold"] }, { name: "estimated_cost", type: "number" }, { name: "estimated_customers", type: "number" }, { name: "capacity_mbps", type: "number" }, { name: "target_date", type: "date" }, { name: "proposed_route", type: "json", hint: "GeoJSON LineString" }, { name: "is_public", type: "checkbox" }, { name: "public_progress_note" }, { name: "description", type: "textarea" }]} /> },
    { value: "inventory", label: "Inventory", render: () => <ResourcePage title="Infrastructure inventory" endpoint="/coverage/inventory/" canCreate canEdit filters={[{ name: "status", label: "Status", options: ["in_stock", "allocated", "deployed", "faulty", "retired"] }]} columns={[{ key: "sku", label: "SKU" }, { key: "name", label: "Item" }, { key: "category", label: "Category" }, { key: "serial_number", label: "Serial" }, { key: "quantity", label: "Qty" }, { key: "status", label: "Status", render: (i: any) => <Badge>{i.status}</Badge> }]}
      fields={[{ name: "sku", required: true }, { name: "name", required: true }, { name: "category", required: true }, { name: "serial_number" }, { name: "quantity", type: "number" }, { name: "unit_cost", type: "number" }, { name: "status", type: "select", options: ["in_stock", "allocated", "deployed", "faulty", "retired"] }, { name: "location" }, { name: "allocated_to_work_order", type: "number" }, { name: "allocated_to_project", type: "select", optionsFrom: { endpoint: "/coverage/projects/", label: "name" } }]} /> },
  ]} />;
}
