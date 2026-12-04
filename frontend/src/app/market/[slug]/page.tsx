"use client";
import { BadgeCheck, Heart, MessageSquare, Star } from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import PaymentFlow from "@/components/PaymentFlow";
import { Alert, Badge, Button, Card, Field, Input, Loading, Modal, PageHeader, Select, Textarea, useToast, ErrorState } from "@/components/ui";
import { post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt, kes } from "@/lib/format";
import { useApi } from "@/lib/hooks";

export default function ListingPage() {
  const { slug } = useParams<{ slug: string }>();
  const router = useRouter();
  const toast = useToast();
  const { user } = useAuth();
  const { data: l, loading, error } = useApi<any>(`/market/listings/${slug}/`);
  const reviews = useApi<any>(l ? `/market/reviews/?listing=${l.id}` : null);
  const [qty, setQty] = useState(1);
  const [order, setOrder] = useState<any>(null);
  const [buying, setBuying] = useState(false);
  const [addr, setAddr] = useState("");
  const [modal, setModal] = useState<"" | "quote" | "inquiry" | "review">("");
  const [form, setForm] = useState<any>({});
  const [img, setImg] = useState(0);
  if (error && !loading) return <ErrorState error={error} />;
  if (loading || !l) return <Loading />;
  const submit = async (fn: () => Promise<any>, msg: string) => { try { await fn(); toast(msg); setModal(""); setForm({}); reviews.reload(); } catch (e: any) { toast(e.message, "error"); } };
  return (
    <div>
      <PageHeader back="/market" title={l.name} subtitle={<span className="flex items-center gap-1">{l.vendor_name}{l.vendor_verified && <><BadgeCheck className="h-4 w-4 text-electric-500" />Verified vendor</>} · {l.category_name}</span>}
        actions={user && <Button variant="outline" onClick={() => post(`/market/listings/${slug}/favorite/`).then(() => toast("Saved to favourites"))}><Heart className="h-4 w-4" />Save</Button>} />
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <Card>
            <div className="flex h-72 items-center justify-center rounded-xl bg-slate-100 dark:bg-white/5">{l.images?.[img] ? <img src={l.images[img]} alt={l.name} className="h-full object-contain" /> : <span className="text-slate-400">No image</span>}</div>
            {l.images?.length > 1 && <div className="mt-2 flex gap-2">{l.images.map((s: string, i: number) => <button key={i} onClick={() => setImg(i)} className={`h-14 w-14 overflow-hidden rounded-lg border-2 ${i === img ? "border-electric-500" : "border-transparent"}`}><img src={s} alt="" className="h-full w-full object-cover" /></button>)}</div>}
            <p className="mt-4 whitespace-pre-line text-sm">{l.description}</p>
            {Object.keys(l.specifications || {}).length > 0 && <table className="mt-4 w-full text-sm"><tbody>{Object.entries(l.specifications).map(([k, v]) => <tr key={k} className="border-t border-slate-100 dark:border-white/5"><td className="py-1 pr-4 text-slate-500">{k}</td><td>{String(v)}</td></tr>)}</tbody></table>}
            {l.warranty && <p className="mt-3 text-sm">Warranty: {l.warranty}</p>}
            {l.service_area && <p className="text-sm">Service area: {l.service_area}</p>}
          </Card>
          <Card title={`Reviews (${l.review_count})`} action={user && <Button size="sm" variant="outline" onClick={() => setModal("review")}>Write a review</Button>}>
            {(reviews.data?.results ?? []).map((r: any) => (
              <div key={r.id} className="border-b border-slate-100 py-3 last:border-0 dark:border-white/5">
                <p className="flex items-center gap-1 text-sm">{Array.from({ length: 5 }, (_, i) => <Star key={i} className={`h-4 w-4 ${i < r.rating ? "fill-amber-400 text-amber-400" : "text-slate-300"}`} />)}<b className="ml-2">{r.title}</b>{r.is_verified_purchase && <Badge tone="green" className="ml-2">Verified purchase</Badge>}</p>
                <p className="mt-1 text-sm">{r.body}</p><p className="text-xs text-slate-500">{dt(r.created_at)}</p>
                {r.vendor_response && <p className="mt-2 rounded-lg bg-slate-50 p-2 text-sm dark:bg-white/5"><b>Vendor:</b> {r.vendor_response}</p>}
              </div>))}
            {!reviews.data?.results?.length && <p className="text-sm text-slate-500">No reviews yet.</p>}
          </Card>
        </div>
        <div className="space-y-6">
          <Card>
            <p className="text-3xl font-bold">{kes(l.price)}</p>{+l.compare_at_price > +l.price && <p className="text-sm text-slate-400 line-through">{kes(l.compare_at_price)}</p>}
            {l.stock != null && <p className={`mt-1 text-sm ${l.stock > 0 ? "text-emerald-600" : "text-red-600"}`}>{l.stock > 0 ? `${l.stock} in stock` : "Out of stock"}</p>}
            {!user ? <Button className="mt-4 w-full" href={`/login?next=/market/${slug}`}>Sign in to buy</Button> : order ? (
              <div className="mt-4 space-y-3"><Alert tone="info">Order {order.number} — total {kes(order.total)}. Funds are held by NetPilot until you confirm delivery.</Alert>
                <PaymentFlow amount={order.total} start={(phone) => post(`/market/orders/${order.id}/pay/`, { phone })} onDone={() => { toast("Payment confirmed"); router.push("/market/orders"); }} /></div>
            ) : buying ? (
              <form className="mt-4 space-y-3" onSubmit={async (e) => { e.preventDefault(); try { setOrder(await post("/market/orders/", { items: [{ listing: l.id, quantity: qty }], delivery_address: addr, delivery_phone: user.phone })); } catch (x: any) { toast(x.message, "error"); } }}>
                {l.listing_type === "product" && <Field label="Delivery address"><Textarea value={addr} onChange={(e) => setAddr(e.target.value)} required /></Field>}
                <Button type="submit" className="w-full">Place order — {kes(+l.price * qty)}</Button>
              </form>
            ) : (
              <div className="mt-4 space-y-2">
                {l.listing_type === "product" && <Field label="Quantity"><Input type="number" min={1} max={l.stock ?? 99} value={qty} onChange={(e) => setQty(Math.max(1, +e.target.value))} /></Field>}
                <Button className="w-full" onClick={() => setBuying(true)} disabled={l.stock === 0}>Buy now</Button>
                <Button className="w-full" variant="outline" onClick={() => setModal("quote")}>Request a quote</Button>
                <Button className="w-full" variant="ghost" onClick={() => setModal("inquiry")}><MessageSquare className="h-4 w-4" />Message vendor</Button>
              </div>
            )}
          </Card>
        </div>
      </div>
      <Modal open={modal === "quote"} onClose={() => setModal("")} title="Request a quote">
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); submit(() => post("/market/quotes/", { vendor: l.vendor, listing: l.id, details: form.details, quantity: form.quantity || 1 }), "Quote requested"); }}>
          <Field label="Quantity"><Input type="number" min={1} value={form.quantity || 1} onChange={(e) => setForm({ ...form, quantity: e.target.value })} /></Field>
          <Field label="Requirements"><Textarea value={form.details || ""} onChange={(e) => setForm({ ...form, details: e.target.value })} required /></Field><Button type="submit">Send</Button></form>
      </Modal>
      <Modal open={modal === "inquiry"} onClose={() => setModal("")} title="Message vendor">
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); submit(() => post("/market/inquiries/", { vendor: l.vendor, listing: l.id, subject: form.subject || l.name, first_message: form.body }), "Message sent"); }}>
          <Field label="Subject"><Input value={form.subject ?? l.name} onChange={(e) => setForm({ ...form, subject: e.target.value })} /></Field>
          <Field label="Message"><Textarea value={form.body || ""} onChange={(e) => setForm({ ...form, body: e.target.value })} required /></Field><Button type="submit">Send</Button></form>
      </Modal>
      <Modal open={modal === "review"} onClose={() => setModal("")} title="Write a review">
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); submit(() => post("/market/reviews/", { vendor: l.vendor, listing: l.id, rating: +(form.rating || 5), title: form.title || "", body: form.body }), "Review submitted for moderation"); }}>
          <Field label="Rating"><Select value={form.rating || "5"} onChange={(e) => setForm({ ...form, rating: e.target.value })} options={["5", "4", "3", "2", "1"]} /></Field>
          <Field label="Title"><Input value={form.title || ""} onChange={(e) => setForm({ ...form, title: e.target.value })} /></Field>
          <Field label="Review"><Textarea value={form.body || ""} onChange={(e) => setForm({ ...form, body: e.target.value })} required /></Field><Button type="submit">Submit</Button></form>
      </Modal>
    </div>
  );
}
