"use client";
import { Gauge, Home, Shield, Smartphone, Wifi } from "lucide-react";
import PackageCard from "@/components/public/PackageCard";
import { Button, Loading } from "@/components/ui";
import { useApi } from "@/lib/hooks";

export default function Residential() {
  const { data, loading } = useApi<any>("/catalog/products/?category=internet&audience=residential");
  return (
    <>
      <section className="bg-navy-800 py-16 text-white"><div className="mx-auto max-w-7xl px-4 sm:px-6">
        <h1 className="text-4xl font-bold text-white">Home internet that just works</h1>
        <p className="mt-3 max-w-2xl text-lg text-navy-100">Unlimited monthly packages for streaming, school and working from home — managed from your phone.</p>
        <div className="mt-6 flex gap-3"><Button href="/coverage">Check coverage</Button><Button href="/packages" variant="outline" className="!bg-transparent !text-white">Compare packages</Button></div>
      </div></section>
      <section className="mx-auto max-w-7xl px-4 py-16 sm:px-6">
        <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
          {[[Wifi, "Unlimited data", "Monthly home packages have no data caps."], [Smartphone, "Self-service app", "Renew, see usage and fix issues from the portal."],
            [Home, "Family controls", "Bedtime schedules, child profiles and guest Wi-Fi."], [Shield, "Secure by default", "Optional malware-blocking DNS and security checks."]].map(([I, t, d]: any) => (
            <div key={t} className="card p-6"><I className="h-6 w-6 text-electric-500" /><h3 className="mt-3 font-semibold">{t}</h3><p className="mt-1 text-sm text-slate-500">{d}</p></div>
          ))}
        </div>
        <h2 className="mt-16 text-2xl font-bold">Home packages</h2>
        {loading ? <Loading /> : <div className="mt-6 grid gap-6 md:grid-cols-3">{data?.results?.map((p: any) => <PackageCard key={p.id} p={p} />)}</div>}
        <p className="mt-8 flex items-center gap-2 text-sm text-slate-500"><Gauge className="h-4 w-4" />Not sure which speed you need? Use the <a href="/packages#recommend" className="link">package recommender</a>.</p>
      </section>
    </>
  );
}
