"use client";
import { useRouter } from "next/navigation";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";
import { Badge, Button , useToast } from "@/components/ui";
import { upload } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { kes, money } from "@/lib/format";
import { CustomerBulkBar, ServiceCell } from "@/components/ops/Renewals";

export default function Customers() {
  const router = useRouter();
  const { can } = useAuth();
  const toast = useToast();
  return (
    <ResourcePage title="Customers" endpoint="/customers/customers/" exportPath={can("customers.export") ? "/customers/customers/export/" : undefined}
      onRowClick={(c: any) => router.push(`/admin/customers/${c.id}`)}
      filters={[{ name: "status", label: "Status", options: ["lead", "pending_installation", "active", "suspended", "expired", "closed"] }, { name: "customer_type", label: "Type", options: ["residential", "business", "institutional", "hotspot"] }, { name: "verification_status", label: "KYC", options: ["unverified", "pending", "verified", "rejected"] }]}
      extraHeader={<>{(can("customers.create") || can("customers.manage")) && <Button href="/admin/ops/add-user">Add new user</Button>}{can("customers.export") && <label className="inline-flex cursor-pointer items-center rounded-xl border border-slate-300 px-4 py-2.5 text-sm font-semibold dark:border-white/15">Import CSV<input type="file" accept=".csv" hidden onChange={async (e) => {
        const f = e.target.files?.[0]; if (!f) return; const fd = new FormData(); fd.append("file", f);
        try { const r = await upload("/customers/customers/import_csv/", fd); toast(`Imported ${r.created} customers${r.errors.length ? `; ${r.errors.length} rows had errors (${r.errors.slice(0, 2).map((x: any) => x.error || x).join("; ")})` : ""}.`, r.errors.length ? "error" : "success"); setTimeout(() => location.reload(), 1500); } catch (x: any) { toast(x.message, "error"); } e.target.value = "";
      }} /></label>}</>}
      columns={[
        { key: "account_number", label: "Account", render: (c: any) => <span className="font-mono">{c.account_number}</span> },
        { key: "name", label: "Name", render: (c: any) => <span><span className="font-medium">{c.name}</span><span className="block text-xs text-slate-500">{c.phone} · {c.email}</span></span> },
        { key: "customer_type", label: "Type", render: (c: any) => <Badge tone="blue">{c.customer_type}</Badge> },
        statusCol(), { key: "service_connection", label: "Connection", render: (c: any) => <ServiceCell s={c.service} what="connection" /> },
        { key: "service_ends", label: "Plan ends", render: (c: any) => <ServiceCell s={c.service} what="ends" /> },
        { key: "service_data", label: "Data this month", render: (c: any) => <ServiceCell s={c.service} what="data" /> },
        { key: "account_balance", label: "Balance", render: (c: any) => money(c.account_balance) }, dateCol("created_at", "Joined")]}
      bulk={(ids, done) => <CustomerBulkBar ids={ids} done={done} />}
      fields={[{ name: "first_name", required: true, createOnly: true }, { name: "last_name", required: true, createOnly: true }, { name: "email", type: "email", required: true, createOnly: true }, { name: "phone", type: "tel", required: true, createOnly: true },
        { name: "customer_type", type: "select", required: true, options: ["residential", "business", "institutional", "hotspot"] }, { name: "business_name" }, { name: "address_line", createOnly: true }, { name: "town", createOnly: true },
        { name: "latitude", createOnly: true }, { name: "longitude", createOnly: true }, { name: "gps_consent", type: "checkbox", createOnly: true, label: "Customer consented to GPS capture" }]} />
  );
}
