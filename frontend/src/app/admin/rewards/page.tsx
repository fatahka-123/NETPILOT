"use client";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { Badge, Card, Loading, Table, ErrorState } from "@/components/ui";
import { useApi } from "@/lib/hooks";

function Report() {
  const { data, error } = useApi<any>("/rewards/report/");
  if (error) return <ErrorState error={error} />;
  if (!data) return <Loading />;
  return <div className="grid gap-6 lg:grid-cols-2">
    <Card title="Points"><p>Issued <b>{data.points_issued}</b> · Redeemed <b>{data.points_redeemed}</b></p><Table rows={data.redemptions_by_item} columns={[{ key: "item__name", label: "Reward" }, { key: "n", label: "Redemptions" }]} /></Card>
    <Card title="Referrals"><Table rows={data.referrals} columns={[{ key: "status", label: "Status", render: (r: any) => <Badge>{r.status}</Badge> }, { key: "n", label: "Count" }]} /><h4 className="mt-4 text-sm font-semibold">Top referrers</h4><Table rows={data.top_referrers} columns={[{ key: "referrer__account_number", label: "Account" }, { key: "n", label: "Rewarded referrals" }]} /></Card>
  </div>;
}

export default function Rewards() {
  return <TabbedPage title="Rewards & referrals" tabs={[
    { value: "report", label: "Loyalty report", render: () => <Report /> },
    { value: "referrals", label: "Referrals & fraud", render: () => <ResourcePage title="Referrals" endpoint="/rewards/referrals/" filters={[{ name: "status", label: "Status", options: ["signed_up", "qualified", "rewarded", "rejected", "expired"] }]}
      columns={[{ key: "code", label: "Code" }, { key: "referrer", label: "Referrer" }, { key: "referred", label: "Referred" }, statusCol(), { key: "fraud_flags", label: "Fraud signals", render: (r: any) => r.fraud_flags.length ? r.fraud_flags.map((f: string) => <Badge key={f} tone="red" className="mr-1">{f}</Badge>) : "—" }, dateCol("created_at", "Signed up")]}
      actions={[{ label: "Reject", endpoint: (r: any) => `/rewards/referrals/${r.id}/reject/`, show: (r: any) => !["rejected", "rewarded"].includes(r.status), confirm: "Reject this referral?" }]} /> },
    { value: "rules", label: "Reward rules", render: () => <ResourcePage title="Reward rules" endpoint="/rewards/rules/" canCreate canEdit columns={[{ key: "name", label: "Rule" }, { key: "event", label: "Event" }, { key: "reward_type", label: "Reward" }, { key: "value", label: "Value" }, { key: "is_active", label: "Active", render: (r: any) => r.is_active ? "Yes" : "No" }]}
      fields={[{ name: "name", required: true }, { name: "event", type: "select", required: true, options: ["renewal", "referral_qualified", "referral_welcome", "anniversary", "milestone", "campaign"] }, { name: "reward_type", type: "select", options: ["points", "credit", "days"] }, { name: "value", type: "number", required: true },
        { name: "points_per_100_kes", type: "number" }, { name: "min_amount", type: "number" }, { name: "max_per_customer_per_month", type: "number" }, { name: "expires_after_days", type: "number" }, { name: "requires_approval", type: "checkbox" }, { name: "campaign", type: "select", optionsFrom: { endpoint: "/rewards/campaigns/", label: "name" } }, { name: "is_active", type: "checkbox" }]} defaults={{ is_active: true }} /> },
    { value: "campaigns", label: "Campaigns", render: () => <ResourcePage title="Campaigns" endpoint="/rewards/campaigns/" canCreate canEdit columns={[{ key: "name", label: "Campaign" }, dateCol("starts_at", "Starts"), dateCol("ends_at", "Ends"), { key: "multiplier", label: "Multiplier" }]}
      fields={[{ name: "name", required: true }, { name: "description", type: "textarea" }, { name: "starts_at", type: "datetime-local", required: true }, { name: "ends_at", type: "datetime-local", required: true }, { name: "multiplier", type: "number" }, { name: "max_rewards_total", type: "number" }, { name: "is_active", type: "checkbox" }]} /> },
    { value: "items", label: "Reward catalogue", render: () => <ResourcePage title="Reward items" endpoint="/rewards/items/" canCreate canEdit columns={[{ key: "name", label: "Reward" }, { key: "reward_type", label: "Type" }, { key: "points_cost", label: "Points" }, { key: "value", label: "Value" }, { key: "stock", label: "Stock" }]}
      fields={[{ name: "name", required: true }, { name: "reward_type", type: "select", options: ["discount", "credit", "upgrade", "partner_offer", "marketplace", "days"] }, { name: "points_cost", type: "number", required: true }, { name: "value", type: "number", required: true }, { name: "upgrade_product", type: "select", optionsFrom: { endpoint: "/catalog/products/?category=internet", label: "name" } }, { name: "partner_name" }, { name: "stock", type: "number" }, { name: "is_active", type: "checkbox" }, { name: "terms", type: "textarea" }]} /> },
    { value: "special", label: "Special rewards", render: () => <ResourcePage title="Points transactions" subtitle="Special rewards are created pending and need approval." endpoint="/rewards/points/" canCreate filters={[{ name: "status", label: "Status", options: ["posted", "pending_approval", "rejected"] }]}
      columns={[{ key: "customer", label: "Customer" }, { key: "points", label: "Points" }, { key: "reason", label: "Reason" }, statusCol(), dateCol("created_at", "Created")]}
      actions={[{ label: "Approve", endpoint: (t: any) => `/rewards/points/${t.id}/approve/`, show: (t: any) => t.status === "pending_approval" }]}
      fields={[{ name: "customer", type: "customer", required: true }, { name: "points", type: "number", required: true }, { name: "reason", required: true }]} /> },
  ]} />;
}
