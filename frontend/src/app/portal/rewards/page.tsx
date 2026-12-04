"use client";
import { Copy } from "lucide-react";
import { QRCodeSVG } from "qrcode.react";
import { Badge, Button, Card, Loading, PageHeader, Stat, Table, useToast, ErrorState } from "@/components/ui";
import { post } from "@/lib/api";
import { date, dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { Gift, Star, Users } from "lucide-react";

export default function Rewards() {
  const toast = useToast();
  const { data: d, loading, reload, error } = useApi<any>("/rewards/dashboard/");
  if (error && !loading) return <ErrorState error={error} retry={reload} />;
  if (loading || !d) return <Loading />;
  return (
    <div>
      <PageHeader title="Rewards & referrals" />
      <div className="grid gap-4 sm:grid-cols-4">
        <Stat icon={Star} label="Points balance" value={d.points_balance} tone="green" />
        <Stat icon={Gift} label="Earned" value={d.points_earned} />
        <Stat icon={Gift} label="Redeemed" value={d.points_redeemed} tone="slate" />
        <Stat icon={Users} label="Referrals" value={d.referrals.total} hint={d.expiring_soon ? `${d.expiring_soon} points expire within 30 days` : undefined} tone="amber" />
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card title="Invite friends" subtitle="Your friend gets a welcome reward; you earn credit when they make their first payment.">
          <div className="flex flex-col items-center gap-3">
            <div className="rounded-2xl bg-white p-3"><QRCodeSVG value={d.referral_link} size={150} /></div>
            <p className="font-mono text-2xl font-bold tracking-widest">{d.referral_code}</p>
            <Button variant="outline" onClick={() => { navigator.clipboard.writeText(d.referral_link); toast("Link copied"); }}><Copy className="h-4 w-4" />Copy referral link</Button>
          </div>
        </Card>
        <Card className="lg:col-span-2" title="Redeem rewards">
          <div className="grid gap-3 sm:grid-cols-2">{d.available_rewards.map((r: any) => (
            <div key={r.id} className="flex items-center justify-between rounded-xl border border-slate-200 p-4 dark:border-white/10">
              <div><p className="font-semibold">{r.name}</p><p className="text-sm text-slate-500">{r.points_cost} points</p></div>
              <Button size="sm" disabled={d.points_balance < r.points_cost} onClick={async () => {
                try { const x = await post("/rewards/redeem/", { item: r.id }); toast(x.voucher_code ? `Redeemed! Code ${x.voucher_code}` : "Redeemed!"); reload(); } catch (e: any) { toast(e.message, "error"); }
              }}>Redeem</Button></div>))}</div>
        </Card>
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Card title="How you earn"><ul className="space-y-2 text-sm">{d.rules.map((r: any) => <li key={r.name} className="flex justify-between"><span>{r.name}</span><span className="text-slate-500">{r.reward}</span></li>)}</ul>
          <p className="mt-3 text-xs text-slate-500">Rewards follow published rules; suspicious referrals (same phone, address or device) aren't rewarded.</p></Card>
        <Card title="Points history"><Table rows={d.history} columns={[{ key: "created_at", label: "Date", render: (t: any) => date(t.created_at) }, { key: "reason", label: "Reason" }, { key: "points", label: "Points", render: (t: any) => <span className={t.points < 0 ? "text-red-600" : "text-emerald-600"}>{t.points > 0 ? "+" : ""}{t.points}</span> }, { key: "expires_at", label: "Expires", render: (t: any) => date(t.expires_at) }]} /></Card>
      </div>
    </div>
  );
}
