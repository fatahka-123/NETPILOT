"use client";
import { ArrowRight } from "lucide-react";
import { useEffect, useState } from "react";
import PaymentFlow from "@/components/PaymentFlow";
import { Alert, Button, Field, Loading, Select, useToast } from "@/components/ui";
import { get, post } from "@/lib/api";
import { kes } from "@/lib/format";

/** Choose a new package → see exactly what it costs (prorated difference) → pay → package switches automatically. */
export default function UpgradeDialog({ sub, packages, onDone }: { sub: any; packages: any[]; onDone: () => void }) {
  const toast = useToast();
  const [to, setTo] = useState("");
  const [quote, setQuote] = useState<any>(null);
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(false);
  const [account, setAccount] = useState("");
  useEffect(() => {
    setQuote(null); setErr("");
    if (!to) return;
    setLoading(true);
    get(`/subscriptions/subscriptions/${sub.id}/upgrade_quote/?to=${to}`).then(setQuote).catch((e) => setErr(e.message)).finally(() => setLoading(false));
  }, [to, sub.id]);
  const options = packages.filter((p) => p.id !== sub.package && p.category === "internet")
    .map((p) => ({ value: String(p.id), label: `${p.name} — ${kes(p.price)}/${p.billing_period}${Number(p.price) > Number(sub.package_price) ? "  ↑" : "  ↓"}` }));
  return (
    <div className="space-y-4">
      <Field label="Move to"><Select value={to} onChange={(e) => setTo(e.target.value)} placeholder="Choose a package…" options={options} /></Field>
      {loading && <Loading />}
      {err && <Alert tone="error">{err}</Alert>}
      {quote && (
        <>
          <div className="rounded-xl border border-slate-200 p-4 text-sm dark:border-white/10">
            <p className="flex items-center gap-2 font-semibold">{quote.current_package.name}<ArrowRight className="h-4 w-4" />{quote.new_package.name}</p>
            {quote.kind === "upgrade" && (
              <dl className="mt-3 grid grid-cols-2 gap-y-1">
                <dt className="text-slate-500">Days left on current plan</dt><dd className="text-right">{quote.days_remaining}</dd>
                <dt className="text-slate-500">Value of unused time</dt><dd className="text-right">− {kes(quote.credit_for_unused_time)}</dd>
                <dt className="text-slate-500">New package for the same time</dt><dd className="text-right">{kes(quote.cost_of_new_package_for_remaining_time)}</dd>
                <dt className="border-t border-slate-200 pt-1 font-semibold dark:border-white/10">To pay now</dt>
                <dd className="border-t border-slate-200 pt-1 text-right text-lg font-bold text-electric-600 dark:border-white/10">{kes(quote.amount_due)}</dd>
              </dl>
            )}
            <p className="mt-3 text-slate-600 dark:text-slate-300">{quote.explanation}</p>
          </div>
          {quote.kind === "upgrade" ? (
            <>
              <PaymentFlow amount={quote.amount_due} label={`Pay ${kes(quote.amount_due)} with M-Pesa`}
                start={async (phone) => { const r = await post(`/subscriptions/subscriptions/${sub.id}/upgrade/`, { package: to, phone }); setAccount(r.account_number); return r.payment; }}
                onDone={() => { toast(`Upgraded to ${quote.new_package.name}`); onDone(); }} />
              <p className="text-xs text-slate-500">Missed the prompt? Pay exactly {kes(quote.amount_due)} by Paybill to account {account || "your account number"} within 48 hours — the upgrade applies automatically.</p>
            </>
          ) : (
            <Button className="w-full" onClick={async () => {
              try { await post(`/subscriptions/subscriptions/${sub.id}/upgrade/`, { package: to }); toast(quote.kind === "downgrade" ? "Change scheduled for your next renewal" : "Package changed"); onDone(); }
              catch (e: any) { toast(e.message, "error"); }
            }}>{quote.kind === "downgrade" ? "Schedule for next renewal" : "Switch package"}</Button>
          )}
        </>
      )}
    </div>
  );
}
