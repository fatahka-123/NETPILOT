"use client";
import dynamic from "next/dynamic";
import CoverageChecker from "@/components/public/CoverageChecker";
import { Badge, Card } from "@/components/ui";
import { useApi } from "@/lib/hooks";

const CoverageMap = dynamic(() => import("@/components/CoverageMap"), { ssr: false, loading: () => <div className="h-[420px] animate-pulse rounded-2xl bg-slate-100 dark:bg-white/5" /> });

export default function Coverage() {
  const { data: zones } = useApi<any>("/coverage/zones/");
  const { data: hotspots } = useApi<any>("/hotspot/locations/nearby/");
  const { data: progress } = useApi<any>("/coverage/demand/progress/");
  return (
    <div className="mx-auto max-w-7xl px-4 py-16 sm:px-6">
      <h1 className="text-4xl font-bold">Coverage</h1>
      <p className="mt-2 text-slate-500">Check availability at your address, see where we're live, and request expansion to your area.</p>
      <div className="mt-8"><CoverageChecker /></div>
      <div className="mt-8 grid gap-6 lg:grid-cols-3">
        <div className="lg:col-span-2"><CoverageMap zones={zones?.results ?? []} hotspots={hotspots ?? []} /></div>
        <Card title="Service areas">
          <ul className="space-y-2">{(zones?.results ?? []).map((z: any) => <li key={z.id} className="flex items-center justify-between text-sm"><span>{z.name}</span><Badge>{z.status}</Badge></li>)}</ul>
        </Card>
      </div>
      <section id="hotspots" className="mt-14 scroll-mt-20">
        <h2 className="text-2xl font-bold">Public Wi-Fi hotspots</h2>
        <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{(hotspots ?? []).map((h: any) => (
          <a key={h.id} href={`/wifi/${h.slug}`} className="card p-5 hover:shadow-lg"><p className="font-semibold">{h.name}</p><p className="text-sm text-slate-500">{h.address}</p><Badge className="mt-2">{h.status}</Badge></a>))}</div>
      </section>
      <section className="mt-14">
        <h2 className="text-2xl font-bold">Community expansion progress</h2>
        {progress?.length ? <div className="mt-4 grid gap-4 md:grid-cols-2">{progress.map((p: any) => (
          <Card key={p.name} title={p.name} subtitle={p.zone}><Badge>{p.status}</Badge><p className="mt-2 text-sm text-slate-500">{p.interested_households} households interested{p.target_date ? ` · target ${p.target_date}` : ""}</p>{p.note && <p className="mt-1 text-sm">{p.note}</p>}</Card>))}</div>
          : <p className="mt-3 text-slate-500">No public expansion projects yet. Register interest above — areas with the most demand are prioritised.</p>}
      </section>
    </div>
  );
}
