"use client";
import { Download } from "lucide-react";
import TabbedPage from "@/components/TabbedPage";
import { Bars } from "@/components/Charts";
import { Alert, Button, Card, Loading, Stat, Table } from "@/components/ui";
import { download } from "@/lib/api";
import { kes, money } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useAuth } from "@/lib/auth";
import { DollarSign, TrendingDown, UserPlus, Users } from "lucide-react";

const REPORTS = [["customers", "Customer report"], ["subscriptions", "Subscription report"], ["financial", "Financial report"], ["network", "Network report"], ["support", "Support report"], ["marketing", "Marketing report"]];

function Engine() {
  return <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{REPORTS.map(([k, l]) => (
    <Card key={k} title={l}><div className="flex gap-2"><Button size="sm" variant="outline" onClick={() => download(`/analytics/reports/${k}/`, `${k}.csv`)}><Download className="h-4 w-4" />CSV</Button><Button size="sm" variant="outline" onClick={() => download(`/analytics/reports/${k}/?format_type=pdf`, `${k}.pdf`)}>PDF</Button></div></Card>))}
    <Card title="Network performance"><div className="flex flex-wrap gap-2">{["daily", "weekly", "monthly"].map((p) => <Button key={p} size="sm" variant="outline" onClick={() => download(`/network/reports/?period=${p}&format_type=pdf`, `network-${p}.pdf`)}>{p}</Button>)}</div></Card>
  </div>;
}

function BI() {
  const { data: d, error } = useApi<any>("/analytics/bi/");
  if (error) return <Alert tone="info">Business figures (profit, churn, customer value) are for finance and management roles. Ask the owner if you need them.</Alert>;
  if (!d) return <Loading />;
  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat icon={UserPlus} label="Customer acquisition cost" value={money(d.customer_acquisition_cost)} hint={<>{d.new_customers} new · {money(d.marketing_spend)} marketing</>} />
        <Stat icon={Users} label="Lifetime value (est.)" value={money(d.customer_lifetime_value_estimate)} hint={d.ltv_method} tone="green" />
        <Stat icon={DollarSign} label="Revenue per subscriber / month" value={money(d.revenue_per_subscriber_monthly)} />
        <Stat icon={TrendingDown} label="Monthly churn" value={d.monthly_churn_rate_percent != null ? `${d.monthly_churn_rate_percent}%` : "—"} tone="amber" />
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Service profitability"><Table rows={Object.entries(d.service_profitability).map(([k, v]: any) => ({ id: k, k, ...v }))} columns={[{ key: "k", label: "Service" }, { key: "revenue", label: "Revenue", render: (r: any) => money(r.revenue) }, { key: "direct_costs", label: "Direct costs", render: (r: any) => money(r.direct_costs) }, { key: "gross_margin", label: "Gross margin", render: (r: any) => money(r.gross_margin) }]} /></Card>
        <Card title="Support performance"><dl className="space-y-1 text-sm">{[["Tickets opened", d.support.opened], ["Resolved", d.support.resolved], ["Avg first response (min)", d.support.avg_first_response_min], ["Avg resolution (min)", d.support.avg_resolution_min], ["SLA breaches", d.support.sla_breaches], ["CSAT", d.support.csat?.toFixed?.(2)]].map(([k, v]) => <div key={k} className="flex justify-between"><dt className="text-slate-500">{k}</dt><dd className="font-medium">{v ?? "—"}</dd></div>)}</dl></Card>
        <Card title="Common complaints"><Bars data={d.support.by_category.map((c: any) => ({ name: c.category, n: c.n }))} x="name" y="n" /></Card>
        <Card title="Marketing campaign effectiveness"><Table rows={d.marketing_campaigns} empty="No campaigns sent in this period." columns={[{ key: "campaign", label: "Campaign" }, { key: "recipients", label: "Recipients" }, { key: "payments_within_7d", label: "Payments within 7 days" }]} />
          <h4 className="mt-4 text-sm font-semibold">Promotions</h4><Table rows={d.promotions} empty="No promotion redemptions." columns={[{ key: "promotion__code", label: "Code" }, { key: "uses", label: "Uses" }, { key: "discount", label: "Discount", render: (r: any) => money(r.discount) }]} /></Card>
      </div>
    </div>
  );
}

export default function Reports() {
  const { can } = useAuth();
  // Business figures are for finance and management roles: others only get the report downloads.
  const bi = can("ai.business") || can("finance.view");
  return <TabbedPage title="Reports & business intelligence" tabs={[...(bi ? [{ value: "bi", label: "Business intelligence", render: () => <BI /> }] : []), { value: "engine", label: "Report downloads", render: () => <Engine /> }]} />;
}
