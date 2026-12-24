"use client";
import ResourcePage, { dateCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { Badge } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { AutomaticChecks } from "@/components/ops/DeviceCare";

const KINDS = [
  { value: "router_offline", label: "Router offline" }, { value: "cpu", label: "High CPU" }, { value: "memory", label: "High memory" },
  { value: "bandwidth", label: "High traffic" }, { value: "packet_loss", label: "Packet loss" }, { value: "latency", label: "Slow (latency)" },
  { value: "auth_failures", label: "Failed logins" }, { value: "disconnects", label: "Repeated disconnections" }, { value: "upstream", label: "Upstream (Starlink) outage" },
  { value: "suspicious", label: "Suspicious activity" },
];
const SEVERITY = [{ value: "info", label: "Info" }, { value: "warning", label: "Warning" }, { value: "critical", label: "Critical" }];
const ROLES = [
  { value: "isp_owner", label: "Owner" }, { value: "super_admin", label: "Super administrator" }, { value: "network_admin", label: "Network administrator" },
  { value: "operations_manager", label: "Operations manager" }, { value: "field_technician", label: "Field technician" }, { value: "support_agent", label: "Customer support" },
];
const sev = (a: any) => <Badge tone={a.severity === "critical" ? "red" : a.severity === "warning" ? "amber" : "blue"}>{SEVERITY.find((s) => s.value === a.severity)?.label || a.severity}</Badge>;
const kind = (a: any) => a.kind_label || KINDS.find((k) => k.value === a.kind)?.label || a.kind;

export default function Alerts() {
  const { can } = useAuth();
  const manage = can("network.manage");
  return <TabbedPage title="Network alerts" tabs={[
    { value: "open", label: "Open", render: () => <ResourcePage title="Open alerts" subtitle="Problems going on now. Acknowledge one to say someone is on it; it resolves by itself when the device recovers."
      endpoint="/network/alerts/?open=true" filters={[{ name: "severity", label: "Severity", options: SEVERITY }, { name: "kind", label: "Type", options: KINDS }]}
      columns={[{ key: "severity", label: "Severity", render: sev }, { key: "kind", label: "Type", render: kind }, { key: "device", label: "Device", render: (a: any) => a.device || "—" },
        { key: "message", label: "What happened" }, dateCol("created_at", "Started"), { key: "is_acknowledged", label: "Someone on it", render: (a: any) => a.is_acknowledged ? "Yes" : "" }]}
      actions={manage ? [{ label: "Acknowledge", endpoint: (a: any) => `/network/alerts/${a.id}/acknowledge/`, show: (a: any) => !a.is_acknowledged },
        { label: "Resolve", endpoint: (a: any) => `/network/alerts/${a.id}/resolve/`, confirm: "Mark this alert as resolved? Only do this once the problem is really fixed." }] : []} /> },
    { value: "all", label: "History", render: () => <ResourcePage title="All alerts" endpoint="/network/alerts/" filters={[{ name: "severity", label: "Severity", options: SEVERITY }, { name: "kind", label: "Type", options: KINDS }]}
      columns={[{ key: "severity", label: "Severity", render: sev }, { key: "kind", label: "Type", render: kind }, { key: "device", label: "Device", render: (a: any) => a.device || "—" },
        { key: "message", label: "What happened" }, dateCol("created_at", "Started"), dateCol("resolved_at", "Resolved")]} /> },
    { value: "rules", label: "Alert rules", render: () => <ResourcePage title="Alert rules" endpoint="/network/alert-rules/" canCreate={manage} canEdit={manage} canDelete={manage}
      subtitle="Checked every time a router or Starlink reports. Router offline and Starlink down are always alerted."
      columns={[{ key: "name", label: "Rule" }, { key: "metric", label: "Watches", render: (r: any) => KINDS.find((k) => k.value === r.metric)?.label || r.metric }, { key: "threshold", label: "Alert at" },
        { key: "window_minutes", label: "Over", render: (r: any) => `${r.window_minutes} min` }, { key: "severity", label: "Severity", render: sev },
        { key: "notify_roles", label: "Also tells", render: (r: any) => (r.notify_roles || []).map((x: string) => ROLES.find((o) => o.value === x)?.label || x).join(", ") || "—" },
        { key: "is_active", label: "On", render: (r: any) => r.is_active ? "Yes" : "No" }]}
      fields={[{ name: "name", required: true }, { name: "metric", label: "Watch", type: "select", required: true, options: [{ value: "cpu", label: "Router CPU (%)" }, { value: "memory", label: "Router memory (%)" }, { value: "bandwidth", label: "Router traffic (Mbps, down + up)" }, { value: "latency", label: "Starlink latency (ms)" }, { value: "packet_loss", label: "Starlink packet loss (%)" }] },
        { name: "threshold", type: "number", required: true, label: "Alert at", hint: "Alert when the average is at or above this" }, { name: "window_minutes", type: "number", label: "Over the last (minutes)", hint: "The average over this many minutes is compared, so one short spike doesn't alert" },
        { name: "severity", type: "select", options: SEVERITY }, { name: "notify_roles", type: "multi", label: "Also tell", options: ROLES, hint: "These staff get an app and phone notification when the alert starts" }, { name: "is_active", type: "checkbox", label: "On" }]}
      defaults={{ window_minutes: 5, severity: "warning", is_active: true, notify_roles: [] }} /> },
    { value: "checks", label: "Automatic checks", render: () => <AutomaticChecks /> },
  ]} />;
}
