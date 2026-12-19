"use client";
import ResourcePage, { dateCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { Badge } from "@/components/ui";

export default function Alerts() {
  return <TabbedPage title="Network alerts" tabs={[
    { value: "open", label: "Open", render: () => <ResourcePage title="Open alerts" endpoint="/network/alerts/?open=true" filters={[{ name: "severity", label: "Severity", options: ["info", "warning", "critical"] }, { name: "kind", label: "Kind", options: ["router_offline", "cpu", "memory", "bandwidth", "packet_loss", "latency", "auth_failures", "disconnects", "upstream", "suspicious"] }]}
      columns={[{ key: "severity", label: "Severity", render: (a: any) => <Badge>{a.severity}</Badge> }, { key: "kind", label: "Kind" }, { key: "message", label: "Message" }, dateCol("created_at", "Raised"), { key: "is_acknowledged", label: "Ack", render: (a: any) => a.is_acknowledged ? "Yes" : "" }]}
      actions={[{ label: "Acknowledge", endpoint: (a: any) => `/network/alerts/${a.id}/acknowledge/`, show: (a: any) => !a.is_acknowledged }, { label: "Resolve", endpoint: (a: any) => `/network/alerts/${a.id}/resolve/` }]} /> },
    { value: "all", label: "History", render: () => <ResourcePage title="All alerts" endpoint="/network/alerts/" columns={[{ key: "severity", label: "Severity", render: (a: any) => <Badge>{a.severity}</Badge> }, { key: "message", label: "Message" }, dateCol("created_at", "Raised"), dateCol("resolved_at", "Resolved")]} /> },
    { value: "rules", label: "Alert rules", render: () => <ResourcePage title="Alert rules" endpoint="/network/alert-rules/" canCreate canEdit canDelete columns={[{ key: "name", label: "Rule" }, { key: "metric", label: "Metric" }, { key: "threshold", label: "Threshold" }, { key: "severity", label: "Severity", render: (r: any) => <Badge>{r.severity}</Badge> }, { key: "is_active", label: "Active", render: (r: any) => r.is_active ? "Yes" : "No" }]}
      subtitle="Checked every time a router or Starlink reports. Router offline and Starlink down are always alerted."
      fields={[{ name: "name", required: true }, { name: "metric", type: "select", options: [{ value: "cpu", label: "Router CPU (%)" }, { value: "memory", label: "Router memory (%)" }, { value: "bandwidth", label: "Router traffic (Mbps, down + up)" }, { value: "latency", label: "Starlink latency (ms)" }, { value: "packet_loss", label: "Starlink packet loss (%)" }] },
        { name: "threshold", type: "number", hint: "Alert when the average is at or above this" }, { name: "window_minutes", type: "number", label: "Over the last (minutes)", hint: "The average over this many minutes is compared, so one short spike doesn't alert" },
        { name: "severity", type: "select", options: ["info", "warning", "critical"] }, { name: "notify_roles", type: "json", label: "Also notify roles", placeholder: '["isp_owner", "network_admin"]', hint: "These staff get an app and phone notification when the alert starts" }, { name: "is_active", type: "checkbox" }]} defaults={{ window_minutes: 5, severity: "warning", is_active: true }} /> },
  ]} />;
}
