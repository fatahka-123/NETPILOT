"use client";
import { Check } from "lucide-react";
import { CUSTOMER_ROLES } from "@/lib/portals";
import { useAuth } from "@/lib/auth";
import { kes } from "@/lib/format";
import { Button } from "../ui";

export default function PackageCard({ p, cta = "Choose plan", href }: { p: any; cta?: string; href?: string }) {
  const { user } = useAuth();
  const customer = !!user && CUSTOMER_ROLES.includes(user.role);
  const period = { day: "day", week: "week", month: "month", hour: "session" }[p.billing_period as string] || p.billing_period;
  return (
    <div className={`card relative flex flex-col p-6 ${p.is_featured ? "ring-2 ring-electric-500" : ""}`}>
      {p.is_featured && <span className="absolute -top-3 left-6 rounded-full bg-electric-500 px-3 py-1 text-xs font-semibold text-white">Most popular</span>}
      <h3 className="text-lg font-semibold">{p.name}</h3>
      {p.internet && p.category !== "hotspot" && <p className="mt-1 text-sm text-slate-500">{Number(p.internet.download_mbps)} Mbps down · {Number(p.internet.upload_mbps)} Mbps up</p>}
      <p className="mt-4 text-3xl font-extrabold text-navy-800 dark:text-white">{kes(p.price)}<span className="text-base font-medium text-slate-500">/{period}</span></p>
      <ul className="mt-4 flex-1 space-y-2 text-sm">
        {(p.features || []).map((f: string) => <li key={f} className="flex gap-2"><Check className="h-4 w-4 shrink-0 text-emerald-500" />{f}</li>)}
      </ul>
      <Button href={customer ? `/portal/subscribe?package=${p.id}` : href || `/join?package=${p.id}`} className="mt-6 w-full" variant={p.is_featured ? "primary" : "outline"}>{cta}</Button>
      <p className="mt-2 text-center text-xs text-slate-500">Speeds are "up to" and may vary with Wi-Fi and devices.</p>
    </div>
  );
}
