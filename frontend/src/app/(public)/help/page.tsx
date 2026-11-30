"use client";
import { BookOpen, CreditCard, Router, Search, Video, Wrench } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import AssistantChat from "@/components/AssistantChat";
import { Badge, Button, Card, Input } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useApi } from "@/lib/hooks";

const CATS = [{ k: "guide", label: "Installation & router guides", icon: Router }, { k: "faq", label: "FAQs", icon: BookOpen },
  { k: "policy", label: "Policies", icon: CreditCard }, { k: "", label: "Troubleshooting", icon: Wrench }];

export default function Help() {
  const { user } = useAuth();
  const [q, setQ] = useState("");
  const [res, setRes] = useState<any[] | null>(null);
  const { data } = useApi<any>("/ai/knowledge/");
  const { data: status } = useApi<any>("/network/incidents/status_page/");
  const docs = data?.results ?? [];
  return (
    <div>
      <section className="bg-navy-800 py-16 text-white"><div className="mx-auto max-w-3xl px-4 text-center sm:px-6">
        <h1 className="text-4xl font-bold text-white">How can we help?</h1>
        <form className="relative mt-6" onSubmit={async (e) => { e.preventDefault(); setRes((await api(`/ai/knowledge/search/?q=${encodeURIComponent(q)}`)).results); }}>
          <Search className="pointer-events-none absolute left-4 top-1/2 h-5 w-5 -translate-y-1/2 text-slate-400" />
          <Input aria-label="Search help articles" value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. how to renew, slow internet, router setup" className="h-14 rounded-2xl pl-12 text-base text-slate-800" />
        </form>
        <p className="mt-4 text-sm text-navy-100">Network: <Link href="/status" className="font-semibold text-white underline">{status?.overall === "operational" ? "All systems operational" : status ? "Some areas affected — see status" : "checking…"}</Link></p>
      </div></section>
      <div className="mx-auto max-w-7xl px-4 py-12 sm:px-6">
        {res && <Card className="mb-8" title={`Results for “${q}”`}>{res.length ? <ul className="divide-y divide-slate-100 dark:divide-white/5">{res.map((r) => (
          <li key={r.document_id} className="py-3"><Link href={`/help/${r.slug}`} className="font-semibold link">{r.title}</Link><p className="line-clamp-2 text-sm text-slate-500">{r.excerpt}</p></li>))}</ul>
          : <p className="text-slate-500">No articles matched. Try the assistant or contact support.</p>}</Card>}
        <div className="grid gap-8 lg:grid-cols-3">
          <div className="space-y-6 lg:col-span-2">
            {CATS.map((c) => {
              const list = c.k ? docs.filter((d: any) => d.category === c.k) : docs.filter((d: any) => /slow|no internet|troubl/i.test(d.title));
              if (!list.length) return null;
              return (
                <Card key={c.label} title={<span className="flex items-center gap-2"><c.icon className="h-5 w-5 text-electric-500" />{c.label}</span>}>
                  <ul className="space-y-2">{list.map((d: any) => <li key={d.id} className="flex items-center justify-between"><Link href={`/help/${d.slug}`} className="link">{d.title}</Link>{d.video_url && <Video className="h-4 w-4 text-slate-400" />}</li>)}</ul>
                </Card>
              );
            })}
          </div>
          <div className="space-y-6">
            <Card title="Ask the NetPilot assistant" subtitle={user ? "Answers using your account details." : "Sign in for answers about your own account."}>
              <AssistantChat assistant="customer" compact publicMode={!user} />
            </Card>
            <Card title="Contact support">
              <p className="text-sm text-slate-500">Customers can open a ticket or chat with an agent from the portal.</p>
              <div className="mt-3 flex gap-2"><Button href="/portal/support" size="sm">Open a ticket</Button><Button href="/contact" size="sm" variant="outline">Contact form</Button></div>
              <p className="mt-3 text-sm">Phone: +254 700 000 000 · <Badge>24/7 for outages</Badge></p>
            </Card>
          </div>
        </div>
      </div>
    </div>
  );
}
