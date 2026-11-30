"use client";
import { Building2, Clock, LineChart, Network, ShieldCheck, Store } from "lucide-react";
import PackageCard from "@/components/public/PackageCard";
import { Button } from "@/components/ui";
import { useApi } from "@/lib/hooks";

export default function BusinessInternet() {
  const { data } = useApi<any>("/catalog/products/?category=internet&audience=business");
  const { data: svc } = useApi<any>("/business/productivity-services/");
  return (
    <>
      <section className="bg-navy-800 py-16 text-white"><div className="mx-auto max-w-7xl px-4 sm:px-6">
        <h1 className="text-4xl font-bold text-white">Business internet & technology</h1>
        <p className="mt-3 max-w-2xl text-lg text-navy-100">Priority support, service-level reporting, multi-branch management, guest Wi-Fi, CCTV and productivity tools.</p>
        <div className="mt-6 flex gap-3"><Button href="/contact?interest=business">Talk to sales</Button><Button href="/join?type=business" variant="outline" className="!bg-transparent !text-white">Open a business account</Button></div>
      </div></section>
      <section className="mx-auto max-w-7xl px-4 py-16 sm:px-6">
        <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
          {[[Clock, "Priority support", "Faster SLA targets and technician scheduling."], [LineChart, "SLA reporting", "Uptime and incident reports for every branch."],
            [Network, "Multi-branch", "Centralised billing, branch-level access and reports."], [ShieldCheck, "Business security", "CCTV, employee access policies, guest networks."],
            [Store, "Productivity marketplace", "POS, inventory, email, hosting, domains and backup."], [Building2, "Schools & institutions", "Institutional packages and Academy licences."]].map(([I, t, d]: any) => (
            <div key={t} className="card p-6"><I className="h-6 w-6 text-electric-500" /><h3 className="mt-3 font-semibold">{t}</h3><p className="mt-1 text-sm text-slate-500">{d}</p></div>
          ))}
        </div>
        <h2 className="mt-16 text-2xl font-bold">Business packages</h2>
        <div className="mt-6 grid gap-6 md:grid-cols-3">{data?.results?.map((p: any) => <PackageCard key={p.id} p={p} cta="Get started" href={`/join?type=business&package=${p.id}`} />)}</div>
        {svc?.results?.length > 0 && <>
          <h2 className="mt-16 text-2xl font-bold">Productivity services</h2>
          <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{svc.results.map((s: any) => <div key={s.id} className="card p-5"><p className="font-semibold">{s.name}</p><p className="text-sm text-slate-500">{s.provider} · {s.category}</p></div>)}</div>
        </>}
      </section>
    </>
  );
}
