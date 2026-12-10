"use client";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { Badge } from "@/components/ui";
import { download } from "@/lib/api";
import { kes, money } from "@/lib/format";

export default function Partners() {
  return <TabbedPage title="Partners & resellers" tabs={[
    { value: "partners", label: "Partners", render: () => <ResourcePage title="Partners" endpoint="/partners/partners/" canEdit filters={[{ name: "status", label: "Status", options: ["pending", "active", "suspended"] }, { name: "partner_type", label: "Type", options: ["reseller", "referral", "hotspot", "installer", "content"] }]}
      columns={[{ key: "business_name", label: "Partner" }, { key: "partner_type", label: "Type", render: (p: any) => <Badge tone="blue">{p.partner_type}</Badge> }, { key: "partner_code", label: "Code" }, statusCol(), { key: "commission_percent", label: "Commission %" }]}
      actions={[{ label: "Approve", endpoint: (p: any) => `/partners/partners/${p.id}/approve/`, show: (p: any) => p.status === "pending" }]}
      fields={[{ name: "business_name" }, { name: "contact_name" }, { name: "phone" }, { name: "email", type: "email" }, { name: "tier", type: "select", optionsFrom: { endpoint: "/partners/tiers/", label: "name" } }, { name: "commission_percent", type: "number" }, { name: "recurring_commission_months", type: "number" }, { name: "payout_phone" }]} /> },
    { value: "commissions", label: "Commissions", render: () => <ResourcePage title="Commissions" endpoint="/partners/commissions/" filters={[{ name: "status", label: "Status", options: ["pending", "approved", "paid", "reversed"] }]}
      columns={[dateCol("created_at", "Date"), { key: "partner", label: "Partner" }, { key: "source", label: "Source" }, { key: "base_amount", label: "Sale", render: (c: any) => money(c.base_amount) }, { key: "amount", label: "Commission", render: (c: any) => money(c.amount) }, statusCol()]} /> },
    { value: "settlements", label: "Settlements", render: () => <ResourcePage title="Settlements" endpoint="/partners/settlements/" canCreate createLabel="Build settlement"
      columns={[{ key: "partner", label: "Partner" }, { key: "period_start", label: "From" }, { key: "period_end", label: "To" }, { key: "total", label: "Total", render: (s: any) => money(s.total) }, statusCol(), { key: "payout_reference", label: "Payout ref" }]}
      actions={[{ label: "Mark paid", endpoint: (s: any) => `/partners/settlements/${s.id}/mark_paid/`, show: (s: any) => s.status !== "paid", prompt: { field: "reference", label: "M-Pesa / bank reference" } }]}
      fields={[{ name: "partner", type: "select", required: true, optionsFrom: { endpoint: "/partners/partners/", label: "business_name" } }, { name: "period_start", type: "date", required: true }, { name: "period_end", type: "date", required: true }]} /> },
    { value: "tiers", label: "Reseller tiers", render: () => <ResourcePage title="Tiers" endpoint="/partners/tiers/" canCreate canEdit columns={[{ key: "name", label: "Tier" }, { key: "min_active_customers", label: "Min customers" }, { key: "commission_percent", label: "Commission %" }]} fields={[{ name: "name", required: true }, { name: "min_active_customers", type: "number" }, { name: "commission_percent", type: "number", required: true }, { name: "benefits", type: "json" }]} /> },
    { value: "training", label: "Training materials", render: () => <ResourcePage title="Training" endpoint="/partners/training/" canCreate canEdit canDelete columns={[{ key: "title", label: "Title" }, { key: "audience", label: "Audience" }, { key: "is_published", label: "Published", render: (t: any) => t.is_published ? "Yes" : "No" }]} fields={[{ name: "title", required: true }, { name: "description", type: "textarea" }, { name: "video_url" }, { name: "audience", type: "select", options: ["reseller", "referral", "hotspot", "installer", "content"] }, { name: "is_published", type: "checkbox" }]} /> },
  ]} />;
}
