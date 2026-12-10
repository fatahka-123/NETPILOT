"use client";
import { MapPin, Phone } from "lucide-react";
import Link from "next/link";
import { Badge, Card, Empty, Loading, PageHeader } from "@/components/ui";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { AppNudge } from "@/components/AppInstall";
import { ShareLocation } from "@/components/ops/Office";

export default function MyJobs() {
  const { data, loading } = useApi<any>("/support/work-orders/?ordering=scheduled_start");
  if (loading) return <Loading />;
  const jobs = (data?.results ?? []).filter((j: any) => !["completed", "cancelled"].includes(j.status));
  const done = (data?.results ?? []).filter((j: any) => j.status === "completed");
  return (
    <div>
      <AppNudge text="Get a phone alert the moment a new job is assigned to you." />
      <div className="mb-3 flex justify-end"><ShareLocation /></div>
      <PageHeader title="My jobs" subtitle={`${jobs.length} open · ${done.length} completed`} />
      {!jobs.length && <Empty title="No open jobs">New assignments appear here and by SMS.</Empty>}
      <div className="grid gap-4 md:grid-cols-2">{jobs.map((j: any) => (
        <Link key={j.id} href={`/tech/${j.id}`} className="card block p-5 hover:shadow-lg">
          <div className="flex items-center justify-between"><span className="font-mono text-sm">{j.number}</span><Badge>{j.status}</Badge></div>
          <p className="mt-2 font-semibold">{j.title}</p>
          <p className="text-sm text-slate-500">{j.work_type.replace(/_/g, " ")} · {dt(j.scheduled_start)}</p>
          {j.customer_contact && <p className="mt-2 flex items-center gap-1 text-sm"><Phone className="h-3 w-3" />{j.customer_contact.name} · {j.customer_contact.phone}</p>}
          {j.site && <p className="flex items-center gap-1 text-sm text-slate-500"><MapPin className="h-3 w-3" />{j.site.address}{j.site.landmark ? ` (${j.site.landmark})` : ""}</p>}
          <p className="mt-2 text-xs text-slate-500">Checklist {j.checklist.filter((c: any) => c.done).length}/{j.checklist.length}</p>
        </Link>))}</div>
      {done.length > 0 && <Card className="mt-6" title="Recently completed"><ul className="text-sm">{done.slice(0, 10).map((j: any) => <li key={j.id} className="py-1"><Link className="link" href={`/tech/${j.id}`}>{j.number}</Link> — {j.title} · {dt(j.completed_at)}</li>)}</ul></Card>}
    </div>
  );
}
