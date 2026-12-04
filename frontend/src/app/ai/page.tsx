"use client";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import AssistantChat from "@/components/AssistantChat";
import { Bars, Lines } from "@/components/Charts";
import ResourcePage from "@/components/ResourcePage";
import { Alert, Badge, Card, DemoBadge, Loading, PageHeader, Table, Tabs, ErrorState } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { useApi } from "@/lib/hooks";

function Forecast() {
  const { data, loading } = useApi<any>("/ai/predictive/bandwidth/?days=30");
  if (loading) return <Loading />;
  if (data?.status === "insufficient_data") return <Alert tone="info">{data.message}</Alert>;
  const chart = [...data.history.map((h: any) => ({ date: h.date.slice(5), actual: h.peak_mbps })), ...data.forecast.map((f: any) => ({ date: f.date.slice(5), forecast: f.peak_mbps }))];
  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <Card className="lg:col-span-2" title="Bandwidth demand forecast (peak Mbps)" subtitle={data.method} action={<DemoBadge show={data.is_based_on_simulated_data} label="Based on simulated data" />}>
        <Lines data={chart} x="date" ys={[{ key: "actual", color: "var(--chart-2)", name: "Actual" }, { key: "forecast", color: "var(--chart-1)", name: "Forecast" }]} />
        <p className="mt-2 text-sm">Trend: <b>{data.trend_mbps_per_day} Mbps/day</b> · peak hours: <b>{data.peak_hours.map((h: number) => `${h}:00`).join(", ")}</b></p>
      </Card>
      <Card title="Capacity planning">{data.capacity ? <div className="space-y-2 text-sm"><p>Upstream capacity: <b>{data.capacity.upstream_capacity_mbps} Mbps</b></p><p>Current peak utilisation: <b>{data.capacity.utilisation_now_percent}%</b></p>
        <p>Reaches 80%: <b>{data.capacity.reaches_80_percent_on || "Not within horizon"}</b></p><Alert tone={data.capacity.reaches_80_percent_on ? "warning" : "success"}>{data.capacity.recommendation}</Alert></div> : <p className="text-sm text-slate-500">Set network.upstream_capacity_mbps in settings.</p>}
        <h4 className="mt-4 text-sm font-semibold">Hourly profile</h4><Bars data={Object.entries(data.hourly_profile_mbps).map(([h, v]) => ({ h: `${h}h`, v }))} x="h" y="v" height={160} /></Card>
    </div>
  );
}

function Anomalies() {
  const { data, error } = useApi<any>("/ai/predictive/anomalies/");
  if (error) return <ErrorState error={error} />;
  if (!data) return <Loading />;
  return <div className="grid gap-6 lg:grid-cols-2">
    <Card title="Abnormal routers" action={<DemoBadge show={data.is_based_on_simulated_data} label="Simulated data" />}><Table rows={data.abnormal_routers} empty="None detected." columns={[{ key: "router", label: "Router" }, { key: "cpu_avg_today", label: "CPU today" }, { key: "cpu_avg_last_week", label: "CPU baseline" }]} /></Card>
    <Card title="Unusual bandwidth"><Table rows={data.unusual_bandwidth} empty="None detected." columns={[{ key: "router", label: "Router" }, { key: "avg_mbps_today", label: "Today Mbps" }, { key: "avg_mbps_last_week", label: "Baseline" }]} /></Card>
    <Card title="Repeated disconnections"><Table rows={data.repeated_disconnections} empty="None detected." columns={[{ key: "account", label: "Account" }, { key: "disconnects_24h", label: "Disconnects (24h)" }]} /></Card>
    <Card title="Recommendations">{data.recommendations.length ? <ul className="list-disc space-y-1 pl-5 text-sm">{data.recommendations.map((r: string) => <li key={r}>{r}</li>)}</ul> : <p className="text-sm text-slate-500">No issues needing action.</p>}<p className="mt-2 text-sm">Open critical alerts: <b>{data.open_critical_alerts}</b></p></Card>
  </div>;
}

function Churn() {
  const { data, error } = useApi<any>("/ai/predictive/churn/");
  const growth = useApi<any>("/ai/predictive/growth/");
  if (error) return <ErrorState error={error} />;
  if (!data) return <Loading />;
  return <div className="space-y-6">
    <Card title="Customers at risk of cancelling" subtitle={data.method}><Table rows={data.customers} empty="No at-risk customers." columns={[{ key: "account", label: "Account" }, { key: "name", label: "Customer" }, { key: "score", label: "Risk", render: (r: any) => <Badge tone={r.score >= 60 ? "red" : r.score >= 30 ? "amber" : "slate"}>{r.score}</Badge> }, { key: "signals", label: "Signals", render: (r: any) => r.signals.join("; ") }, { key: "suggested_action", label: "Suggested retention action" }]} /></Card>
    <Card title="Subscription growth areas"><Table rows={growth.data?.areas ?? []} columns={[{ key: "zone", label: "Area" }, { key: "status", label: "Status", render: (r: any) => <Badge>{r.status}</Badge> }, { key: "demand_requests", label: "Demand requests" }, { key: "active_customers", label: "Active customers" }]} /></Card>
  </div>;
}

function Inner() {
  const sp = useSearchParams();
  const { can } = useAuth();
  const assistants = [["network", "Network", "ai.network"], ["business", "Business", "ai.business"], ["technician", "Technician", "ai.use_staff"], ["marketing", "Marketing", "notifications.manage"]].filter(([, , c]) => can(c));
  const [tab, setTab] = useState(sp.get("assistant") || assistants[0]?.[0] || "technician");
  const tabs = [...assistants.map(([v, l]) => ({ value: v, label: `${l} assistant` })),
    ...(can("ai.network") ? [{ value: "forecast", label: "Forecasts" }, { value: "anomalies", label: "Anomalies" }] : []),
    ...(can("ai.business") ? [{ value: "churn", label: "Churn & growth" }] : []), ...(can("ai.manage") ? [{ value: "kb", label: "Knowledge base" }] : [])];
  return (
    <div>
      <PageHeader title="AI Intelligence Centre" subtitle="Assistants act only with your permissions. Network changes can only be proposed for human approval; every AI action is logged." />
      <Tabs tabs={tabs} value={tab} onChange={setTab} />
      {assistants.some(([v]) => v === tab) && <Card><AssistantChat key={tab} assistant={tab} intro={{ network: "Ask about network health, alerts, congestion, forecasts or incident history. I can propose — never apply — configuration changes.", business: "Ask about revenue, MRR, churn, package profitability or support KPIs.", technician: "Describe the fault and I'll suggest a troubleshooting sequence and relevant documentation.", marketing: "Tell me the campaign goal and audience; I'll save a draft broadcast for manager approval." }[tab]} /></Card>}
      {tab === "forecast" && <Forecast />}
      {tab === "anomalies" && <Anomalies />}
      {tab === "churn" && <Churn />}
      {tab === "kb" && <ResourcePage title="Knowledge base" subtitle="Indexed for semantic retrieval by assistants and the Help Centre. Staff-only documents are never shown to customers." endpoint="/ai/knowledge/" lookup="slug" canCreate canEdit canDelete
        filters={[{ name: "category", label: "Category", options: ["faq", "technical", "manual", "procedure", "sop", "guide", "policy"] }, { name: "audience", label: "Audience", options: ["public", "staff", "technician"] }]}
        columns={[{ key: "title", label: "Title" }, { key: "category", label: "Category", render: (d: any) => <Badge tone="blue">{d.category}</Badge> }, { key: "audience", label: "Audience" }, { key: "helpful_votes", label: "👍" }, { key: "unhelpful_votes", label: "👎" }]}
        fields={[{ name: "title", required: true }, { name: "slug" }, { name: "category", type: "select", required: true, options: ["faq", "technical", "manual", "procedure", "sop", "guide", "policy"] }, { name: "audience", type: "select", options: ["public", "staff", "technician"] }, { name: "language", type: "select", options: ["en", "sw"] }, { name: "video_url" }, { name: "tags", type: "json" }, { name: "is_published", type: "checkbox" }, { name: "content", type: "textarea", required: true }]} defaults={{ is_published: true, audience: "public", language: "en" }} />}
    </div>
  );
}

export default function AIPage() { return <Suspense><Inner /></Suspense>; }
