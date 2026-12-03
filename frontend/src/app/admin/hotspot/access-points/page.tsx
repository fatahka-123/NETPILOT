"use client";
import ResourcePage, { statusCol } from "@/components/ResourcePage";
import { PageHeader } from "@/components/ui";
import { useAuth } from "@/lib/auth";

export default function Page() {
  const { can } = useAuth();
  const manage = can("network.manage") || can("hotspot.manage");
  return (
    <div>
      <PageHeader title="Access points" subtitle="The Wi-Fi equipment broadcasting your hotspots, and how many people each is serving." />
      <ResourcePage title="Access points" endpoint="/network/access-points/" canCreate={manage} canEdit={manage}
        filters={[{ name: "router", label: "Router", optionsFrom: { endpoint: "/network/routers/?role=hotspot", label: "name" } }, { name: "status", label: "Status", options: ["online", "offline", "degraded", "unknown"] }]}
        columns={[{ key: "name", label: "Access point" }, statusCol(), { key: "ssid", label: "Wi-Fi name" },
          { key: "clients", label: "Clients", render: (a: any) => `${a.connected_clients} / ${a.max_clients}` },
          { key: "load", label: "Load", render: (a: any) => { const p = a.max_clients ? Math.round(100 * a.connected_clients / a.max_clients) : 0; return <span className={p >= 85 ? "font-semibold text-red-600" : ""}>{p}%</span>; } },
          { key: "make_model", label: "Model" }, { key: "ip_address", label: "IP" }]}
        fields={[{ name: "name", required: true }, { name: "router", type: "select", optionsFrom: { endpoint: "/network/routers/", label: "name" } },
          { name: "ssid", label: "Wi-Fi name (SSID)" }, { name: "make_model", label: "Make / model" }, { name: "mac_address" }, { name: "ip_address" },
          { name: "frequency_mhz", type: "number" }, { name: "channel_width_mhz", type: "number" }, { name: "max_clients", type: "number" }]} />
    </div>
  );
}
