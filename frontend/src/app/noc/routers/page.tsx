"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";
import ResourcePage from "@/components/ResourcePage";
import { DeleteRouterDialog, useCanDeleteRouter } from "@/components/ops/DeleteRouter";
import { Badge } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { dt } from "@/lib/format";

export default function Routers() {
  const router = useRouter();
  const { can } = useAuth();
  const canDelete = useCanDeleteRouter();
  const [deleting, setDeleting] = useState<any>(null);
  const [version, setVersion] = useState(0);
  return <><DeleteRouterDialog router={deleting} onClose={() => setDeleting(null)} onDeleted={() => setVersion((v) => v + 1)} />
  <ResourcePage key={version} title="MikroTik routers" subtitle="Connected over the RouterOS API (TLS). Credentials are encrypted and never displayed." endpoint="/network/routers/" canCreate={can("network.manage")} canEdit={can("network.manage")} createLabel="Register router"
    onRowClick={(r: any) => router.push(`/noc/routers/${r.id}`)} filters={[{ name: "role", label: "Role", options: ["core", "distribution", "access", "hotspot", "cpe"] }, { name: "status", label: "Status", options: ["online", "offline", "degraded", "unknown", "maintenance"] }]}
    columns={[{ key: "name", label: "Router" }, { key: "host", label: "Host", render: (r: any) => <span className="font-mono text-xs">{r.host}:{r.api_port}</span> }, { key: "role", label: "Role", render: (r: any) => <Badge tone="blue">{r.role}</Badge> },
      { key: "status", label: "Status", render: (r: any) => <Badge>{r.status}</Badge> }, { key: "provisioning_method", label: "Provisioning" }, { key: "management", label: "Reached", render: (r: any) => r.management === "agent" ? "Site agent" : "Direct" }, { key: "has_credentials", label: "API creds", render: (r: any) => r.has_credentials ? "Stored" : <Badge tone="amber">missing</Badge> }, { key: "last_seen_at", label: "Last seen", render: (r: any) => dt(r.last_seen_at) }]}
    actions={[{ label: "Test", endpoint: (r: any) => `/network/routers/${r.id}/test_connection/` }, { label: "Poll", endpoint: (r: any) => `/network/routers/${r.id}/poll/` },
      { label: "Delete", show: () => canDelete, onClick: (r: any) => setDeleting(r) }]}
    fields={[{ name: "name", required: true }, { name: "role", type: "select", options: ["core", "distribution", "access", "hotspot", "cpe"] }, { name: "host", required: true, hint: "IP/hostname reachable from NetPilot (or via VPN)" }, { name: "api_port", type: "number" }, { name: "use_ssl", type: "checkbox", label: "Use API-SSL (recommended)" },
      { name: "api_username" }, { name: "api_password", type: "password", hint: "Stored encrypted; leave blank to keep current" }, { name: "provisioning_method", type: "select", options: [{ value: "radius", label: "RADIUS (recommended)" }, { value: "api", label: "Local PPP secrets via API" }] },
      { name: "management", label: "Management", type: "select", options: [{ value: "direct", label: "Direct (NetPilot reaches the router)" }, { value: "agent", label: "Through the on-site agent (behind Starlink)" }], hint: "Behind Starlink the server can't reach the router: choose the on-site agent." },
      { name: "node", type: "select", optionsFrom: { endpoint: "/network/nodes/", label: "name" } }, { name: "parent", type: "select", optionsFrom: { endpoint: "/network/routers/", label: "name" } }, { name: "uplink_terminal", type: "select", optionsFrom: { endpoint: "/network/starlink/", label: "name" } },
      { name: "model" }, { name: "serial_number" }, { name: "is_managed", type: "checkbox" }, { name: "cpu_alert_percent", type: "number" }, { name: "memory_alert_percent", type: "number" }, { name: "latitude" }, { name: "longitude" }]}
    defaults={{ api_port: 8729, use_ssl: true, is_managed: true, provisioning_method: "radius", role: "distribution", management: "agent" }} /></>;
}
