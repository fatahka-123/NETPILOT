"use client";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";
import { Badge } from "@/components/ui";
import TabbedPage from "@/components/TabbedPage";
import { download } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export default function Page() {
  const { can } = useAuth();
  const manage = can("hotspot.manage");
  const release = can("finance.vouchers");
  const seeCodes = can("hotspot.view");
  return <TabbedPage title="Vouchers" subtitle="Prepaid Wi-Fi codes to sell for cash. Batches made by staff only work once the owner or finance releases them — never by the person who made them. Batches the owner makes work straight away." tabs={[
    { value: "batches", label: "Batches", render: () => <ResourcePage title="Voucher batches" endpoint="/hotspot/voucher-batches/" canCreate={manage} createLabel="Generate vouchers"
      columns={[{ key: "name", label: "Batch" }, { key: "quantity", label: "Made" },
        { key: "codes_left", label: "Codes left", render: (b: any) => <span className={b.codes_left === 0 ? "text-slate-400" : "font-semibold"}>{b.codes_left}<span className="block text-xs font-normal text-slate-500">{b.codes_used} used</span></span> },
        { key: "created_by_name", label: "Made by" },
        { key: "released", label: "Codes work?", render: (b: any) => b.released ? <Badge tone="green">Released</Badge> : <Badge tone="amber">Waiting for release</Badge> },
        dateCol("valid_until", "Valid until"), dateCol("created_at", "Created")]}
      actions={[...(release ? [{ label: "Release for sale", endpoint: (b: any) => `/hotspot/voucher-batches/${b.id}/release/`, show: (b: any) => !b.released,
        confirm: "Release these codes? They start working at once — only do this once the cash for them is accounted for." }] : []),
        ...(seeCodes ? [{ label: "Export CSV", onClick: (b: any) => download(`/hotspot/voucher-batches/${b.id}/export/`, `vouchers-${b.id}.csv`) }, { label: "Print PDF", onClick: (b: any) => download(`/hotspot/voucher-batches/${b.id}/export/?format_type=pdf`, `vouchers-${b.id}.pdf`) }] : [])]}
      fields={[{ name: "product", label: "Package", type: "select", required: true, optionsFrom: { endpoint: "/catalog/products/?category=hotspot", label: "name" } }, { name: "quantity", type: "number", required: true },
        { name: "location", type: "select", hint: "Blank = valid at every location", optionsFrom: { endpoint: "/hotspot/locations/", label: "name" } }, { name: "valid_days", type: "number", hint: "Must be first used within this many days (default 90)" }, { name: "name", label: "Batch name" }]} /> },
    ...(seeCodes ? [{ value: "codes", label: "Codes", render: () => <ResourcePage title="Vouchers" endpoint="/hotspot/vouchers/" filters={[{ name: "status", label: "Status", options: ["available", "sold", "active", "expired", "revoked"] }]}
      columns={[{ key: "code", label: "Code", render: (v: any) => <span className="font-mono">{v.code}</span> }, { key: "product_name", label: "Package" }, statusCol(), { key: "phone", label: "Phone" }, dateCol("first_used_at", "First used"), dateCol("expires_at", "Expires")]}
      actions={manage ? [{ label: "Revoke", endpoint: (v: any) => `/hotspot/vouchers/${v.id}/revoke/`, show: (v: any) => !["revoked", "expired"].includes(v.status), confirm: "Revoke this code and disconnect anyone using it?" }] : []} /> }] : []),
  ]} />;
}
