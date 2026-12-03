"use client";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { download } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export default function Page() {
  const { can } = useAuth();
  const manage = can("hotspot.manage");
  return <TabbedPage title="Vouchers" subtitle="Prepaid Wi-Fi codes to sell for cash. Every batch is reported to the owner in Security & fraud." tabs={[
    { value: "batches", label: "Batches", render: () => <ResourcePage title="Voucher batches" endpoint="/hotspot/voucher-batches/" canCreate={manage} createLabel="Generate vouchers"
      columns={[{ key: "name", label: "Batch" }, { key: "quantity", label: "Qty" }, dateCol("valid_until", "Valid until"), dateCol("created_at", "Created")]}
      actions={[{ label: "Export CSV", onClick: (b: any) => download(`/hotspot/voucher-batches/${b.id}/export/`, `vouchers-${b.id}.csv`) }, { label: "Print PDF", onClick: (b: any) => download(`/hotspot/voucher-batches/${b.id}/export/?format_type=pdf`, `vouchers-${b.id}.pdf`) }]}
      fields={[{ name: "product", label: "Package", type: "select", required: true, optionsFrom: { endpoint: "/catalog/products/?category=hotspot", label: "name" } }, { name: "quantity", type: "number", required: true },
        { name: "location", type: "select", hint: "Blank = valid at every location", optionsFrom: { endpoint: "/hotspot/locations/", label: "name" } }, { name: "valid_days", type: "number", hint: "Must be first used within this many days (default 90)" }, { name: "name", label: "Batch name" }]} /> },
    { value: "codes", label: "Codes", render: () => <ResourcePage title="Vouchers" endpoint="/hotspot/vouchers/" filters={[{ name: "status", label: "Status", options: ["available", "sold", "active", "expired", "revoked"] }]}
      columns={[{ key: "code", label: "Code", render: (v: any) => <span className="font-mono">{v.code}</span> }, { key: "product_name", label: "Package" }, statusCol(), { key: "phone", label: "Phone" }, dateCol("first_used_at", "First used"), dateCol("expires_at", "Expires")]}
      actions={manage ? [{ label: "Revoke", endpoint: (v: any) => `/hotspot/vouchers/${v.id}/revoke/`, show: (v: any) => !["revoked", "expired"].includes(v.status), confirm: "Revoke this code and disconnect anyone using it?" }] : []} /> },
  ]} />;
}
