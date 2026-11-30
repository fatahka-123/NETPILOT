"use client";
import { BadgeDollarSign, BarChart3, GraduationCap, Handshake, Wifi } from "lucide-react";
import { useState } from "react";
import { ResourceForm } from "@/components/ResourcePage";
import { Alert, Button, Card } from "@/components/ui";
import { post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useApi } from "@/lib/hooks";

export default function Partners() {
  const { user } = useAuth();
  const { data: tiers } = useApi<any>("/partners/tiers/");
  const [done, setDone] = useState(false);
  return (
    <>
      <section className="bg-navy-800 py-16 text-white"><div className="mx-auto max-w-7xl px-4 sm:px-6">
        <h1 className="text-4xl font-bold text-white">Partner & reseller programme</h1>
        <p className="mt-3 max-w-2xl text-lg text-navy-100">Grow with NetPilot: refer customers, resell packages, or host public Wi-Fi at your venue — and earn transparent commission.</p>
        <div className="mt-6 flex gap-3"><Button href="#apply">Apply now</Button><Button href="/partner-portal" variant="outline" className="!bg-transparent !text-white">Partner login</Button></div>
      </div></section>
      <section className="mx-auto max-w-7xl px-4 py-16 sm:px-6">
        <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
          {[[Handshake, "Resellers & referral agents", "Earn commission on every paying customer you bring, for up to 12 months."], [Wifi, "Hotspot venues", "Malls, cafés and estates share revenue from Wi-Fi sales."],
            [BarChart3, "Live partner dashboard", "Track leads, customers, sales and commission statements."], [GraduationCap, "Training materials", "Sales guides and product training in the portal."]].map(([I, t, d]: any) => (
            <div key={t} className="card p-6"><I className="h-6 w-6 text-electric-500" /><h3 className="mt-3 font-semibold">{t}</h3><p className="mt-1 text-sm text-slate-500">{d}</p></div>))}
        </div>
        {tiers?.results?.length > 0 && <div className="mt-12"><h2 className="text-2xl font-bold">Reseller tiers</h2>
          <div className="mt-4 grid gap-4 md:grid-cols-3">{tiers.results.map((t: any) => <Card key={t.id} title={t.name}><p className="text-3xl font-bold">{Number(t.commission_percent)}%</p><p className="text-sm text-slate-500">from {t.min_active_customers} active customers</p></Card>)}</div></div>}
        <div id="apply" className="mt-16 grid scroll-mt-20 gap-8 lg:grid-cols-3">
          <div><h2 className="flex items-center gap-2 text-2xl font-bold"><BadgeDollarSign className="h-6 w-6 text-electric-500" />Apply</h2>
            <p className="mt-2 text-slate-500">Applications are reviewed by our partnerships team, usually within 2 working days. Commission terms are shown in your agreement.</p></div>
          <Card className="lg:col-span-2">
            {done ? <Alert tone="success">Application received. We'll contact you soon.</Alert> : (
              <ResourceForm submitLabel="Submit application" fields={[
                { name: "business_name", required: true }, { name: "contact_name", required: true }, { name: "phone", type: "tel", required: true },
                { name: "email", type: "email", required: true }, { name: "partner_type", type: "select", required: true, options: [{ value: "reseller", label: "Reseller" }, { value: "referral", label: "Referral agent" }, { value: "hotspot", label: "Hotspot venue" }, { value: "installer", label: "Installation partner" }] },
                { name: "kra_pin", label: "KRA PIN" }, ...(user ? [] : [{ name: "password", type: "password" as const, required: true, hint: "Creates your partner login" }]),
                { name: "accept_agreement", type: "checkbox", label: "I accept the partner agreement", required: true },
              ]} onSubmit={async (d) => { await post("/partners/partners/apply/", d); setDone(true); }} />
            )}
          </Card>
        </div>
      </section>
    </>
  );
}
