"use client";
import { confirmAction } from "@/components/Dialogs";
import { MaintenanceCalendar, audienceOf } from "@/components/network/NetworkCare";
import ResourcePage, { dateCol, statusCol, type FieldDef } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { Badge, Button, useToast } from "@/components/ui";
import { download, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt, toInput } from "@/lib/format";

const time = (d: string) => new Date(d).toLocaleTimeString("en-KE", { hour: "2-digit", minute: "2-digit", timeZone: "Africa/Nairobi" });
const told = (i: any) => (i.customers_notified_at ? <Badge tone="green">Told {time(i.customers_notified_at)}</Badge>
  : i.messages_held ? <Badge tone="amber">Held</Badge>
  : i.notify_at && i.status !== "resolved" ? <Badge tone="blue">At {time(i.notify_at)} unless back</Badge>
  : i.is_planned ? (i.prewarned_at ? <Badge tone="green">Warned {dt(i.prewarned_at)}</Badge> : <Badge>Day before</Badge>)
  : <span className="text-xs text-slate-400">{i.status === "resolved" ? "Not needed" : "No"}</span>);

const FIELDS: FieldDef[] = [{ name: "title", required: true }, { name: "description", type: "textarea" },
  { name: "severity", type: "select", options: ["minor", "major", "critical"] }, { name: "status", type: "select", options: ["investigating", "identified", "monitoring", "resolved"] },
  { name: "is_planned", type: "checkbox", label: "Planned maintenance" }, { name: "is_public", type: "checkbox", label: "Show on status page" },
  { name: "started_at", type: "datetime-local", required: true, label: "Starts" }, { name: "expected_resolution_at", type: "datetime-local", label: "Expected to end" },
  { name: "affected_routers", type: "multi", label: "Routers affected", optionsFrom: { endpoint: "/network/router-choices/", label: "name" } },
  { name: "affected_nodes", type: "multi", label: "Sites affected", optionsFrom: { endpoint: "/network/nodes/", label: "name" } },
  { name: "affected_zones", type: "multi", label: "Areas affected", optionsFrom: { endpoint: "/coverage/zones/", label: "name" } }, { name: "root_cause", type: "textarea" }];

export default function Incidents() {
  const { can } = useAuth();
  const toast = useToast();
  const manage = can("network.manage");
  const notify = async (i: any) => {
    try {
      const a = await audienceOf(i.id);
      if (!a.customers) { toast("No customers are on the routers, sites or areas of this incident.", "info"); return; }
      const what = i.status === "resolved" ? "a “service restored” message" : "an outage message";
      if (!(await confirmAction(`Send ${what} to ${a.customers} customer${a.customers === 1 ? "" : "s"} on WhatsApp and in their app?`))) return;
      const r = await post(`/network/incidents/${i.id}/notify/`);
      toast(`Sent to ${r.notified_customers} customer${r.notified_customers === 1 ? "" : "s"}`, "success");
    } catch (e: any) { toast(e?.message || "Couldn't send", "error"); }
  };
  const actions = !manage ? [] : [
    { label: "Hold messages", endpoint: (i: any) => `/network/incidents/${i.id}/hold/`, body: () => ({ held: true }), show: (i: any) => !i.messages_held && i.status !== "resolved" && !i.customers_notified_at,
      confirm: "Hold this incident's automatic customer messages? Nobody on it will be messaged until you release it." },
    { label: "Release messages", endpoint: (i: any) => `/network/incidents/${i.id}/hold/`, body: () => ({ held: false }), show: (i: any) => i.messages_held },
    { label: "Post update", endpoint: (i: any) => `/network/incidents/${i.id}/add_update/`, body: (i: any) => ({ status: i.status === "investigating" ? "identified" : i.status, notify_customers: true }),
      prompt: { field: "message", label: "Update message (customers on this incident are messaged)" }, show: (i: any) => i.status !== "resolved" },
    { label: "Resolve", endpoint: (i: any) => `/network/incidents/${i.id}/add_update/`, body: (i: any) => ({ status: "resolved", notify_customers: !!i.customers_notified_at, message: "Service has been restored." }),
      show: (i: any) => i.status !== "resolved", confirm: "Mark this resolved? Customers who were told about it get a “service restored” message; outage credits follow your policy." },
    { label: "Message customers", onClick: notify }];
  return <TabbedPage title="Incidents & planned maintenance" subtitle="When a router goes down, its customers get a WhatsApp only if it's still down after a few minutes (short blips send nothing) — and again when it's back. Planned work is announced the day before." tabs={[
    { value: "incidents", label: "Incidents", render: () => <ResourcePage title="Incidents" endpoint="/network/incidents/" canCreate={manage} canEdit={manage}
      extraHeader={<Button variant="outline" onClick={() => download("/network/incidents/report/?format_type=pdf", "incidents.pdf")}>History PDF</Button>}
      filters={[{ name: "status", label: "Status", options: ["investigating", "identified", "monitoring", "resolved"] }, { name: "is_planned", label: "Type", options: [{ value: "true", label: "Planned" }, { value: "false", label: "Unplanned" }] }]}
      columns={[{ key: "reference", label: "Ref", render: (i: any) => <span className="font-mono">{i.reference}</span> }, { key: "title", label: "Title" },
        { key: "severity", label: "Severity", render: (i: any) => <Badge tone={i.severity === "critical" ? "red" : i.severity === "major" ? "amber" : "slate"}>{i.severity}</Badge> }, statusCol(),
        { key: "affected_customer_count", label: "Customers" }, dateCol("started_at", "Started"), { key: "customers_notified_at", label: "Customers told", render: told },
        { key: "service_credit_applied", label: "Credits", render: (i: any) => i.service_credit_applied ? "Applied" : "" }]}
      actions={actions} fields={FIELDS} defaults={{ is_public: true, status: "investigating", severity: "minor", started_at: toInput() }} /> },
    { value: "planned", label: "Planned maintenance", render: () => <div className="space-y-6"><MaintenanceCalendar />
      <ResourcePage title="Planned work" endpoint="/network/incidents/?is_planned=true" createLabel="Plan maintenance" canCreate={manage} canEdit={manage}
        columns={[{ key: "reference", label: "Ref", render: (i: any) => <span className="font-mono">{i.reference}</span> }, { key: "title", label: "Work" }, dateCol("started_at", "Starts"), dateCol("expected_resolution_at", "Ends"),
          { key: "affected_customer_count", label: "Customers" }, { key: "prewarned_at", label: "Warned", render: told }]}
        actions={actions.filter((a) => a.label === "Hold messages" || a.label === "Release messages")}
        fields={FIELDS} defaults={{ is_public: true, is_planned: true, status: "identified", severity: "minor", started_at: toInput() }} /></div> },
  ]} />;
}
