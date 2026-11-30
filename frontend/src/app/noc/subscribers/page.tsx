"use client";
import ResourcePage, { dateCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { Badge } from "@/components/ui";

export default function Subscribers() {
  return <TabbedPage title="Subscriber accounts" tabs={[
    { value: "pppoe", label: "PPPoE accounts", render: () => <ResourcePage title="PPPoE accounts" endpoint="/network/pppoe/" filters={[{ name: "sync_status", label: "Sync", options: ["pending", "synced", "failed", "demo"] }]}
      columns={[{ key: "username", label: "Username", render: (a: any) => <span className="font-mono">{a.username}</span> }, { key: "profile", label: "Profile" }, { key: "router", label: "Router" }, { key: "is_enabled", label: "Access", render: (a: any) => <Badge>{a.is_enabled ? "active" : "suspended"}</Badge> }, { key: "sync_status", label: "Sync", render: (a: any) => <Badge>{a.sync_status}</Badge> }, dateCol("last_synced_at", "Synced"), { key: "last_sync_error", label: "Error" }]} /> },
    { value: "radius", label: "RADIUS records", render: () => <ResourcePage title="RADIUS accounts" endpoint="/network/radius/" columns={[{ key: "username", label: "Username", render: (a: any) => <span className="font-mono">{a.username}</span> }, { key: "group", label: "Group" }, { key: "service", label: "Service" }, { key: "attributes", label: "Reply attributes", render: (a: any) => <span className="font-mono text-xs">{Object.entries(a.attributes).map(([k, v]) => `${k}=${v}`).join(" ")}</span> }, { key: "is_enabled", label: "Enabled", render: (a: any) => a.is_enabled ? "Yes" : <Badge tone="red">Reject</Badge> }, { key: "sync_status", label: "Sync", render: (a: any) => <Badge>{a.sync_status}</Badge> }]} /> },
    { value: "usage", label: "Usage records", render: () => <ResourcePage title="Usage" endpoint="/network/usage/" columns={[{ key: "subscription", label: "Subscription" }, dateCol("period_start", "From"), { key: "bytes_in", label: "Down GB", render: (u: any) => (u.bytes_in / 1e9).toFixed(2) }, { key: "bytes_out", label: "Up GB", render: (u: any) => (u.bytes_out / 1e9).toFixed(2) }, { key: "source", label: "Source" }, { key: "is_simulated", label: "", render: (u: any) => u.is_simulated ? <Badge tone="violet">simulated</Badge> : "" }]} /> },
    { value: "events", label: "Connection events", render: () => <ResourcePage title="Connection events" endpoint="/network/connection-events/" columns={[dateCol("occurred_at", "When"), { key: "subscription", label: "Subscription" }, { key: "event", label: "Event", render: (e: any) => <Badge>{e.event}</Badge> }, { key: "detail", label: "Detail" }, { key: "ip_address", label: "IP" }]} /> },
  ]} />;
}
