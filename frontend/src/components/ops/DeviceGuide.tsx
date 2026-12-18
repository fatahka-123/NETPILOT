"use client";
/** Install & configuration guides for every device (content: src/content/deviceGuides.json — also exported to
 *  docs/DEVICE_SETUP_GUIDE.md). Printable; each guide has an anchor (#starlink, #olt …) the device pages link to. */
import clsx from "clsx";
import { useEffect, useState } from "react";
import { Battery, Box, Check, CheckCircle2, Copy, Cpu, Network, Printer, Radio, RadioTower, Router as RouterIcon, Satellite, Server, ShieldCheck, Smartphone, Wifi, Wrench } from "lucide-react";
import { Button, Card, PageHeader } from "@/components/ui";
import data from "@/content/deviceGuides.json";

const ICONS: Record<string, any> = { Satellite, Router: RouterIcon, ShieldCheck, Cpu, Wifi, RadioTower, Radio, Server, Box, Smartphone, Network, Battery, Wrench };
type Step = { t: string; d: string; code?: string };
type Guide = { id: string; title: string; icon: string; what: string; need: string[]; steps: Step[]; check: string; tips: string[] };

function Code({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <div className="mt-2 flex items-start gap-2 rounded-lg bg-slate-900 p-3 font-mono text-xs text-slate-100">
      <pre className="flex-1 whitespace-pre-wrap break-all">{text}</pre>
      <button type="button" aria-label="Copy" className="rounded p-1 text-slate-300 hover:bg-white/10 print:hidden"
        onClick={() => { navigator.clipboard?.writeText(text); setDone(true); setTimeout(() => setDone(false), 1500); }}>{done ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}</button>
    </div>);
}

export function DeviceGuide() {
  const guides = data.guides as Guide[];
  const [open, setOpen] = useState<string>("");
  useEffect(() => {
    const pick = () => { const h = window.location.hash.replace("#", ""); if (h) { setOpen(h); setTimeout(() => document.getElementById(h)?.scrollIntoView({ behavior: "smooth" }), 50); } };
    pick();
    window.addEventListener("hashchange", pick);
    return () => window.removeEventListener("hashchange", pick);
  }, []);
  return (
    <div className="space-y-6">
      <PageHeader title="Install & setup guides" subtitle={data.intro} back="/admin/devices"
        actions={<div className="flex gap-2 print:hidden"><Button variant="outline" onClick={() => setOpen(open === "*" ? "" : "*")}>{open === "*" ? "Close all" : "Open all"}</Button>
          <Button variant="outline" onClick={() => { setOpen("*"); setTimeout(() => window.print(), 300); }}><Printer className="h-4 w-4" />Print</Button></div>} />
      <Card title="New site: do it in this order" className="print:hidden">
        <ol className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {guides.map((g, i) => { const I = ICONS[g.icon] || Box; return (
            <li key={g.id}><a href={`#${g.id}`} onClick={() => setOpen(g.id)} className="flex items-center gap-2 rounded-lg p-2 text-sm hover:bg-slate-50 dark:hover:bg-white/5">
              <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-electric-500 text-xs font-bold text-white">{i + 1}</span><I className="h-4 w-4 text-electric-600" />{g.title}</a></li>); })}
        </ol>
      </Card>
      {guides.map((g, i) => { const I = ICONS[g.icon] || Box; const isOpen = open === "*" || open === g.id; return (
        <section key={g.id} id={g.id} className="card scroll-mt-20 break-inside-avoid" data-guide={g.id}>
          <button type="button" onClick={() => setOpen(isOpen ? "" : g.id)} className="np-pad flex w-full items-center gap-3 text-left" aria-expanded={isOpen}>
            <span className="rounded-xl bg-electric-50 p-2.5 text-electric-600 dark:bg-electric-500/10"><I className="h-5 w-5" /></span>
            <span className="flex-1"><span className="block text-xs text-slate-500">Step {i + 1}</span><span className="block font-semibold">{g.title}</span>
              <span className="block text-sm text-slate-500">{g.what}</span></span>
            <span className="text-sm text-electric-600 print:hidden">{isOpen ? "Hide" : "Show steps"}</span>
          </button>
          <div className={clsx("np-pad space-y-4 border-t pt-4 dark:border-white/10", !isOpen && "hidden print:block")}>
            {g.need.length > 0 && <div><p className="label">You need</p><ul className="list-disc space-y-1 pl-5 text-sm">{g.need.map((n) => <li key={n}>{n}</li>)}</ul></div>}
            <ol className="space-y-4">{g.steps.map((s, n) => (
              <li key={s.t} className="flex gap-3">
                <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-electric-500 text-xs font-bold text-white">{n + 1}</span>
                <div className="min-w-0 flex-1"><p className="font-semibold">{s.t}</p><p className="text-sm text-slate-600 dark:text-slate-300">{s.d}</p>{s.code && <Code text={s.code} />}</div>
              </li>))}</ol>
            {g.check && <p className="flex gap-2 rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-200"><CheckCircle2 className="h-5 w-5 shrink-0" /><span><b>Check it worked: </b>{g.check}</span></p>}
            {g.tips.length > 0 && <div><p className="label">Tips</p><ul className="list-disc space-y-1 pl-5 text-sm text-slate-600 dark:text-slate-300">{g.tips.map((t) => <li key={t}>{t}</li>)}</ul></div>}
          </div>
        </section>); })}
    </div>
  );
}
