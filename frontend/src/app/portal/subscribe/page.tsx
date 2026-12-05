"use client";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, useRef } from "react";
import PaymentFlow from "@/components/PaymentFlow";
import PackageCard from "@/components/public/PackageCard";
import { useAuth } from "@/lib/auth";
import { Alert, Button, Card, Field, Input, Loading, PageHeader, ErrorState } from "@/components/ui";
import { get, post } from "@/lib/api";
import { kes } from "@/lib/format";
import { useApi } from "@/lib/hooks";

/** Packages for this customer, inside the portal: choosing one goes straight to checkout (no sign-up). */
function ChoosePackage() {
  const { user } = useAuth();
  const audience = user?.role === "business_customer" ? "business" : "residential";
  const { data, loading } = useApi<any>(`/catalog/products/?category=internet&audience=${audience}`);
  if (loading) return <Loading />;
  const list = (data?.results ?? data ?? []).filter((x: any) => x.is_active !== false);
  return (
    <div>
      <PageHeader title="Choose a package" subtitle="Pick a plan to continue to payment. You're already signed in — no new account needed." back="/portal" />
      {list.length === 0 ? <Alert tone="info">No packages are available for your account right now. Please contact support.</Alert> :
        <div className="grid gap-6 md:grid-cols-2 xl:grid-cols-3">
          {list.map((x: any) => <PackageCard key={x.id} p={x} cta="Choose this package" href={`/portal/subscribe?package=${x.id}`} />)}
        </div>}
    </div>
  );
}

function Subscribe() {
  const sp = useSearchParams();
  const router = useRouter();
  const pkgId = sp.get("package");
  const { data: p, loading, error } = useApi<any>(pkgId ? `/catalog/products/${pkgId}/` : null);
  const [promo, setPromo] = useState("");
  const [quote, setQuote] = useState<any>(null);
  const [err, setErr] = useState("");
  const [result, setResult] = useState<any>(null);
  const resultRef = useRef<any>(null);
  if (!pkgId) return <ChoosePackage />;
  if (error && !loading) return <ErrorState error={error} />;
  if (loading || !p) return <Loading />;
  return (
    <div className="mx-auto max-w-xl">
      <PageHeader title="Subscribe" subtitle={p.name} back="/portal/subscribe" />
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
              resultRef.current = r;
              setResult(r);
              return r.payment;
            }} onDone={async () => {
              // Only after a confirmed payment: see whether the next step is installation, then go to the dashboard.
              const order = resultRef.current;  // the order just paid (state inside this callback may be outdated)
              const sub = order?.subscription?.id ? await get(`/subscriptions/subscriptions/${order.subscription.id}/`).catch(() => null) : null;
              setResult((r: any) => ({ ...r, ...(sub ? { subscription: sub } : {}), paid: true }));
              if (!sub || sub.status !== "pending_installation") setTimeout(() => router.push("/portal"), 1500);
            }} />
          )}
          {!result?.paid && <p className="mt-3 text-xs text-slate-500">Nothing is set up until your payment is confirmed. If the payment doesn't go through, you're not charged — you can try again or cancel.</p>}
          {result?.paid && result?.subscription?.status === "pending_installation" && <Alert tone="info" className="mt-4">This is a new connection: we've opened your installation request and our team will call you to agree a date. Your service time starts when the technician completes installation. <a className="underline" href="/portal/installation">Track your installation or confirm your address</a>.</Alert>}
        </div>
      </Card>
    </div>
  );
}

export default function Page() { return <Suspense><Subscribe /></Suspense>; }
