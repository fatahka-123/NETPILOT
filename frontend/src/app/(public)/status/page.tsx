"use client";
import { CheckCircle2, AlertTriangle, Wrench } from "lucide-react";
import { Badge, Card, Loading } from "@/components/ui";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";

function Incident({ i }: { i: any }) {
  return (
    <Card title={<span className="flex items-center gap-2">{i.title}<Badge>{i.status}</Badge></span>} subtitle={`${i.reference} · started ${dt(i.started_at)}${i.zones?.length ? ` · ${i.zones.join(", ")}` : ""}`}>
      {i.expected_resolution_at && <p className="text-sm text-slate-500">Expected resolution: {dt(i.expected_resolution_at)}</p>}
      <ul className="mt-3 space-y-2 text-sm">{i.updates?.map((u: any, k: number) => <li key={k}><span className="text-slate-500">{dt(u.at)} — </span>{u.message}</li>)}</ul>
    </Card>
  );
}

export default function Status() {
  const { data, loading } = useApi<any>("/network/incidents/status_page/");
  if (loading) return <Loading />;
  const ok = data?.overall === "operational";
  return (
    <div className="mx-auto max-w-4xl px-4 py-16 sm:px-6">
      <h1 className="text-4xl font-bold">Network status</h1>
      <div className={`mt-6 flex items-center gap-3 rounded-2xl p-5 ${ok ? "bg-emerald-50 text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-200" : "bg-amber-50 text-amber-800 dark:bg-amber-500/10 dark:text-amber-200"}`}>
        {ok ? <CheckCircle2 /> : <AlertTriangle />}<p className="font-semibold">{ok ? "All systems operational" : data?.overall === "major_outage" ? "Major outage in progress" : "Some areas are affected"}</p>
      </div>
      {data?.active?.length > 0 && <section className="mt-8 space-y-4"><h2 className="text-xl font-bold">Current incidents</h2>{data.active.map((i: any) => <Incident key={i.id} i={i} />)}</section>}
      <section className="mt-8 space-y-4"><h2 className="flex items-center gap-2 text-xl font-bold"><Wrench className="h-5 w-5" />Planned maintenance</h2>
        {data?.planned?.length ? data.planned.map((i: any) => <Incident key={i.id} i={i} />) : <p className="text-slate-500">No planned maintenance.</p>}</section>
      <section className="mt-8 space-y-4"><h2 className="text-xl font-bold">Resolved in the last 7 days</h2>
        {data?.recently_resolved?.length ? data.recently_resolved.map((i: any) => <Incident key={i.id} i={i} />) : <p className="text-slate-500">No incidents in the last 7 days.</p>}</section>
    </div>
  );
}
