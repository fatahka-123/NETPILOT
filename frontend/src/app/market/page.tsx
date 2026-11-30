"use client";
import { BadgeCheck, Search, Star } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import TabbedPage from "@/components/TabbedPage";
import { Badge, Empty, Input, Loading, Select } from "@/components/ui";
import { kes } from "@/lib/format";
import { useApi } from "@/lib/hooks";

function ListingCard({ l }: { l: any }) {
  return (
    <Link href={`/market/${l.slug}`} className="card block overflow-hidden hover:shadow-lg">
      <div className="flex h-36 items-center justify-center bg-slate-100 dark:bg-white/5">{l.images?.[0] ? <img src={l.images[0]} alt="" className="h-full w-full object-cover" /> : <span className="text-sm text-slate-400">{l.category_name}</span>}</div>
      <div className="p-4">
        <p className="line-clamp-1 font-semibold">{l.name}</p>
        <p className="flex items-center gap-1 text-xs text-slate-500">{l.vendor_name}{l.vendor_verified && <BadgeCheck className="h-3 w-3 text-electric-500" />}</p>
        <div className="mt-2 flex items-center justify-between"><span className="text-lg font-bold">{kes(l.price)}</span>{l.review_count > 0 && <span className="flex items-center gap-1 text-xs"><Star className="h-3 w-3 fill-amber-400 text-amber-400" />{(+l.rating).toFixed(1)} ({l.review_count})</span>}</div>
        {+l.compare_at_price > +l.price && <p className="text-xs text-slate-400 line-through">{kes(l.compare_at_price)}</p>}
        <div className="mt-1 flex gap-1"><Badge tone="blue">{l.listing_type}</Badge>{l.is_featured && <Badge tone="amber">Featured</Badge>}</div>
      </div>
    </Link>
  );
}

function Browse() {
  const [q, setQ] = useState(""); const [cat, setCat] = useState(""); const [type, setType] = useState(""); const [sort, setSort] = useState("-is_featured"); const [max, setMax] = useState("");
  const cats = useApi<any>("/market/categories/");
  const ads = useApi<any[]>("/market/ads/active/?placement=homepage");
  const { data, loading } = useApi<any>(`/market/listings/?search=${encodeURIComponent(q)}&category=${cat}&listing_type=${type}&ordering=${sort === "-is_featured" ? "" : sort}&max_price=${max}`);
  return (
    <div className="space-y-6">
      {ads.data && ads.data.length > 0 && <div className="grid gap-3 md:grid-cols-3">{ads.data.map((a: any) => <Link key={a.id} href={a.listing_slug ? `/market/${a.listing_slug}` : "#"} className="rounded-2xl bg-gradient-to-r from-navy-800 to-electric-600 p-4 text-white"><p className="text-xs uppercase opacity-70">Sponsored</p><p className="font-semibold">{a.listing_name || a.vendor_name}</p></Link>)}</div>}
      <div className="flex flex-wrap gap-2">
        <div className="relative min-w-[220px] flex-1"><Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" /><Input className="pl-9" placeholder="Search routers, CCTV, solar, web design…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search" /></div>
        <Select value={cat} onChange={(e) => setCat(e.target.value)} placeholder="All categories" options={(cats.data?.results ?? []).map((c: any) => ({ value: c.id, label: c.name }))} />
        <Select value={type} onChange={(e) => setType(e.target.value)} placeholder="Products & services" options={[{ value: "product", label: "Products" }, { value: "service", label: "Services" }, { value: "digital", label: "Digital" }]} />
        <Input className="w-32" type="number" placeholder="Max KES" value={max} onChange={(e) => setMax(e.target.value)} aria-label="Max price" />
        <Select value={sort} onChange={(e) => setSort(e.target.value)} options={[{ value: "-is_featured", label: "Featured" }, { value: "price", label: "Price: low to high" }, { value: "-price", label: "Price: high to low" }, { value: "-rating", label: "Top rated" }, { value: "-created_at", label: "Newest" }]} />
      </div>
      {loading ? <Loading /> : data?.results?.length ? <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">{data.results.map((l: any) => <ListingCard key={l.id} l={l} />)}</div> : <Empty title="Nothing found" />}
      <p className="text-xs text-slate-500">NetPilot Market connects you with independent vendors. Payments are held until you confirm delivery; disputes are mediated by NetPilot.</p>
    </div>
  );
}

function Favorites() {
  const { data, loading } = useApi<any>("/market/favorites/");
  if (loading) return <Loading />;
  if (!data?.results?.length) return <Empty title="No favourites yet" />;
  return <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">{data.results.map((f: any) => f.listing_detail ? <ListingCard key={f.id} l={f.listing_detail} /> : <Link key={f.id} className="card p-4" href="#">Listing #{f.listing}</Link>)}</div>;
}

export default function Market() {
  return <TabbedPage title="NetPilot Market" subtitle="Tech, home, business and professional services from verified Kenyan vendors" tabs={[{ value: "browse", label: "Browse", render: () => <Browse /> }, { value: "favorites", label: "Favourites", render: () => <Favorites /> }]} />;
}
