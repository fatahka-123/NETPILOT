"use client";
import { useRouter } from "next/navigation";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";
import { Badge } from "@/components/ui";
import { useAuth } from "@/lib/auth";

export default function WorkOrders() {
  const router = useRouter();
  const { can } = useAuth();
  return <ResourcePage title="Work orders" endpoint="/support/work-orders/" canCreate={can("fieldops.manage")} onRowClick={(w: any) => router.push(`/tech/${w.id}`)}
    filters={[{ name: "status", label: "Status", options: ["open", "scheduled", "en_route", "on_site", "completed", "awaiting_parts", "cancelled"] }, { name: "work_type", label: "Type", options: ["installation", "site_survey", "repair", "maintenance", "inspection", "equipment_replacement", "relocation", "network_incident", "cctv_install", "smart_home_install", "collection"] }]}
    columns={[{ key: "number", label: "Job", render: (w: any) => <span className="font-mono">{w.number}</span> }, { key: "title", label: "Title" }, { key: "work_type", label: "Type", render: (w: any) => <Badge tone="blue">{w.work_type}</Badge> }, statusCol(), { key: "technician_name", label: "Technician" }, dateCol("scheduled_start", "Scheduled")]}
    actions={can("fieldops.manage") ? [{ label: "Assign", show: (w: any) => !["completed", "cancelled"].includes(w.status), endpoint: (w: any) => `/support/work-orders/${w.id}/assign/`, prompt: { field: "technician", label: "Technician", optionsFrom: { endpoint: "/support/work-orders/technicians/", label: "label" }, when: { field: "scheduled_start", label: "Date and time" } }, body: () => ({ scheduled_start: new Date(Date.now() + 864e5).toISOString() }) }] : []}
    fields={[{ name: "work_type", type: "select", required: true, options: ["installation", "site_survey", "repair", "maintenance", "inspection", "equipment_replacement", "relocation", "network_incident", "cctv_install", "smart_home_install", "collection"] }, { name: "title", required: true }, { name: "description", type: "textarea" },
      { name: "priority", type: "select", options: ["low", "normal", "high", "urgent"] }, { name: "customer", type: "customer" }, { name: "technician", type: "select", optionsFrom: { endpoint: "/support/work-orders/technicians/", label: "label" } }, { name: "router", type: "select", optionsFrom: { endpoint: "/network/router-choices/", label: "name" } }, { name: "node", type: "select", optionsFrom: { endpoint: "/network/nodes/", label: "name" } }, { name: "incident", type: "number" }, { name: "scheduled_start", type: "datetime-local" }, { name: "checklist", type: "json" }]} />;
}
