"use client";
import ResourcePage, { statusCol } from "@/components/ResourcePage";
import { PageHeader } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { post } from "@/lib/api";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { DeleteRouterDialog, useCanDeleteRouter } from "@/components/ops/DeleteRouter";

export default function Page() {
  const { can } = useAuth();
  const router = useRouter();
  const manage = can("network.manage") || can("hotspot.manage");
  const canDelete = useCanDeleteRouter();
  const [deleting, setDeleting] = useState<any>(null);
  const [version, setVersion] = useState(0);
  return (
    <div>
      <DeleteRouterDialog router={deleting} onClose={() => setDeleting(null)} onDeleted={() => setVersion((v) => v + 1)} />
      <PageHeader title="MikroTik routers" subtitle="Register the routers at your hotspot locations. Passwords are stored encrypted and are never shown again." />
      <ResourcePage key={version} title="Hotspot routers" endpoint="/network/routers/?role=hotspot" createEndpoint="/network/routers/" canCreate={manage} canEdit={manage} defaults={{ role: "hotspot", provisioning_method: "radius", api_port: 8729, use_ssl: true }}
        onRowClick={(r: any) => router.push(`/admin/hotspot/routers/${r.id}`)}
        columns={[{ key: "name", label: "Router", render: (r: any) => <span className="font-medium">{r.name}<span className="block text-xs text-slate-500">{r.host}</span></span> },
          statusCol(), { key: "provisioning_method", label: "Login method", render: (r: any) => r.provisioning_method === "radius" ? "RADIUS" : "Router API" },
          { key: "model", label: "Model" }, { key: "routeros_version", label: "RouterOS" }, { key: "active_sessions", label: "Users" },
          { key: "has_credentials", label: "API access", render: (r: any) => r.has_credentials ? "Set" : <span className="text-amber-600">Not set</span> }]}
        actions={[{ label: "Check now", endpoint: (r: any) => `/network/routers/${r.id}/poll/`, show: () => can("network.manage") },
          { label: "Delete", show: () => canDelete, onClick: (r: any) => setDeleting(r) }]}
        fields={[{ name: "name", required: true }, { name: "role", type: "select", options: ["hotspot", "distribution", "core", "cpe"] },
          { name: "host", required: true, hint: "IP or hostname reachable from NetPilot (management VPN recommended)" },
          { name: "provisioning_method", type: "select", options: [{ value: "radius", label: "RADIUS (recommended)" }, { value: "api", label: "Router API" }] },
          { name: "api_port", type: "number" }, { name: "use_ssl", type: "checkbox", label: "API over SSL" },
          { name: "api_username", hint: "The limited netpilot user — never admin" }, { name: "api_password", type: "password", hint: "Leave blank to keep the saved one" },
          { name: "model" }, { name: "serial_number" }, { name: "latitude" }, { name: "longitude" }]} />
    </div>
  );
}
