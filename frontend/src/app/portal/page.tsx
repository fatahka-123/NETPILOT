"use client";
import { Activity, Gift, Headphones, RefreshCw, Wallet, Wifi } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { AreaSeries, Gauge } from "@/components/Charts";
import PaymentFlow from "@/components/PaymentFlow";
import UnpaidOrders from "@/components/UnpaidOrders";
import { serviceSubscription } from "@/lib/subscriptions";
import { Alert, Badge, Button, Card, DemoBadge, Empty, Loading, Modal, PageHeader, Stat } from "@/components/ui";
import { post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt, kes, remaining, money } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import PaybillCard from "@/components/PaybillCard";
import { AppNudge } from "@/components/AppInstall";

export default function PortalDashboard() {
  const { user } = useAuth();
  const me = useApi<any>("/customers/customers/me/");
  const subs = useApi<any>("/subscriptions/subscriptions/");
  const health = useApi<any>("/quality/health-score/");
  const wallet = useApi<any>("/payments/wallet/balance/");
  const pays = useApi<any>("/payments/payments/?page_size=5");
  const ann = useApi<any>("/core/announcements/");
  const rewards = useApi<any>("/rewards/dashboard/");
  const incidents = useApi<any>("/network/incidents/status_page/");
  const [renewing, setRenewing] = useState<any>(null);

  if (me.loading) return <Loading />;
  if (me.error) return <Empty title="No customer account linked">This sign-in isn't linked to an internet account. <Link className="link" href="/join">Create one</Link>.</Empty>;
  const sub = serviceSubscription(subs.data?.results);
  const overview = me.data;

  return (
    <div>
      <PageHeader title={`Hi ${user?.first_name || "there"} 👋`} subtitle={`Account ${overview.account_number}`} actions={<DemoBadge show={overview.is_demo} />} />
      <AppNudge />
      <UnpaidOrders subs={subs.data?.results} onChange={() => { subs.reload(); pays.reload(); }} />
      {incidents.data?.active?.length > 0 && <Alert tone="warning" className="mb-6">Service notice: {incidents.data.active[0].title}. <Link href="/status" className="underline">Details</Link></Alert>}

      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2" title="My internet" action={sub && <Badge>{sub.status}</Badge>}>
          {!sub ? (
            <Empty title="No active package" action={<Button href="/portal/subscribe">Choose a package</Button>}>Pick a package to get connected.</Empty>
          ) : (
            <div className="grid gap-6 sm:grid-cols-2">
              <div>
                <p className="text-2xl font-bold">{sub.package_name}</p>
                {sub.speed && <p className="text-slate-500">{Number(sub.speed.down)} / {Number(sub.speed.up)} Mbps</p>}
                <dl className="mt-4 space-y-1 text-sm">
                  <div className="flex justify-between"><dt className="text-slate-500">Expires</dt><dd className="font-medium">{dt(sub.expires_at)}</dd></div>
                  <div className="flex justify-between"><dt className="text-slate-500">Time remaining</dt><dd className="font-medium">{sub.status === "active" || sub.status === "grace" ? remaining(sub.remaining_seconds) : "—"}</dd></div>
                  <div className="flex justify-between"><dt className="text-slate-500">Renewal price</dt><dd className="font-medium">{kes(sub.renewal_price ?? sub.package_price)}</dd></div>
                  {sub.booked_change && <p className="text-xs text-slate-500">Switching to {sub.booked_change.package} on {dt(sub.booked_change.effective_at)}.</p>}
                </dl>
                {sub.status === "pending_installation" ? <Alert tone="info" className="mt-4">Waiting for installation. <Link className="underline" href="/portal/installation">Track it</Link>.</Alert> :
                  <Button className="mt-4 w-full" onClick={() => setRenewing(sub)}><RefreshCw className="h-4 w-4" />{sub.status === "pending" ? "Pay & activate" : "Renew now"}</Button>}
              </div>
              <div className="flex flex-col items-center justify-center rounded-2xl bg-slate-50 p-4 dark:bg-white/5">
                <Gauge value={health.data?.score ?? null} label="Internet Health Score" />
                <p className="mt-1 text-sm font-medium">{health.data?.label || "Run a speed test to calculate"}</p>
                <Link href="/portal/internet" className="link mt-2 text-sm">Test speed & diagnose →</Link>
              </div>
            </div>
          )}
        </Card>
        <div className="space-y-6">
          <Stat icon={Wallet} label="Promotional credit" value={money(wallet.data?.balance)} hint="Usable on NetPilot services" />
          <Stat icon={Gift} label="Reward points" value={rewards.data?.points_balance ?? "—"} hint={<Link href="/portal/rewards" className="link">Refer friends & redeem</Link>} tone="green" />
          <Card title="Quick help">
            <div className="grid grid-cols-2 gap-2">
              <Button variant="outline" size="sm" href="/portal/internet"><Activity className="h-4 w-4" />Diagnose</Button>
              <Button variant="outline" size="sm" href="/portal/support"><Headphones className="h-4 w-4" />Support</Button>
              <Button variant="outline" size="sm" href="/portal/home"><Wifi className="h-4 w-4" />Wi-Fi</Button>
              <Button variant="outline" size="sm" href="/portal/payments"><Wallet className="h-4 w-4" />Receipts</Button>
            </div>
          </Card>
        </div>
      </div>

      <div className="mt-6"><PaybillCard compact /></div>
      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2" title="Data usage (last 30 days)" action={<DemoBadge show={me.data && false} />}>
          <UsageChart />
        </Card>
        <Card title="Recent payments" action={<Link href="/portal/payments" className="link text-sm">All</Link>}>
          {(pays.data?.results ?? []).length ? <ul className="divide-y divide-slate-100 dark:divide-white/5">{pays.data.results.map((p: any) => (
            <li key={p.id} className="flex items-center justify-between py-2 text-sm"><span><span className="font-medium">{money(p.amount)}</span><span className="block text-xs text-slate-500">{dt(p.created_at)}</span></span><Badge>{p.status}</Badge></li>))}</ul>
            : <p className="text-sm text-slate-500">No payments yet.</p>}
        </Card>
      </div>

      {(ann.data?.results ?? []).length > 0 && <Card className="mt-6" title="Announcements"><ul className="space-y-3">{ann.data.results.slice(0, 3).map((a: any) => <li key={a.id}><p className="font-medium">{a.title}</p><p className="text-sm text-slate-500">{a.body}</p></li>)}</ul></Card>}

      <Modal open={!!renewing} onClose={() => { setRenewing(null); subs.reload(); }} title={renewing?.booked_change ? `Renew on ${renewing.booked_change.package}` : `Renew ${renewing?.package_name || ""}`}>
        {renewing && <PaymentFlow amount={renewing.renewal_price ?? renewing.package_price} start={(phone) => post(`/subscriptions/subscriptions/${renewing.id}/renew/`, { phone })} onDone={() => { subs.reload(); pays.reload(); }} />}
      </Modal>
    </div>
  );
}

function UsageChart() {
  const me = useApi<any>("/customers/customers/me/");
  const ov = useApi<any>(me.data ? `/customers/customers/${me.data.id}/overview/` : null, [me.data?.id]);
  const u = ov.data?.usage;
  if (me.error || ov.error) return <p className="py-10 text-center text-sm text-slate-500">Usage couldn't load right now. Refresh the page to try again.</p>;
  if (!u) return <Loading />;
  if (!u.has_data) return <p className="py-10 text-center text-sm text-slate-500">Usage appears here once your connection reports data.</p>;
  return (
    <div>
      <div className="mb-3 flex gap-6 text-sm"><span>Downloaded <b>{u.download_gb} GB</b></span><span>Uploaded <b>{u.upload_gb} GB</b></span>{u.simulated && <DemoBadge label="Simulated usage" />}</div>
      <AreaSeries data={u.daily.map((d: any) => ({ ...d, date: d.date.slice(5) }))} x="date" y={["download_gb", "upload_gb"]} format={(v) => `${v} GB`} />
    </div>
  );
}
