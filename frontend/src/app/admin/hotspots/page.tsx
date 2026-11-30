"use client";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { Badge } from "@/components/ui";
import { download } from "@/lib/api";
import { dt, kes } from "@/lib/format";

export default function Hotspots() {
  return <TabbedPage title="Public Wi-Fi hotspots" tabs={[
    { value: "locations", label: "Locations", render: () => <ResourcePage title="Hotspot locations" endpoint="/hotspot/locations/" canCreate canEdit
      columns={[{ key: "name", label: "Location", render: (l: any) => <a className="link" href={`/wifi/${l.slug}`} target="_blank">{l.name}</a> }, { key: "venue_type", label: "Venue" }, statusCol(), { key: "free_minutes", label: "Free min" }, { key: "commission_percent", label: "Partner %" }]}
      actions={[{ label: "Stats", onClick: async (l: any) => { const s = await (await import("@/lib/api")).get(`/hotspot/locations/${l.id}/stats/`); alert(`Active sessions: ${s.active_sessions}\nSessions (30d): ${s.sessions}\nRevenue (30d): ${kes(s.revenue)}\nData: ${s.data_gb} GB`); } }]}
      fields={[{ name: "name", required: true }, { name: "slug", required: true }, { name: "venue_type", type: "select", options: ["mall", "restaurant", "campus", "transport", "estate", "public", "event", "other"] }, { name: "partner", type: "select", optionsFrom: { endpoint: "/partners/partners/", label: "business_name" } },
        { name: "router", type: "select", optionsFrom: { endpoint: "/network/routers/?role=hotspot", label: "name" } }, { name: "address", required: true }, { name: "latitude" }, { name: "longitude" }, { name: "packages", type: "json", hint: "Hotspot product IDs" },
        { name: "portal_title" }, { name: "portal_welcome" }, { name: "portal_color" }, { name: "terms_url" }, { name: "login_url", hint: "MikroTik hotspot login URL" }, { name: "free_minutes", type: "number" }, { name: "max_devices_per_voucher", type: "number" }, { name: "commission_percent", type: "number" }, { name: "is_public", type: "checkbox" }]} /> },
    { value: "batches", label: "Voucher batches", render: () => <ResourcePage title="Voucher batches" endpoint="/hotspot/voucher-batches/" canCreate createLabel="Generate vouchers"
      columns={[{ key: "name", label: "Batch" }, { key: "quantity", label: "Qty" }, dateCol("valid_until", "Valid until"), dateCol("created_at", "Created")]}
      actions={[{ label: "Export CSV", onClick: (b: any) => download(`/hotspot/voucher-batches/${b.id}/export/`, `vouchers-${b.id}.csv`) }, { label: "Print PDF", onClick: (b: any) => download(`/hotspot/voucher-batches/${b.id}/export/?format_type=pdf`, `vouchers-${b.id}.pdf`) }]}
      fields={[{ name: "product", type: "select", required: true, optionsFrom: { endpoint: "/catalog/products/?category=hotspot", label: "name" } }, { name: "quantity", type: "number", required: true }, { name: "location", type: "select", optionsFrom: { endpoint: "/hotspot/locations/", label: "name" } }, { name: "valid_days", type: "number" }, { name: "name" }]} defaults={{ quantity: 50, valid_days: 90 }} /> },
    { value: "vouchers", label: "Vouchers", render: () => <ResourcePage title="Vouchers" endpoint="/hotspot/vouchers/" filters={[{ name: "status", label: "Status", options: ["available", "sold", "active", "expired", "revoked"] }]}
      columns={[{ key: "code", label: "Code", render: (v: any) => <span className="font-mono">{v.code}</span> }, { key: "product_name", label: "Package" }, statusCol(), { key: "phone", label: "Phone" }, { key: "expires_at", label: "Expires", render: (v: any) => dt(v.expires_at) }]}
      actions={[{ label: "Revoke", endpoint: (v: any) => `/hotspot/vouchers/${v.id}/revoke/`, show: (v: any) => !["revoked", "expired"].includes(v.status), confirm: "Revoke and disconnect?" }]} /> },
    { value: "sessions", label: "Sessions", render: () => <ResourcePage title="Hotspot sessions" endpoint="/hotspot/sessions/" filters={[{ name: "status", label: "Status", options: ["active", "expired", "terminated"] }]}
      columns={[{ key: "location", label: "Location" }, { key: "phone", label: "Phone" }, { key: "mac_address", label: "MAC" }, dateCol("started_at", "Started"), dateCol("expires_at", "Expires"), statusCol(), { key: "is_free_access", label: "Free", render: (s: any) => s.is_free_access ? <Badge tone="blue">free</Badge> : "" }]} /> },
  ]} />;
}
