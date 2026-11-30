"use client";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";
import { Badge } from "@/components/ui";

export default function Changes() {
  return <ResourcePage title="Configuration changes" subtitle="Every push to equipment is recorded. Disruptive changes need approval from a second person and keep a rollback plan. AI can only propose." endpoint="/network/config-changes/" canCreate createLabel="Request change"
    filters={[{ name: "status", label: "Status", options: ["pending_approval", "approved", "rejected", "applied", "failed", "rolled_back"] }]}
    columns={[{ key: "router", label: "Router" }, { key: "change_type", label: "Change", render: (c: any) => <span className="font-mono text-xs">{c.change_type}</span> }, { key: "description", label: "Description" }, statusCol(),
      { key: "is_disruptive", label: "Disruptive", render: (c: any) => c.is_disruptive ? <Badge tone="amber">yes</Badge> : "" }, { key: "requested_via_ai", label: "Source", render: (c: any) => c.requested_via_ai ? <Badge tone="violet">AI proposal</Badge> : "Staff" }, dateCol("created_at", "Requested")]}
    actions={[{ label: "Approve", endpoint: (c: any) => `/network/config-changes/${c.id}/approve/`, show: (c: any) => c.status === "pending_approval" },
      { label: "Apply", endpoint: (c: any) => `/network/config-changes/${c.id}/apply/`, show: (c: any) => c.status === "approved", confirm: "Push this change to the router now?" },
      { label: "Roll back", endpoint: (c: any) => `/network/config-changes/${c.id}/rollback/`, show: (c: any) => c.status === "applied" && c.rollback_payload && Object.keys(c.rollback_payload).length > 0, confirm: "Roll back this change?" }]}
    fields={[{ name: "router", type: "select", required: true, optionsFrom: { endpoint: "/network/routers/", label: "name" } }, { name: "change_type", type: "select", required: true, options: ["ensure_ppp_profile", "ensure_hotspot_profile", "disable_ppp_secret"] }, { name: "description", required: true },
      { name: "payload", type: "json", required: true, placeholder: '{"name":"np-home-plus-20","rate_limit":"10M/20M"}' }, { name: "rollback_payload", type: "json", placeholder: '{"change_type":"ensure_ppp_profile","payload":{"name":"np-home-plus-20","rate_limit":"5M/10M"}}' }, { name: "is_disruptive", type: "checkbox" }]} />;
}
