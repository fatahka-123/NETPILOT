"use client";
import { ArrowDown, ArrowRight, ArrowUp } from "lucide-react";
import { useMemo, useState } from "react";
import clsx from "clsx";
import PaymentFlow from "@/components/PaymentFlow";
import { Alert, Button, ErrorState, Loading, useToast } from "@/components/ui";
import { post } from "@/lib/api";
import { dt, kes } from "@/lib/format";
import { useApi } from "@/lib/hooks";

/** Every package the customer can move to, each showing what to top up now (upgrade) or what they save (downgrade).
 *  Pick one → full breakdown → pay (upgrade) or confirm (downgrade / switch). */
export default function UpgradeDialog({ sub, onDone }: { sub: any; packages?: any[]; onDone: () => void }) {
  const toast = useToast();
  const { data: options, error, reload } = useApi<any[]>(`/subscriptions/subscriptions/${sub.id}/change_options/`);
  const [to, setTo] = useState<number | null>(null);
  const [account, setAccount] = useState("");
  const [busy, setBusy] = useState(false);
  const quote = useMemo(() => options?.find((q) => q.new_package.id === to), [options, to]);

  if (error) return <ErrorState error={error} retry={reload} />;
  if (!options) return <Loading />;
  if (!options.length) return <Alert tone="info">There are no other packages available for your account right now.</Alert>;
  const ups = options.filter((q) => Number(q.price_difference) > 0);
  const downs = options.filter((q) => Number(q.price_difference) <= 0);

  const Row = ({ q }: { q: any }) => {
    const up = Number(q.price_difference) > 0;
    return (
      <button type="button" onClick={() => setTo(q.new_package.id)} aria-pressed={to === q.new_package.id}
        className={clsx("flex w-full items-center justify-between gap-3 rounded-xl border p-3 text-left text-sm transition",
          to === q.new_package.id ? "border-electric-500 bg-electric-50 dark:bg-electric-500/10" : "border-slate-200 hover:border-electric-300 dark:border-white/10")}>
        <span>
          <span className="block font-semibold">{q.new_package.name}</span>
          <span className="text-xs text-slate-500">{q.new_package.price_label}</span>
        </span>
        <span className="text-right">
          {q.kind === "upgrade" ? <>
            <span className="flex items-center justify-end gap-1 font-bold text-electric-600"><ArrowUp className="h-4 w-4" />Top up {kes(q.amount_due)} now</span>
            <span className="text-xs text-slate-500">then +{kes(q.extra_per_period)}/{q.period}</span>
          </> : q.kind === "downgrade" ? <>
            <span className="flex items-center justify-end gap-1 font-bold text-emerald-600"><ArrowDown className="h-4 w-4" />Save {kes(q.saving_per_period)}/{q.period}</span>
            <span className="text-xs text-slate-500">nothing to pay now</span>
          </> : <>
            <span className={clsx("font-bold", up ? "text-electric-600" : "text-emerald-600")}>
              {up ? `+${kes(q.extra_per_period)}` : `Save ${kes(q.saving_per_period)}`}/{q.period}</span>
            <span className="block text-xs text-slate-500">renew at {kes(q.new_package.price)}</span>
          </>}
        </span>
      </button>
    );
  };

  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-600 dark:text-slate-300">You're on <b>{sub.package_name}</b> ({kes(sub.package_price)}). Choose a package to see exactly what changes.</p>
      {ups.length > 0 && <div className="space-y-2"><p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Upgrade</p>{ups.map((q) => <Row key={q.new_package.id} q={q} />)}</div>}
      {downs.length > 0 && <div className="space-y-2"><p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Downgrade</p>{downs.map((q) => <Row key={q.new_package.id} q={q} />)}</div>}

      {quote && (
        <div className="space-y-4 rounded-xl border border-slate-200 p-4 text-sm dark:border-white/10">
          <p className="flex flex-wrap items-center gap-2 font-semibold">{quote.current_package.name}<ArrowRight className="h-4 w-4" />{quote.new_package.name}</p>
          <dl className="grid grid-cols-2 gap-y-1">
            <dt className="text-slate-500">Current price</dt><dd className="text-right">{quote.current_package.price_label}</dd>
            <dt className="text-slate-500">New price</dt><dd className="text-right">{quote.new_package.price_label}</dd>
            <dt className="text-slate-500">Difference each {quote.period}</dt>
            <dd className={clsx("text-right font-semibold", Number(quote.price_difference) > 0 ? "text-electric-600" : "text-emerald-600")}>
              {Number(quote.price_difference) > 0 ? `+${kes(quote.extra_per_period)}` : `−${kes(quote.saving_per_period)} (you save)`}</dd>
            {quote.kind === "upgrade" && <>
              <dt className="text-slate-500">Days left on current plan</dt><dd className="text-right">{quote.days_remaining}</dd>
              <dt className="text-slate-500">Value of unused time</dt><dd className="text-right">− {kes(quote.credit_for_unused_time)}</dd>
              <dt className="text-slate-500">New package for the same time</dt><dd className="text-right">{kes(quote.cost_of_new_package_for_remaining_time)}</dd>
            </>}
            <dt className="border-t border-slate-200 pt-1 font-semibold dark:border-white/10">{quote.kind === "upgrade" ? "Top up now" : "To pay now"}</dt>
            <dd className="border-t border-slate-200 pt-1 text-right text-lg font-bold text-electric-600 dark:border-white/10">{kes(quote.amount_due)}</dd>
            {quote.next_renewal_date && <>
              <dt className="text-slate-500">Next renewal</dt><dd className="text-right">{kes(quote.next_renewal_amount)} on {dt(quote.next_renewal_date)}</dd>
            </>}
          </dl>
          <p className="text-slate-600 dark:text-slate-300">{quote.explanation}</p>
          {quote.kind === "upgrade" ? (
            <>
              <PaymentFlow amount={quote.amount_due} label={`Pay ${kes(quote.amount_due)} with M-Pesa`}
                start={async (phone) => { const r = await post(`/subscriptions/subscriptions/${sub.id}/upgrade/`, { package: to, phone }); setAccount(r.account_number); return r.payment; }}
                onDone={() => { toast(`Upgraded to ${quote.new_package.name}`); onDone(); }} />
              <p className="text-xs text-slate-500">Missed the prompt? Pay exactly {kes(quote.amount_due)} by Paybill to account {account || "your account number"} within 48 hours — the upgrade applies automatically.</p>
            </>
          ) : (
            <Button className="w-full" loading={busy} onClick={async () => {
              setBusy(true);
              try { await post(`/subscriptions/subscriptions/${sub.id}/upgrade/`, { package: to }); toast(quote.kind === "downgrade" ? `Done — ${quote.new_package.name} starts at your next renewal` : "Package changed"); onDone(); }
              catch (e: any) { toast(e.message, "error"); }
              setBusy(false);
            }}>{quote.kind === "downgrade" ? `Downgrade at next renewal (save ${kes(quote.saving_per_period)}/${quote.period})` : "Switch package"}</Button>
          )}
        </div>
      )}
    </div>
  );
}
