"use client";
import ResourcePage, { statusCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { Badge } from "@/components/ui";
import { dt, kes } from "@/lib/format";
import { useState } from "react";
import { RemindModal, useRenewNow } from "@/components/ops/Renewals";

export default function Subscriptions() {
  const [remind, setRemind] = useState<any>(null);
  const renewNow = useRenewNow();
  return <><TabbedPage title="Subscriptions" tabs={[
    { value: "all", label: "Subscriptions", render: () => <ResourcePage title="All subscriptions" endpoint="/subscriptions/subscriptions/" exportPath="/subscriptions/subscriptions/export/"
      filters={[{ name: "status", label: "Status", options: ["pending", "pending_installation", "active", "grace", "suspended", "expired", "cancelled"] }]}
      columns={[{ key: "customer_account", label: "Account", render: (s: any) => <span className="font-mono">{s.customer_account}</span> }, { key: "customer_name", label: "Customer" }, { key: "package_name", label: "Package" },
        statusCol(), { key: "expires_at", label: "Expires", render: (s: any) => dt(s.expires_at) }, { key: "package_price", label: "Price", render: (s: any) => kes(s.package_price) }, { key: "auto_renew", label: "Auto", render: (s: any) => s.auto_renew ? "Yes" : "No" }]}
      actions={[{ label: "Suspend", endpoint: (s: any) => `/subscriptions/subscriptions/${s.id}/suspend/`, show: (s: any) => ["active", "grace"].includes(s.status), prompt: { field: "reason", label: "Reason" } },
        { label: "Restore", endpoint: (s: any) => `/subscriptions/subscriptions/${s.id}/restore/`, show: (s: any) => s.status === "suspended" },
        { label: "Diagnose", endpoint: (s: any) => `/subscriptions/subscriptions/${s.id}/diagnose/`, show: (s: any) => ["active", "grace"].includes(s.status) },
        { label: "Send renewal link", show: (s: any) => s.status === "expired", onClick: (s: any) => setRemind(s) },
        { label: "Renew now", show: (s: any) => s.status === "expired", onClick: (s: any) => renewNow({ id: s.id, customer: s.customer_name, price: s.package_price }) }]} /> },
    { value: "scheduled", label: "Scheduled changes", render: () => <ResourcePage title="Scheduled package changes" endpoint="/subscriptions/scheduled-changes/" canDelete columns={[{ key: "subscription", label: "Subscription" }, { key: "new_package", label: "New package" }, { key: "effective_at", label: "Effective", render: (s: any) => dt(s.effective_at) }, statusCol()]} /> },
    { value: "cancellations", label: "Cancellation requests", render: () => <ResourcePage title="Cancellations" endpoint="/subscriptions/cancellations/" filters={[{ name: "status", label: "Status", options: ["pending", "retained", "approved", "withdrawn"] }]}
      columns={[{ key: "subscription", label: "Subscription" }, { key: "reason", label: "Reason", render: (c: any) => <Badge tone="blue">{c.reason}</Badge> }, { key: "details", label: "Details" }, { key: "retention_offer", label: "Offer" }, statusCol()]}
      actions={[{ label: "Approve", endpoint: (c: any) => `/subscriptions/cancellations/${c.id}/approve/`, show: (c: any) => c.status === "pending", confirm: "Approve cancellation? Auto-renew will be turned off." }]} /> },
    ]} />
  <RemindModal ids={remind ? [remind.id] : []} kind="expired" open={!!remind} onClose={() => setRemind(null)} /></>;
}
