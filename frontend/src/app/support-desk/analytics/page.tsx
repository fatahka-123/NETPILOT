"use client";
import { TICKET_CATEGORY } from "@/lib/support";
import { Bars, Lines } from "@/components/Charts";
import { Card, Loading, PageHeader, Stat, Table, ErrorState } from "@/components/ui";
import { useApi } from "@/lib/hooks";
import { useAuth } from "@/lib/auth";
import { Clock, MessageSquare, Smile, Timer } from "lucide-react";

export default function SupportAnalytics() {
  const { data, error } = useApi<any>("/support/analytics/");
  const { can } = useAuth();
  const fb = useApi<any>(can("ai.business") ? "/ai/predictive/feedback/" : null);
  if (error) return <ErrorState error={error} />;
  if (!data) return <Loading />;
  const s = data.support;
  return (
    <div>
      <PageHeader title="Support & field performance" subtitle="Last 30 days" />
      <div className="grid gap-4 sm:grid-cols-4">
        <Stat icon={MessageSquare} label="Tickets opened / resolved" value={`${s.opened} / ${s.resolved}`} hint={`${s.open_now} open now`} />
        <Stat icon={Clock} label="Avg first response" value={s.avg_first_response_min != null ? `${s.avg_first_response_min} min` : "—"} />
        <Stat icon={Timer} label="Avg resolution" value={s.avg_resolution_min != null ? `${(s.avg_resolution_min / 60).toFixed(1)} h` : "—"} hint={`${s.sla_breaches} SLA breaches`} tone="amber" />
        <Stat icon={Smile} label="Customer satisfaction" value={s.csat ? `${s.csat.toFixed(2)}/5` : "—"} tone="green" />
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Card title="Common complaints"><Bars data={s.by_category.map((c: any) => ({ name: TICKET_CATEGORY[c.category] || c.category, n: c.n }))} x="name" y="n" /></Card>
        <Card title="Satisfaction trend"><Lines data={s.csat_trend.map((w: any) => ({ week: String(w.week).slice(5, 10), avg: +(+w.avg).toFixed(2) }))} x="week" ys={[{ key: "avg", color: "#10B981", name: "CSAT" }]} /></Card>
        <Card title="Technician workload"><Table rows={data.technicians} columns={[{ key: "technician", label: "Technician" }, { key: "jobs_outstanding", label: "Outstanding" }, { key: "jobs_completed", label: "Completed" }, { key: "tickets_resolved", label: "Tickets resolved" }]} /></Card>
        <Card title="Installations & network complaints"><p className="text-sm">Installations completed: <b>{s.installations.completed}</b> · outstanding: <b>{s.installations.outstanding}</b></p><p className="mt-1 text-sm">Network-related tickets: <b>{s.network_related}</b></p>
          {fb.data && <><h4 className="mt-4 text-sm font-semibold">Feedback themes (AI)</h4><ul className="mt-1 text-sm">{fb.data.themes.map(([t, n]: any) => <li key={t}>{t}: {n}</li>)}</ul><p className="mt-1 text-xs text-slate-500">{fb.data.method}</p></>}</Card>
      </div>
    </div>
  );
}
