"use client";
import { useAuth } from "@/lib/auth";
import { CUSTOMER_ROLES } from "@/lib/portals";
import { Sparkles } from "lucide-react";
import { useState } from "react";
import PackageCard from "@/components/public/PackageCard";
import { Alert, Button, Card, Field, Input, Loading, Select, Tabs } from "@/components/ui";
import { post } from "@/lib/api";
import { kes } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const TABS = [
  { value: "residential", label: "Residential" }, { value: "business", label: "Business" }, { value: "gaming", label: "Gaming" },
  { value: "student", label: "Student" }, { value: "institutional", label: "Institutional" }, { value: "short", label: "Daily & weekly" },
  { value: "hotspot", label: "Public Wi-Fi" }, { value: "bundles", label: "Bundles" },
];

export default function Packages() {
  const [tab, setTab] = useState("residential");
  const url = tab === "bundles" ? "/catalog/bundles/" : tab === "hotspot" ? "/catalog/products/?category=hotspot"
    : tab === "short" ? "/catalog/products/?category=internet&audience=all" : `/catalog/products/?category=internet&audience=${tab}`;
  const { data, loading } = useApi<any>(url);
  const { user } = useAuth();
  const customer = !!user && CUSTOMER_ROLES.includes(user.role);  // already signed in: go to checkout, not sign-up
  const [need, setNeed] = useState({ household_members: 3, devices: 6, streaming: "hd", gaming: false, remote_work: false, budget: "" });
  const [rec, setRec] = useState<any>(null);
  const [err, setErr] = useState("");
  const items = (data?.results ?? []).filter((p: any) => tab !== "short" || ["day", "week"].includes(p.billing_period));

  return (
    <div className="mx-auto max-w-7xl px-4 py-16 sm:px-6">
      <h1 className="text-4xl font-bold">Packages & pricing</h1>
      <p className="mt-2 text-slate-500">Transparent prices in KES. Pay and renew with M-Pesa. Installation fee may apply — confirmed after a site survey.</p>
      <div className="mt-8"><Tabs tabs={TABS} value={tab} onChange={setTab} /></div>
      {loading ? <Loading /> : tab === "bundles" ? (
        <div className="grid gap-6 md:grid-cols-3">{items.map((b: any) => (
          <Card key={b.id} title={b.name} subtitle={b.description}>
            <p className="text-3xl font-extrabold">{kes(b.price)}<span className="text-base font-medium text-slate-500">/month</span></p>
            {Number(b.savings) > 0 && <p className="mt-1 text-sm font-medium text-emerald-600">Save {kes(b.savings)} vs separately</p>}
            <ul className="mt-3 space-y-1 text-sm">{b.product_details.map((p: any) => <li key={p.id}>• {p.name}</li>)}</ul>
            <Button href={customer ? `/portal/subscribe` : `/join?bundle=${b.id}`} className="mt-5 w-full">Choose bundle</Button>
          </Card>))}</div>
      ) : (
        <div className="grid gap-6 md:grid-cols-3">{items.map((p: any) => <PackageCard key={p.id} p={p} href={tab === "hotspot" ? "/coverage#hotspots" : undefined} cta={tab === "hotspot" ? "Find a hotspot" : "Choose plan"} />)}</div>
      )}

      {tab !== "bundles" && tab !== "hotspot" && items.some((p: any) => p.internet) && (
        <Card className="mt-10" title="Speed comparison">
          <div className="space-y-3">{items.filter((p: any) => p.internet).map((p: any) => {
            const max = Math.max(...items.filter((x: any) => x.internet).map((x: any) => Number(x.internet.download_mbps)));
            return <div key={p.id} className="grid grid-cols-[140px_1fr_80px] items-center gap-3 text-sm"><span className="truncate font-medium">{p.name}</span>
              <div className="h-2.5 rounded-full bg-slate-100 dark:bg-white/10"><div className="h-2.5 rounded-full bg-electric-500" style={{ width: `${(100 * Number(p.internet.download_mbps)) / max}%` }} /></div>
              <span className="text-right text-slate-500">{Number(p.internet.download_mbps)} Mbps</span></div>;
          })}</div>
        </Card>
      )}

      <section id="recommend" className="mt-16 scroll-mt-20">
        <Card title={<span className="flex items-center gap-2"><Sparkles className="h-5 w-5 text-electric-500" />Find the right package</span>} subtitle="Tell us how you use the internet — we'll explain what fits.">
          <form className="grid gap-4 sm:grid-cols-3" onSubmit={async (e) => {
            e.preventDefault(); setErr("");
            try { setRec(await post("/catalog/products/recommend/", { ...need, budget: need.budget || null })); } catch (x: any) { setErr(x.message); }
          }}>
            <Field label="People at home"><Input type="number" min={1} value={need.household_members} onChange={(e) => setNeed({ ...need, household_members: +e.target.value })} /></Field>
            <Field label="Connected devices"><Input type="number" min={1} value={need.devices} onChange={(e) => setNeed({ ...need, devices: +e.target.value })} /></Field>
            <Field label="Video streaming"><Select value={need.streaming} onChange={(e) => setNeed({ ...need, streaming: e.target.value })} options={[{ value: "none", label: "None" }, { value: "sd", label: "SD" }, { value: "hd", label: "HD" }, { value: "4k", label: "4K" }]} /></Field>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={need.gaming} onChange={(e) => setNeed({ ...need, gaming: e.target.checked })} />Online gaming</label>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={need.remote_work} onChange={(e) => setNeed({ ...need, remote_work: e.target.checked })} />Remote work / video calls</label>
            <Field label="Monthly budget (optional)"><Input type="number" value={need.budget} onChange={(e) => setNeed({ ...need, budget: e.target.value })} /></Field>
            <div className="sm:col-span-3"><Button type="submit">Recommend</Button></div>
          </form>
          {err && <Alert tone="error" className="mt-4">{err}</Alert>}
          {rec && (
            <div className="mt-6 grid gap-6 lg:grid-cols-3">
              <div className="lg:col-span-1">
                <p className="text-sm text-slate-500">Estimated need</p><p className="text-3xl font-extrabold">{Number(rec.estimated_need_mbps)} Mbps</p>
                <ul className="mt-3 space-y-1 text-sm text-slate-600 dark:text-slate-300">{rec.explanation.map((x: string) => <li key={x}>• {x}</li>)}</ul>
              </div>
              <div className="grid gap-4 sm:grid-cols-3 lg:col-span-2">{rec.recommendations.map((r: any, i: number) => (
                <div key={r.product_id} className={`rounded-xl border p-4 ${i === 0 ? "border-electric-500 bg-electric-50/50 dark:bg-electric-500/10" : "border-slate-200 dark:border-white/10"}`}>
                  {i === 0 && <p className="text-xs font-semibold text-electric-600">Best fit</p>}
                  <p className="font-semibold">{r.name}</p><p className="text-sm text-slate-500">{Number(r.download_mbps)} Mbps · {kes(r.price)}/{r.period}</p>
                  <p className="mt-1 text-xs text-slate-500">{({ good: "Comfortably meets your needs", more_than_needed: "More than you need", insufficient: "May struggle at peak use", over_budget: "Above your budget" } as any)[r.fit]}</p>
                  <Button href={customer ? `/portal/subscribe?package=${r.product_id}` : `/join?package=${r.product_id}`} size="sm" className="mt-3">Choose</Button>
                </div>))}</div>
            </div>
          )}
        </Card>
      </section>
    </div>
  );
}
