"use client";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";
import { Badge, Button } from "@/components/ui";
import { download } from "@/lib/api";
import { toInput } from "@/lib/format";

export default function Incidents() {
  return <ResourcePage title="Incidents & planned maintenance" subtitle="Smart outage communication: affected subscribers are identified and notified automatically." endpoint="/network/incidents/" canCreate canEdit
    extraHeader={<Button variant="outline" onClick={() => download("/network/incidents/report/?format_type=pdf", "incidents.pdf")}>History PDF</Button>}
    filters={[{ name: "status", label: "Status", options: ["investigating", "identified", "monitoring", "resolved"] }, { name: "is_planned", label: "Type", options: [{ value: "true", label: "Planned" }, { value: "false", label: "Unplanned" }] }]}
    columns={[{ key: "reference", label: "Ref", render: (i: any) => <span className="font-mono">{i.reference}</span> }, { key: "title", label: "Title" }, { key: "severity", label: "Severity", render: (i: any) => <Badge>{i.severity}</Badge> }, statusCol(),
      { key: "affected_customer_count", label: "Customers" }, dateCol("started_at", "Started"), { key: "customers_notified_at", label: "Notified", render: (i: any) => i.customers_notified_at ? "Yes" : "No" }, { key: "service_credit_applied", label: "Credits", render: (i: any) => i.service_credit_applied ? "Applied" : "" }]}
    actions={[{ label: "Post update", endpoint: (i: any) => `/network/incidents/${i.id}/add_update/`, body: (i: any) => ({ status: i.status === "investigating" ? "identified" : i.status, notify_customers: true }), prompt: { field: "message", label: "Update message (customers will be notified)" }, show: (i: any) => i.status !== "resolved" },
      { label: "Resolve", endpoint: (i: any) => `/network/incidents/${i.id}/add_update/`, body: () => ({ status: "resolved", notify_customers: true, message: "Service has been restored." }), show: (i: any) => i.status !== "resolved", confirm: "Mark resolved and notify customers? Outage credits are applied per policy." },
      { label: "Notify", endpoint: (i: any) => `/network/incidents/${i.id}/notify/` }]}
    fields={[{ name: "title", required: true }, { name: "description", type: "textarea" }, { name: "severity", type: "select", options: ["minor", "major", "critical"] }, { name: "status", type: "select", options: ["investigating", "identified", "monitoring", "resolved"] }, { name: "is_planned", type: "checkbox", label: "Planned maintenance" }, { name: "is_public", type: "checkbox", label: "Show on status page" },
      { name: "started_at", type: "datetime-local", required: true }, { name: "expected_resolution_at", type: "datetime-local" }, { name: "affected_zones", type: "json", hint: "Zone IDs" }, { name: "affected_routers", type: "json", hint: "Router IDs" }, { name: "affected_nodes", type: "json", hint: "Node IDs" }, { name: "root_cause", type: "textarea" }]}
    defaults={{ is_public: true, status: "investigating", severity: "minor", started_at: toInput() }} />;
}
