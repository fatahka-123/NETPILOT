"use client";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";
import { Badge, Button } from "@/components/ui";
import { download } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { toInput } from "@/lib/format";

export default function Incidents() {
  const { can } = useAuth();
  const manage = can("network.manage");
  return <ResourcePage title="Incidents & planned maintenance" subtitle="When a router or site goes down, the customers on it are found and told on WhatsApp and in their app — and told again when it's back. Plan maintenance here to warn them in advance." endpoint="/network/incidents/" canCreate={manage} canEdit={manage}
    extraHeader={<Button variant="outline" onClick={() => download("/network/incidents/report/?format_type=pdf", "incidents.pdf")}>History PDF</Button>}
    filters={[{ name: "status", label: "Status", options: ["investigating", "identified", "monitoring", "resolved"] }, { name: "is_planned", label: "Type", options: [{ value: "true", label: "Planned" }, { value: "false", label: "Unplanned" }] }]}
    columns={[{ key: "reference", label: "Ref", render: (i: any) => <span className="font-mono">{i.reference}</span> }, { key: "title", label: "Title" }, { key: "severity", label: "Severity", render: (i: any) => <Badge>{i.severity}</Badge> }, statusCol(),
      { key: "affected_customer_count", label: "Customers" }, dateCol("started_at", "Started"), { key: "customers_notified_at", label: "Notified", render: (i: any) => i.customers_notified_at ? "Yes" : "No" }, { key: "service_credit_applied", label: "Credits", render: (i: any) => i.service_credit_applied ? "Applied" : "" }]}
    actions={!manage ? [] : [{ label: "Post update", endpoint: (i: any) => `/network/incidents/${i.id}/add_update/`, body: (i: any) => ({ status: i.status === "investigating" ? "identified" : i.status, notify_customers: true }), prompt: { field: "message", label: "Update message (customers will be notified)" }, show: (i: any) => i.status !== "resolved" },
      { label: "Resolve", endpoint: (i: any) => `/network/incidents/${i.id}/add_update/`, body: () => ({ status: "resolved", notify_customers: true, message: "Service has been restored." }), show: (i: any) => i.status !== "resolved", confirm: "Mark resolved and notify customers? Outage credits are applied per policy." },
      { label: "Notify", endpoint: (i: any) => `/network/incidents/${i.id}/notify/` }]}
    fields={[{ name: "title", required: true }, { name: "description", type: "textarea" }, { name: "severity", type: "select", options: ["minor", "major", "critical"] }, { name: "status", type: "select", options: ["investigating", "identified", "monitoring", "resolved"] }, { name: "is_planned", type: "checkbox", label: "Planned maintenance" }, { name: "is_public", type: "checkbox", label: "Show on status page" },
      { name: "started_at", type: "datetime-local", required: true }, { name: "expected_resolution_at", type: "datetime-local" }, { name: "affected_zones", type: "multi", label: "Areas affected", optionsFrom: { endpoint: "/coverage/zones/", label: "name" } }, { name: "affected_routers", type: "multi", label: "Routers affected", optionsFrom: { endpoint: "/network/router-choices/", label: "name" } }, { name: "affected_nodes", type: "multi", label: "Sites affected", optionsFrom: { endpoint: "/network/nodes/", label: "name" } }, { name: "root_cause", type: "textarea" }]}
    defaults={{ is_public: true, status: "investigating", severity: "minor", started_at: toInput() }} />;
}
