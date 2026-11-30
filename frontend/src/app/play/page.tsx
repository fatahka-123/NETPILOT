"use client";
import { ExternalLink, Heart, Plus, Search } from "lucide-react";
import { useState } from "react";
import TabbedPage from "@/components/TabbedPage";
import { Alert, Badge, Button, Card, Empty, Input, Loading, Select, useToast } from "@/components/ui";
import { del, post } from "@/lib/api";
import { useApi } from "@/lib/hooks";

function Item({ i, onWatch, watchId, onRemove }: { i: any; onWatch?: () => void; watchId?: number; onRemove?: () => void }) {
  const toast = useToast();
  return (
    <div className="card overflow-hidden">
      <div className="flex aspect-[2/3] max-h-64 w-full items-center justify-center bg-gradient-to-br from-navy-800 to-charcoal-900 text-white">{i.artwork_url ? <img src={i.artwork_url} alt="" className="h-full w-full object-cover" /> : <span className="px-3 text-center font-semibold">{i.title}</span>}</div>
      <div className="p-3">
        <p className="line-clamp-1 font-semibold">{i.title}</p>
        <p className="text-xs text-slate-500">{i.partner_name} · {i.item_type}{i.year ? ` · ${i.year}` : ""}{i.age_rating ? ` · ${i.age_rating}` : ""}</p>
        <div className="mt-2 flex gap-1">
          <Button size="sm" onClick={async () => { const r = await post(`/entertainment/items/${i.id}/open/`); if (r.url) window.open(r.url, "_blank", "noopener"); else toast("This title isn't linked yet", "error"); }}><ExternalLink className="h-3 w-3" />Open</Button>
          {onWatch && <Button size="sm" variant="outline" aria-label="Add to watchlist" onClick={onWatch}><Plus className="h-3 w-3" /></Button>}
          {watchId && onRemove && <Button size="sm" variant="ghost" onClick={onRemove}>Remove</Button>}
        </div>
      </div>
    </div>
  );
}

function Browse() {
  const toast = useToast();
  const [q, setQ] = useState(""); const [type, setType] = useState(""); const [family, setFamily] = useState(false); const [partner, setPartner] = useState("");
  const partners = useApi<any>("/entertainment/partners/");
  const featured = useApi<any[]>("/entertainment/items/recommended/");
  const packages = useApi<any>("/entertainment/packages/");
  const { data, loading } = useApi<any>(`/entertainment/items/?search=${encodeURIComponent(q)}&item_type=${type}&partner=${partner}${family ? "&family=true" : ""}`);
  const watch = (id: number) => post("/entertainment/watchlist/", { item: id }).then(() => toast("Added to watchlist")).catch((e) => toast(e.message, "error"));
  return (
    <div className="space-y-6">
      <Alert tone="info">NetPilot Entertainment is a discovery hub. Titles open on licensed partner services; subscriptions to those services are separate unless bundled with your NetPilot package.</Alert>
      {(packages.data?.results ?? []).filter((p: any) => p.is_active).length > 0 && <div className="grid gap-3 md:grid-cols-3">{packages.data.results.filter((p: any) => p.is_active).map((p: any) => <Card key={p.id} title={p.name}><p className="text-sm">{p.description}</p>{p.bundle && <Button size="sm" className="mt-2" href="/portal/subscribe">See bundle</Button>}</Card>)}</div>}
      {featured.data && featured.data.length > 0 && !q && <div><h2 className="mb-2 font-semibold">Picked for you</h2><div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-6">{featured.data.slice(0, 6).map((i) => <Item key={i.id} i={i} onWatch={() => watch(i.id)} />)}</div></div>}
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-[220px] flex-1"><Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" /><Input className="pl-9" placeholder="Search movies, shows, music, podcasts…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search" /></div>
        <Select value={type} onChange={(e) => setType(e.target.value)} placeholder="All types" options={["movie", "series", "album", "playlist", "podcast", "event", "channel"]} />
        <Select value={partner} onChange={(e) => setPartner(e.target.value)} placeholder="All partners" options={(partners.data?.results ?? []).map((p: any) => ({ value: p.id, label: p.name }))} />
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={family} onChange={(e) => setFamily(e.target.checked)} />Family-friendly</label>
      </div>
      {loading ? <Loading /> : data?.results?.length ? <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-6">{data.results.map((i: any) => <Item key={i.id} i={i} onWatch={() => watch(i.id)} />)}</div> : <Empty title="Nothing here yet">Partners and titles are added by NetPilot as licensing agreements are signed.</Empty>}
    </div>
  );
}

function Watchlist() {
  const { data, loading, reload } = useApi<any>("/entertainment/watchlist/");
  if (loading) return <Loading />;
  if (!data?.results?.length) return <Empty title="Your watchlist is empty" />;
  return <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-6">{data.results.map((w: any) => w.item_detail && <Item key={w.id} i={w.item_detail} watchId={w.id} onRemove={async () => { await del(`/entertainment/watchlist/${w.id}/`); reload(); }} />)}</div>;
}

function Accounts() {
  const toast = useToast();
  const partners = useApi<any>("/entertainment/partners/");
  const links = useApi<any>("/entertainment/partner-links/");
  const linked = new Map((links.data?.results ?? []).map((l: any) => [l.partner, l]));
  return (
    <div className="grid gap-4 md:grid-cols-3">{(partners.data?.results ?? []).map((p: any) => {
      const l: any = linked.get(p.id);
      return <Card key={p.id} title={p.name} subtitle={p.partner_type}>
        <p className="text-sm text-slate-500">{p.description}</p>
        {l ? <><Badge tone={l.status === "active" ? "green" : "slate"}>{l.status === "unknown" ? "Linked (status not shared by partner)" : l.status}</Badge><Button size="sm" variant="ghost" className="ml-2" onClick={async () => { await del(`/entertainment/partner-links/${l.id}/`); links.reload(); }}>Unlink</Button></>
          : <Button size="sm" className="mt-2" onClick={async () => { try { await post("/entertainment/partner-links/", { partner: p.id }); links.reload(); } catch (e: any) { toast(e.message, "error"); } }}><Heart className="h-3 w-3" />I use this service</Button>}
        {p.website && <a className="link mt-2 block text-sm" href={p.website} target="_blank" rel="noopener">Visit {p.name}</a>}
      </Card>; })}</div>
  );
}

export default function Play() {
  return <TabbedPage title="NetPilot Entertainment" subtitle="Discover movies, shows, music, podcasts and live events from licensed partners" tabs={[{ value: "browse", label: "Discover", render: () => <Browse /> }, { value: "watchlist", label: "My watchlist", render: () => <Watchlist /> }, { value: "accounts", label: "My services", render: () => <Accounts /> }]} />;
}
