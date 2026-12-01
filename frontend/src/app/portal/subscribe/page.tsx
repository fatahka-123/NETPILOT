"use client";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import PaymentFlow from "@/components/PaymentFlow";
import { Alert, Button, Card, Field, Input, Loading, PageHeader } from "@/components/ui";
import { get, post } from "@/lib/api";
import { kes } from "@/lib/format";
import { useApi } from "@/lib/hooks";

function Subscribe() {
  const sp = useSearchParams();
  const router = useRouter();
  const pkgId = sp.get("package");
  const { data: p, loading } = useApi<any>(pkgId ? `/catalog/products/${pkgId}/` : null);
  const [promo, setPromo] = useState("");
  const [quote, setQuote] = useState<any>(null);
  const [err, setErr] = useState("");
  const [result, setResult] = useState<any>(null);
  if (!pkgId) return <Alert tone="warning">Choose a package first. <a className="underline" href="/packages">Browse packages</a></Alert>;
  if (loading || !p) return <Loading />;
  return (
    <div className="mx-auto max-w-xl">
      <PageHeader title="Subscribe" subtitle={p.name} back="/packages" />
      <Card>
        <p className="text-3xl font-extrabold">{kes(quote?.total ?? p.price)}<span className="text-base font-medium text-slate-500">/{p.billing_period}</span></p>
        {quote?.discount > 0 && <p className="text-sm text-emerald-600">Promo {quote.promo}: −{kes(quote.discount)}</p>}
        <form className="mt-4 flex gap-2" onSubmit={async (e) => { e.preventDefault(); setErr(""); try { setQuote(await post("/catalog/products/quote/", { product: p.id, promo_code: promo })); } catch (x: any) { setErr(x.message); } }}>
          <Field className="flex-1"><Input placeholder="Promo code" value={promo} onChange={(e) => setPromo(e.target.value.toUpperCase())} aria-label="Promo code" /></Field>
          <Button type="submit" variant="outline">Apply</Button>
        </form>
        {err && <Alert tone="error" className="mt-3">{err}</Alert>}
        <div className="mt-6">
          {(
            <PaymentFlow amount={quote?.total ?? p.price} label="Subscribe & pay" start={async (phone) => {
              const r = await post("/subscriptions/subscriptions/subscribe/", { package: p.id, phone, promo_code: quote?.promo || "" });
              setResult(r);
              return r.payment;
            }} onDone={async () => {
              // Only after a confirmed payment: see whether the next step is installation, then go to the dashboard.
              const sub = result?.subscription?.id ? await get(`/subscriptions/subscriptions/${result.subscription.id}/`).catch(() => null) : null;
              if (sub) setResult((r: any) => ({ ...r, subscription: sub, paid: true }));
              if (!sub || sub.status !== "pending_installation") setTimeout(() => router.push("/portal"), 1500);
            }} />
          )}
          {!result?.paid && <p className="mt-3 text-xs text-slate-500">Nothing is set up until your payment is confirmed. If the payment doesn't go through, you're not charged — you can try again or cancel.</p>}
          {result?.paid && result?.subscription?.status === "pending_installation" && <Alert tone="info" className="mt-4">This is a new connection: your service time starts when our technician completes installation. <a className="underline" href="/portal/installation">Request installation</a>.</Alert>}
        </div>
      </Card>
    </div>
  );
}

export default function Page() { return <Suspense><Subscribe /></Suspense>; }
