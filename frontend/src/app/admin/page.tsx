"use client";
import { Activity, AlertTriangle, ClipboardList, Router, Router as RouterIcon, Server, ShieldAlert, TrendingDown, TrendingUp, UserCheck, UserPlus, Users, Wallet, Wifi, Wrench } from "lucide-react";
import { useState } from "react";
import Link from "next/link";
import { AreaSeries, Bars } from "@/components/Charts";
import { Card, DemoBadge, ErrorState, Loading, PageHeader, Select, Stat, Table } from "@/components/ui";
import { dt, kes, mbps, num } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useAuth } from "@/lib/auth";

function SecurityBanner() {
  const { can } = useAuth();
  const { data } = useApi<any>(can("audit.view") ? "/core/security-alerts/summary/" : null);
  if (!data) return null;
  const notices = (
    <>
      {data.automation_ok === false && (
        <div className="mb-3 rounded-2xl border border-red-300 bg-red-50 p-4 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/30 dark:text-red-200">
          <b>Automatic jobs have stopped.</b> Expired customers aren't being cut off and payments aren't being checked. Restart the service in Render.
        </div>
      )}
      {data.live === false && can("permissions.manage") && (
        <Link href="/admin/go-live" className="mb-3 flex items-center gap-3 rounded-2xl border border-slate-300 bg-slate-50 p-4 text-sm text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200">
          <span className="flex-1"><b>Demo mode.</b> Payments can be simulated and the demo accounts can sign in. Switch to live before taking real customers.</span>
          <span className="font-semibold">Go-live checklist →</span>
        </Link>
      )}
    </>
  );
  if (!data.open_critical && !data.open_warning) return notices;
  return (<>{notices}
    <Link href="/admin/security" className={`mb-6 flex items-center gap-3 rounded-2xl border p-4 text-sm ${data.open_critical ? "border-red-300 bg-red-50 text-red-800 dark:border-red-900 dark:bg-red-950/30 dark:text-red-200" : "border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200"}`}>
      <ShieldAlert className="h-5 w-5 shrink-0" />
      <span className="flex-1"><b>{data.open_critical ? `${data.open_critical} security alert${data.open_critical > 1 ? "s" : ""} need${data.open_critical > 1 ? "" : "s"} action` : `${data.open_warning} security alert${data.open_warning > 1 ? "s" : ""} to review`}</b>
        {data.open_critical > 0 && data.open_warning > 0 && ` · ${data.open_warning} more to review`}</span>
      <span className="font-semibold">Open Security & fraud →</span>
    </Link></>
  );
}

const bytes = (n: number) => { if (!n) return "0 B"; const u = ["B", "KB", "MB", "GB", "TB"]; const i = Math.min(4, Math.floor(Math.log(n) / Math.log(1024))); return `${(n / 1024 ** i).toFixed(i ? 1 : 0)} ${u[i]}`; };

/** Day-to-day view, arranged like an ISP billing panel: routers, money, who's online, data, best sellers. */
function OperationsBoard() {
  const [router, setRouter] = useState("");
  const { data: d, loading, error, reload } = useApi<any>(`/ops/reports/dashboard/${router ? `?router=${router}` : ""}`, [router]);
  if (loading && !d) return <Loading />;
  if (error) return <ErrorState error={error} retry={reload} />;
  const tiles: [string, any, any, string, string][] = [
    ["Income today", kes(d.income_today), Wallet, "/admin/ops/reports?tab=daily", "blue"],
    ["Income this month", kes(d.income_month), TrendingUp, "/admin/ops/reports?tab=period", "green"],
    ["Active / expired", `${num(d.active)} / ${num(d.expired)}`, UserCheck, "/admin/ops/users/active", "amber"],
    ["Total users", num(d.total_users), Users, "/admin/customers", "slate"],
    ["Hotspot online", num(d.hotspot_online), Wifi, "/admin/ops/users/online?type=hotspot", "green"],
    ["PPPoE online", num(d.pppoe_online), RouterIcon, "/admin/ops/users/online?type=pppoe", "blue"],
    ["Static IP online", num(d.static_online), Server, "/admin/ops/users/online?type=static", "slate"],
    ["Total online", num(d.total_online), Activity, "/admin/ops/users/online", "green"],
  ];
  return (
    <div className="space-y-6">
      <Card title="Router view" action={<div className="w-64"><Select aria-label="Router" value={router} onChange={(e) => setRouter(e.target.value)}
        options={[{ value: "", label: "All routers — whole system" }, ...d.routers.map((r: any) => ({ value: String(r.id), label: `${r.name} (${r.online} online, ${r.active} active)` }))]} /></div>}>
        <div className="flex flex-wrap gap-3">
          {d.routers.map((r: any) => (
            <button key={r.id} onClick={() => setRouter(String(r.id) === router ? "" : String(r.id))}
              className={`rounded-xl border px-4 py-3 text-left text-sm transition hover:border-electric-400 ${String(r.id) === router ? "border-electric-500 bg-electric-50 dark:bg-electric-500/10" : "border-slate-200 dark:border-white/10"}`}>
              <div className="font-semibold text-electric-600">{r.name}</div>
              <div className="mt-1 flex gap-3 text-xs"><span className={r.status === "online" ? "text-emerald-600" : "text-red-500"}>● {r.status}</span><span>{r.online} online</span><span>{r.active} active</span></div>
            </button>
          ))}
          {!d.routers.length && <p className="text-sm text-slate-500">No routers yet — add one in Network.</p>}
        </div>
      </Card>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {tiles.map(([label, value, icon, href, tone]) => (
          <Link key={label} href={href} className="block transition hover:-translate-y-0.5"><Stat label={label} value={value} icon={icon} tone={tone as any} hint="View all →" /></Link>
        ))}
      </div>
      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="M-Pesa payment prompts" action={<Link className="link text-sm" href="/admin/ops/reports?tab=stk">Check →</Link>}>
          <p className={`text-sm font-semibold ${d.mpesa.healthy ? "text-emerald-600" : "text-red-600"}`}>{d.mpesa.healthy ? "Working" : "Prompts failing — turn on the backup phone"}</p>
          <p className="mt-1 text-xs text-slate-500">{d.mpesa.environment} · last 2 h: {d.mpesa.recent_ok} paid, {d.mpesa.recent_failed} failed</p>
        </Card>
        <Card title="Router status" className="lg:col-span-2" action={<span className="text-sm text-slate-500">{d.routers_online} online · {d.routers_offline} offline</span>}>
          <div className="divide-y divide-slate-100 text-sm dark:divide-white/10">
            {d.routers.map((r: any) => (
              <div key={r.id} className="flex items-center justify-between py-2">
                <span><b>{r.name}</b> <span className={r.status === "online" ? "text-emerald-600" : "text-red-500"}>· {r.status}</span></span>
                <span className="text-xs text-slate-500">{r.last_seen_at ? `last seen ${dt(r.last_seen_at)}` : "never seen"}{r.cpu != null ? ` · CPU ${Math.round(r.cpu)}%` : ""}</span>
                <Link className="link text-xs" href={`/admin/ops/router-tools?router=${r.id}`}>Tools</Link>
              </div>
            ))}
          </div>
        </Card>
      </div>
      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Today's data usage">
          <dl className="space-y-2 text-sm">
            <div className="flex justify-between"><dt className="text-slate-500">Upload</dt><dd className="font-semibold">{bytes(d.usage_today.upload)}</dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">Download</dt><dd className="font-semibold">{bytes(d.usage_today.download)}</dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">Total</dt><dd className="font-semibold">{bytes(d.usage_today.total)}</dd></div>
          </dl>
          <Link className="link mt-3 inline-block text-sm" href="/admin/ops/data-usage?period=daily">Who used it →</Link>
        </Card>
        <Card title="Weekly data usage"><Bars data={d.usage_week.map((x: any) => ({ day: x.date.slice(5), gb: +(x.bytes / 1e9).toFixed(2) }))} x="day" y="gb" format={(v) => `${v} GB`} height={180} /></Card>
        <Card title="Monthly data usage"><AreaSeries data={d.usage_month.map((x: any) => ({ day: x.date.slice(5), gb: +(x.bytes / 1e9).toFixed(2) }))} x="day" y="gb" format={(v) => `${v} GB`} height={180} /></Card>
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Best-selling packages this month">
          <Table rows={d.best_sellers.map((b: any, i: number) => ({ id: i, ...b }))} empty="No sales yet this month." columns={[
            { key: "package", label: "Package" }, { key: "price", label: "Price", render: (b: any) => kes(b.price) },
            { key: "sales", label: "Sales" }, { key: "revenue", label: "Revenue", render: (b: any) => kes(b.revenue) }]} />
        </Card>
        <Card title="Top 5 data users today">
          <Table rows={d.top_users.map((b: any, i: number) => ({ id: i, ...b }))} empty="No usage recorded yet today." columns={[
            { key: "username", label: "User" }, { key: "type", label: "Type" }, { key: "download", label: "Downloaded", render: (b: any) => bytes(b.download) }]} />
        </Card>
      </div>
    </div>
  );
}

export default function Dashboard() {
  return (
    <div>
      <SecurityBanner />
      <PageHeader title="Dashboard" subtitle="Routers, money and who's online right now" />
      <OperationsBoard />
      <h2 className="mb-4 mt-10 text-lg font-bold">Business overview</h2>
      <Executive />
    </div>
  );
}

function Executive() {
  const { data: d, loading, error, reload } = useApi<any>("/analytics/executive/");
  if (loading) return <Loading />;
  if (error) return <ErrorState error={error} retry={reload} />;
  const r = d.revenue;
  return (
    <div>
      <p className="mb-4 text-sm text-slate-500">Updated {dt(d.generated_at)} <DemoBadge show={d.has_demo_data} label="Includes demo data" /></p>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat icon={Users} label="Registered customers" value={num(d.customers.total)} hint={`${d.customers.new_30d} new in 30 days`} />
        <Stat icon={ClipboardList} label="Active subscriptions" value={num(d.subscriptions.active)} hint={`${d.subscriptions.grace} in grace · ${d.subscriptions.suspended} suspended · ${d.subscriptions.expired} expired`} tone="green" />
        <Stat icon={Wallet} label="Monthly recurring revenue" value={kes(r.mrr)} hint={`Today ${kes(r.daily)} · 7d ${kes(r.weekly)}`} tone="blue" />
        <Stat icon={TrendingDown} label="Churn (30 days)" value={d.churn.rate_percent != null ? `${d.churn.rate_percent}%` : "—"} hint={`${d.churn.churned_30d} subscriptions lost`} tone="amber" />
        <Stat icon={Wallet} label="Revenue (30 days)" value={kes(r.monthly)} hint={`Expenses ${kes(r.expenses)}`} />
        <Stat icon={Wallet} label="Net operating income" value={kes(r.net_operating_income)} tone={Number(r.net_operating_income) >= 0 ? "green" : "red"} />
        <Stat icon={AlertTriangle} label="Outstanding balances" value={kes(r.outstanding)} tone="amber" />
        <Stat icon={UserPlus} label="Suspended customers" value={num(d.customers.suspended)} tone="red" />
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2" title="Daily collections (30 days)"><AreaSeries data={(r.daily_series ?? []).map((x: any) => ({ date: String(x.date).slice(5), total: Number(x.total) }))} x="date" y="total" format={(v) => `${(v / 1000).toFixed(0)}k`} /></Card>
        <Card title="Network" action={<Link href="/noc" className="link text-sm">NOC →</Link>}>
          <dl className="space-y-2 text-sm">
            <div className="flex justify-between"><dt className="text-slate-500">Routers online</dt><dd className="font-semibold">{d.network.routers_online}/{d.network.routers_total}</dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">Connected subscribers</dt><dd className="font-semibold">{d.network.connected_subscribers}</dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">PPPoE / hotspot sessions</dt><dd className="font-semibold">{d.network.active_pppoe_sessions} / {d.network.active_hotspot_sessions}</dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">Throughput</dt><dd className="font-semibold">{mbps(d.network.network_throughput_bps)}</dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">Open alerts / incidents</dt><dd className="font-semibold">{d.network.open_alerts} / {d.network.open_incidents}</dd></div>
            {d.network.upstream.map((u: any) => <div key={u.id} className="flex justify-between"><dt className="text-slate-500">{u.name}</dt><dd className="font-semibold capitalize">{u.status}{u.metrics?.latency_ms ? ` · ${u.metrics.latency_ms} ms` : ""}</dd></div>)}
          </dl>
          <DemoBadge show={d.network.simulated} label="Simulated network metrics" />
        </Card>
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card title="Revenue by package"><Bars data={r.by_package.map((x: any) => ({ name: x.product__name, total: Number(x.total) }))} x="name" y="total" format={(v) => `${(v / 1000).toFixed(0)}k`} /></Card>
        <Card title="Revenue by location"><Bars data={r.by_location.map((x: any) => ({ name: x.customer__coverage_zone__name, total: Number(x.total) }))} x="name" y="total" color="var(--chart-2)" format={(v) => `${(v / 1000).toFixed(0)}k`} /></Card>
        <Card title="Payment methods"><Bars data={r.by_method.map((x: any) => ({ name: x.method, total: Number(x.total) }))} x="name" y="total" color="#10B981" format={(v) => `${(v / 1000).toFixed(0)}k`} /></Card>
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card title="Customer growth"><Bars data={d.growth} x="month" y="new_customers" /></Card>
        <Card title="Renewal trend"><Bars data={d.renewal_trend} x="month" y="renewals" color="var(--chart-2)" /></Card>
        <Card title="Work queue">
          <div className="space-y-3">
            <Link href="/support-desk" className="flex items-center justify-between rounded-xl bg-slate-50 p-4 hover:bg-slate-100 dark:bg-white/5"><span className="flex items-center gap-2"><ClipboardList className="h-5 w-5 text-electric-500" />Pending support tickets</span><b>{d.support.pending_tickets}</b></Link>
            <Link href="/support-desk/installations" className="flex items-center justify-between rounded-xl bg-slate-50 p-4 hover:bg-slate-100 dark:bg-white/5"><span className="flex items-center gap-2"><Wrench className="h-5 w-5 text-electric-500" />Pending installations</span><b>{d.support.pending_installations}</b></Link>
            <Link href="/noc/alerts" className="flex items-center justify-between rounded-xl bg-slate-50 p-4 hover:bg-slate-100 dark:bg-white/5"><span className="flex items-center gap-2"><Router className="h-5 w-5 text-electric-500" />Open network alerts</span><b>{d.network.open_alerts}</b></Link>
          </div>
        </Card>
      </div>
    </div>
  );
}
