"use client";
import { ask } from "@/components/Dialogs";
import { BadgeCheck, CalendarDays, Flag, MapPin, MessageCircle, Pin, Star } from "lucide-react";
import { useState } from "react";
import ResourcePage from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { Badge, Button, Card, Empty, Field, Input, Loading, Modal, Select, Textarea, useToast } from "@/components/ui";
import { post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt, kes } from "@/lib/format";
import { useApi } from "@/lib/hooks";

function useZone() {
  const zones = useApi<any>("/coverage/zones/?page_size=100");
  const [zone, setZone] = useState("");
  const picker = <Select value={zone} onChange={(e) => setZone(e.target.value)} placeholder="All neighbourhoods" options={(zones.data?.results ?? []).map((z: any) => ({ value: z.id, label: z.name }))} aria-label="Neighbourhood" />;
  return { zone, picker, zones: zones.data?.results ?? [] };
}

function FlagBtn({ type, id }: { type: string; id: number }) {
  const toast = useToast();
  return <button aria-label="Report" className="text-slate-400 hover:text-red-500" onClick={async () => { const r = await ask("Why are you reporting this? (spam, fraud, abuse, inappropriate, privacy, other — add details)", { multiline: true }); if (!r) return; const key = ["spam", "fraud", "abuse", "inappropriate", "privacy"].find((k) => r.toLowerCase().includes(k)) || "other"; await post("/community/flags/", { content_type: type, object_id: id, reason: key, details: r }); toast("Reported to moderators"); }}><Flag className="h-4 w-4" /></button>;
}

function Feed() {
  const toast = useToast();
  const { zone, picker, zones } = useZone();
  const posts = useApi<any>(`/community/posts/?zone=${zone}`);
  const [f, setF] = useState<any>({ kind: "discussion" });
  const [comments, setComments] = useState<Record<number, string>>({});
  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <div className="space-y-4 lg:col-span-2">
        <div className="flex justify-end">{picker}</div>
        {posts.loading ? <Loading /> : (posts.data?.results ?? []).map((p: any) => (
          <Card key={p.id}>
            <div className="flex items-start justify-between"><div><p className="flex items-center gap-2 font-semibold">{p.is_pinned && <Pin className="h-4 w-4 text-electric-500" />}{p.title}{p.is_official && <Badge tone="blue">NetPilot</Badge>}</p><p className="text-xs text-slate-500">{p.author_display} · {p.kind} · {dt(p.created_at)}</p></div><FlagBtn type="post" id={p.id} /></div>
            <p className="mt-2 whitespace-pre-line text-sm">{p.body}</p>{p.image && <img src={p.image} alt="" className="mt-2 max-h-72 rounded-xl" />}
            <form className="mt-3 flex gap-2" onSubmit={async (e) => { e.preventDefault(); try { await post("/community/comments/", { post: p.id, body: comments[p.id] }); setComments({ ...comments, [p.id]: "" }); toast("Comment posted"); } catch (x: any) { toast(x.message, "error"); } }}>
              <Input placeholder="Write a comment…" value={comments[p.id] || ""} onChange={(e) => setComments({ ...comments, [p.id]: e.target.value })} aria-label="Comment" required /><Button size="sm" type="submit"><MessageCircle className="h-4 w-4" /></Button></form>
          </Card>))}
        {!posts.loading && !posts.data?.results?.length && <Empty title="No posts in this neighbourhood yet" />}
      </div>
      <Card title="Share with your neighbours">
        <form className="space-y-3" onSubmit={async (e) => { e.preventDefault(); try { await post("/community/posts/", f); toast("Posted"); setF({ kind: "discussion" }); posts.reload(); } catch (x: any) { toast(x.message, "error"); } }}>
          <Field label="Type"><Select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })} options={[{ value: "discussion", label: "Discussion" }, { value: "announcement", label: "Local announcement" }, { value: "news", label: "Community news" }, { value: "notice", label: "Public notice" }, { value: "info", label: "Neighbourhood info" }]} /></Field>
          <Field label="Neighbourhood"><Select value={f.zone || ""} onChange={(e) => setF({ ...f, zone: e.target.value || null })} placeholder="Choose" options={zones.map((z: any) => ({ value: z.id, label: z.name }))} /></Field>
          <Field label="Title"><Input value={f.title || ""} onChange={(e) => setF({ ...f, title: e.target.value })} required /></Field>
          <Field label="Message"><Textarea value={f.body || ""} onChange={(e) => setF({ ...f, body: e.target.value })} required /></Field>
          <Button type="submit" className="w-full">Post</Button>
          <p className="text-xs text-slate-500">Be respectful. Posts are moderated; only your first name and initial are shown.</p>
        </form>
      </Card>
    </div>
  );
}

function Classifieds() {
  const toast = useToast();
  const { zone, picker } = useZone();
  const [kind, setKind] = useState("");
  const { data, loading, reload } = useApi<any>(`/community/listings/?zone=${zone}&kind=${kind}`);
  const [creating, setCreating] = useState(false);
  const [f, setF] = useState<any>({ kind: "sell", contact_via_platform: true });
  return (
    <div>
      <div className="mb-4 flex flex-wrap justify-end gap-2"><Select value={kind} onChange={(e) => setKind(e.target.value)} placeholder="All types" options={[{ value: "sell", label: "For sale" }, { value: "wanted", label: "Wanted" }, { value: "product", label: "Local product" }, { value: "service", label: "Local service" }, { value: "business_ad", label: "Business ad" }, { value: "offer", label: "Offer" }]} />{picker}<Button onClick={() => setCreating(true)}>Post a listing</Button></div>
      {loading ? <Loading /> : <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{(data?.results ?? []).map((l: any) => (
        <Card key={l.id}><div className="flex justify-between"><Badge tone={l.is_promoted ? "amber" : "blue"}>{l.is_promoted ? "Promoted" : l.kind}</Badge><FlagBtn type="listing" id={l.id} /></div>
          {l.images?.[0] && <img src={l.images[0]} alt="" className="mt-2 h-36 w-full rounded-xl object-cover" />}
          <p className="mt-2 font-semibold">{l.title}</p>{l.price && <p className="font-bold">{kes(l.price)}</p>}<p className="line-clamp-3 text-sm text-slate-500">{l.description}</p><p className="mt-1 text-xs text-slate-500">{l.author_display} · {dt(l.created_at)}</p>
          <Button size="sm" variant="outline" className="mt-3" onClick={async () => { const m = await ask("Message to the seller", { multiline: true, okLabel: "Send" }); if (!m) return; await post(`/community/listings/${l.id}/contact/`, { message: m }); toast("Message sent — the seller will reply by email"); }}>Contact</Button>
        </Card>))}</div>}
      <Modal open={creating} onClose={() => setCreating(false)} title="Post a listing">
        <form className="space-y-3" onSubmit={async (e) => { e.preventDefault(); try { await post("/community/listings/", f); setCreating(false); reload(); toast("Listing submitted"); } catch (x: any) { toast(x.message, "error"); } }}>
          <Field label="Type"><Select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })} options={["sell", "wanted", "product", "service", "business_ad", "offer"]} /></Field>
          <Field label="Title"><Input value={f.title || ""} onChange={(e) => setF({ ...f, title: e.target.value })} required /></Field>
          <Field label="Price (KES, optional)"><Input type="number" value={f.price || ""} onChange={(e) => setF({ ...f, price: e.target.value || null })} /></Field>
          <Field label="Description"><Textarea value={f.description || ""} onChange={(e) => setF({ ...f, description: e.target.value })} required /></Field>
          <Button type="submit">Submit</Button></form>
      </Modal>
    </div>
  );
}

function Events() {
  const toast = useToast();
  const { zone, picker } = useZone();
  const { data, loading, reload } = useApi<any>(`/community/events/?zone=${zone}`);
  return (
    <div><div className="mb-4 flex justify-end">{picker}</div>
      {loading ? <Loading /> : <div className="grid gap-4 md:grid-cols-2">{(data?.results ?? []).map((e: any) => (
        <Card key={e.id} title={e.title} subtitle={<span className="flex items-center gap-2"><CalendarDays className="h-4 w-4" />{dt(e.starts_at)}</span>} action={e.is_sponsored && <Badge tone="amber">Sponsored{e.sponsor ? ` · ${e.sponsor}` : ""}</Badge>}>
          <p className="flex items-center gap-1 text-sm text-slate-500"><MapPin className="h-4 w-4" />{e.venue}</p><p className="mt-2 whitespace-pre-line text-sm">{e.description}</p>
          <p className="mt-2 text-xs text-slate-500">{e.registered} registered{e.capacity ? ` · capacity ${e.capacity}` : ""}</p>
          <div className="mt-3 flex gap-2"><Button size="sm" onClick={async () => { try { await post(`/community/events/${e.id}/register/`, { attendees: 1 }); toast("You're registered"); reload(); } catch (x: any) { toast(x.message, "error"); } }}>Register</Button><Button size="sm" variant="ghost" onClick={async () => { await post(`/community/events/${e.id}/unregister/`); reload(); }}>Cancel</Button></div>
        </Card>))}</div>}
      <div className="mt-6"><ResourcePage title="Organise an event" endpoint="/community/events/?mine=1" createEndpoint="/community/events/" canCreate columns={[{ key: "title", label: "My events" }, { key: "status", label: "Status" }]}
        fields={[{ name: "title", required: true }, { name: "description", type: "textarea", required: true }, { name: "venue", required: true }, { name: "zone", type: "select", optionsFrom: { endpoint: "/coverage/zones/", label: "name" } }, { name: "starts_at", type: "datetime-local", required: true }, { name: "ends_at", type: "datetime-local" }, { name: "capacity", type: "number" }]} /></div>
    </div>
  );
}

function Polls() {
  const toast = useToast();
  const { data, loading, reload } = useApi<any>("/community/polls/");
  const [q, setQ] = useState(""); const [opts, setOpts] = useState("");
  if (loading) return <Loading />;
  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <div className="space-y-4 lg:col-span-2">{(data?.results ?? []).map((p: any) => {
        const total = Object.values(p.results || {}).reduce((a: number, b: any) => a + b, 0) as number;
        return <Card key={p.id} title={p.question} subtitle={`${p.author_display} · ${total} votes${p.closes_at ? ` · closes ${dt(p.closes_at)}` : ""}`}>
          {p.options.map((o: any) => { const n = p.results?.[o.id] || 0; const pct = total ? Math.round((100 * n) / total) : 0;
            return <button key={o.id} className="relative mb-2 block w-full overflow-hidden rounded-xl border border-slate-200 p-3 text-left text-sm dark:border-white/10" onClick={async () => { try { await post(`/community/polls/${p.id}/vote/`, { option: o.id }); reload(); } catch (x: any) { toast(x.message, "error"); } }}>
              <span className="absolute inset-y-0 left-0 bg-electric-500/15" style={{ width: `${pct}%` }} /><span className="relative flex justify-between"><span>{o.text}</span><span>{pct}%</span></span></button>; })}
        </Card>; })}</div>
      <Card title="Ask the community">
        <form className="space-y-3" onSubmit={async (e) => { e.preventDefault(); try { await post("/community/polls/", { question: q, option_texts: opts.split("\n").map((s) => s.trim()).filter(Boolean) }); setQ(""); setOpts(""); reload(); } catch (x: any) { toast(x.message, "error"); } }}>
          <Field label="Question"><Input value={q} onChange={(e) => setQ(e.target.value)} required /></Field>
          <Field label="Options (one per line, 2–8)"><Textarea value={opts} onChange={(e) => setOpts(e.target.value)} required /></Field><Button type="submit">Create poll</Button></form>
      </Card>
    </div>
  );
}

function Directory() {
  const toast = useToast();
  const { data, loading } = useApi<any>("/community/businesses/");
  if (loading) return <Loading />;
  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{(data?.results ?? []).map((b: any) => (
        <Card key={b.id} title={<span className="flex items-center gap-1">{b.name}{b.is_verified && <BadgeCheck className="h-4 w-4 text-electric-500" />}</span>} subtitle={b.category}>
          <p className="line-clamp-3 text-sm">{b.description}</p><p className="mt-2 flex items-center gap-1 text-xs text-slate-500"><MapPin className="h-3 w-3" />{b.address}</p>
          {b.review_count > 0 && <p className="flex items-center gap-1 text-xs"><Star className="h-3 w-3 fill-amber-400 text-amber-400" />{(+b.rating).toFixed(1)} ({b.review_count})</p>}
          {b.phone && <a className="link mt-2 block text-sm" href={`tel:${b.phone}`}>{b.phone}</a>}
          <Button size="sm" variant="ghost" className="mt-2" onClick={async () => { const r = await ask("Rating 1–5"); const body = r && await ask("Your review", { multiline: true }); if (!r || !body) return; try { await post("/community/business-reviews/", { business: b.id, rating: +r, body }); toast("Review submitted"); } catch (x: any) { toast(x.message, "error"); } }}>Review</Button>
        </Card>))}</div>
      <ResourcePage title="List your business" endpoint="/community/businesses/?mine=1" createEndpoint="/community/businesses/" canCreate canEdit columns={[{ key: "name", label: "My businesses" }, { key: "is_verified", label: "Verified", render: (b: any) => b.is_verified ? "Yes" : "Pending" }]}
        fields={[{ name: "name", required: true }, { name: "category", required: true }, { name: "description", type: "textarea" }, { name: "phone" }, { name: "address" }, { name: "zone", type: "select", optionsFrom: { endpoint: "/coverage/zones/", label: "name" } }]} />
    </div>
  );
}

function Feedback() {
  const toast = useToast();
  const [f, setF] = useState<any>({ topic: "network" });
  return <Card title="Feedback to NetPilot" subtitle="Tell us what your neighbourhood needs — coverage, speed, services, events." className="max-w-xl">
    <form className="space-y-3" onSubmit={async (e) => { e.preventDefault(); try { await post("/community/feedback/", f); toast("Thank you — our team reads every message"); setF({ topic: "network" }); } catch (x: any) { toast(x.message, "error"); } }}>
      <Field label="Topic"><Select value={f.topic} onChange={(e) => setF({ ...f, topic: e.target.value })} options={["network", "coverage", "pricing", "support", "community", "other"]} /></Field>
      <Field label="Message"><Textarea value={f.body || ""} onChange={(e) => setF({ ...f, body: e.target.value })} required /></Field><Button type="submit">Send</Button></form>
  </Card>;
}

export default function Community() {
  const { can } = useAuth();
  return <TabbedPage title="NetPilot Community" subtitle="Your neighbourhood online — news, classifieds, events, polls and local businesses" tabs={[
    { value: "feed", label: "Feed", render: () => <Feed /> }, { value: "classifieds", label: "Classifieds", render: () => <Classifieds /> }, { value: "events", label: "Events", render: () => <Events /> },
    { value: "polls", label: "Polls", render: () => <Polls /> }, { value: "directory", label: "Local businesses", render: () => <Directory /> }, { value: "feedback", label: "Feedback", render: () => <Feedback /> },
    ...(can("community.moderate") ? [{ value: "moderation", label: "Moderation", render: () => <ResourcePage title="Reports" endpoint="/community/flags/" filters={[{ name: "status", label: "Status", options: ["open", "actioned", "dismissed"] }]}
      columns={[{ key: "content_type", label: "Type" }, { key: "object_id", label: "ID" }, { key: "reason", label: "Reason" }, { key: "details", label: "Details" }, { key: "status", label: "Status" }]}
      actions={[{ label: "Remove content", endpoint: (f: any) => `/community/flags/${f.id}/handle/`, body: () => ({ status: "actioned" }), show: (f: any) => f.status === "open" }, { label: "Dismiss", endpoint: (f: any) => `/community/flags/${f.id}/handle/`, body: () => ({ status: "dismissed" }), show: (f: any) => f.status === "open" }]} /> }] : []),
  ]} />;
}
