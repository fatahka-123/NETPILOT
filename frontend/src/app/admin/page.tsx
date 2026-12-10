"use client";
import { Eye, EyeOff, RefreshCw, Settings2, Zap } from "lucide-react";
import { Activity, AlertTriangle, ClipboardList, Router, Router as RouterIcon, Server, ShieldAlert, TrendingDown, TrendingUp, UserCheck, UserPlus, Users, Wallet, Wifi, Wrench } from "lucide-react";
import { useEffect, useState } from "react";
import Link from "next/link";
import { AreaSeries, Bars, GroupBars } from "@/components/Charts";
import { useQuickActions } from "@/components/AppShell";
import { Button, Card, DemoBadge, ErrorState, Loading, PageHeader, Select, Stat, Table, useToast } from "@/components/ui";
import { post } from "@/lib/api";
import { dt, kes, mbps, num } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useHideMoney } from "@/lib/hideMoney";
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
/** A money figure with its own eye. Every eye controls the same switch: hide one, all amounts hide. */
function MoneyStat({ label, value, icon, tone, hint }: { label: string; value: any; icon: any; tone?: any; hint?: any }) {
  const { hidden, toggle } = useHideMoney();
  return (
    <div className="relative">
      <Stat label={label} value={value} icon={icon} tone={tone} hint={hint} />
      <button onClick={toggle} aria-label={hidden ? `Show ${label.toLowerCase()}` : `Hide ${label.toLowerCase()}`} title={hidden ? "Show all amounts" : "Hide all amounts"}
        className="absolute right-3 top-3 rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-white/10 dark:hover:text-white">
        {hidden ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}</button>
    </div>
  );
}

/** A money chart: while amounts are hidden, its figures (bars, axis, tooltips) are covered too. */
function MoneyChart({ children }: { children: React.ReactNode }) {
  const { hidden, toggle } = useHideMoney();
  if (!hidden) return <>{children}</>;
  return (
    <div className="flex h-[240px] flex-col items-center justify-center gap-2 rounded-xl bg-slate-50 text-sm text-slate-500 dark:bg-white/5" data-testid="money-chart-hidden">
      <EyeOff className="h-5 w-5" />Amounts hidden<button className="link text-xs" onClick={toggle}>Show amounts</button>
    </div>
  );
}

function QuickActions() {
  const { quick, manage } = useQuickActions();
  return (
    <Card title="Quick actions" action={<button onClick={manage} className="flex items-center gap-1 text-sm link"><Settings2 className="h-4 w-4" />Manage</button>}>
      {quick.length === 0 ? (
        <div className="flex items-center justify-between gap-3 text-sm text-slate-500"><span>No quick actions yet — pick up to 6 pages you open most.</span><Button size="sm" onClick={manage}>Add quick actions</Button></div>
      ) : (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6" data-testid="quick-actions">
          {quick.map((q) => {
            const Icon = q.icon || Zap;
            return (
              <Link key={q.href} href={q.href} className="flex flex-col items-center gap-2 rounded-xl border border-slate-200 px-3 py-4 text-center text-sm font-medium transition hover:-translate-y-0.5 hover:border-electric-400 hover:bg-electric-50/50 dark:border-white/10 dark:hover:bg-electric-500/10">
                <span className="rounded-xl bg-electric-50 p-2.5 text-electric-600 dark:bg-electric-500/10"><Icon className="h-5 w-5" /></span>{q.label}
              </Link>
            );
          })}
        </div>
      )}
    </Card>
  );
}

/** One data-use card: total, and a button that reveals upload and download (with a split chart). */
function UsageCard({ title, total, series, href, chart }: { title: string; total: any; series?: any[]; href: string; chart?: boolean }) {
  const [split, setSplit] = useState(false);
  const gb = (v: number) => `${v} GB`;
  const rows = (series || []).map((x: any) => ({ day: x.date.slice(5), download: +(x.download / 1e9).toFixed(2), upload: +(x.upload / 1e9).toFixed(2), total: +(x.bytes / 1e9).toFixed(2) }));
  return (
    <Card title={title} action={<button className="text-xs link" onClick={() => setSplit(!split)} aria-expanded={split}>{split ? "Hide upload & download" : "Show upload & download"}</button>}>
      <dl className="grid grid-cols-3 gap-2 text-center text-sm">
        {split && <div className="rounded-lg bg-sky-50 p-2 dark:bg-sky-500/10"><dt className="text-xs text-slate-500">↑ Upload</dt><dd className="font-semibold" data-testid="usage-up">{bytes(total.upload)}</dd></div>}
        {split && <div className="rounded-lg bg-emerald-50 p-2 dark:bg-emerald-500/10"><dt className="text-xs text-slate-500">↓ Download</dt><dd className="font-semibold" data-testid="usage-down">{bytes(total.download)}</dd></div>}
        <div className={`rounded-lg bg-slate-50 p-2 dark:bg-white/5 ${split ? "" : "col-span-3"}`}><dt className="text-xs text-slate-500">Total</dt><dd className="font-semibold">{bytes(total.total)}</dd></div>
      </dl>
      {chart && <div className="mt-3">
        {split ? <GroupBars data={rows} x="day" ys={[{ key: "download", name: "Download", color: "#10b981" }, { key: "upload", name: "Upload", color: "#0ea5e9" }]} format={gb} height={190} />
          : <GroupBars data={rows} x="day" ys={[{ key: "total", name: "Total", color: "var(--chart-1)" }]} format={gb} height={190} />}
      </div>}
      {split && chart && rows.length > 0 && (
        <details className="mt-2 text-xs"><summary className="cursor-pointer text-slate-500">Day by day</summary>
          <table className="mt-1 w-full"><thead><tr className="text-slate-500"><th className="text-left">Day</th><th className="text-right">↑ Upload</th><th className="text-right">↓ Download</th><th className="text-right">Total</th></tr></thead>
            <tbody>{[...(series || [])].reverse().map((x: any) => <tr key={x.date}><td>{x.date.slice(5)}</td><td className="text-right">{bytes(x.upload)}</td><td className="text-right">{bytes(x.download)}</td><td className="text-right">{bytes(x.bytes)}</td></tr>)}</tbody></table>
        </details>
      )}
      <Link className="link mt-3 inline-block text-sm" href={href}>Who used it →</Link>
    </Card>
  );
}

function OperationsBoard() {
  const [router, setRouter] = useState("");
  const { data: d, loading, error, reload } = useApi<any>(`/ops/reports/dashboard/${router ? `?router=${router}` : ""}`, [router]);
  const { hidden, toggle, money } = useHideMoney();
  const [refreshing, setRefreshing] = useState(false);
  const toast = useToast();
  const refreshOnline = async () => {
    setRefreshing(true);
    try {
      const r = await post("/ops/reports/refresh-online/", router ? { router } : {});
      await reload();
      toast(r.failed?.length ? `Updated ${r.checked} router(s); couldn't reach ${r.failed.map((f: any) => f.router).join(", ")}`
        : r.via_agent ? `Online users updated. ${r.via_agent} router(s) answer through the site agent within a minute.` : "Online users updated", r.failed?.length ? "error" : "success");
    } catch (e: any) { toast(e?.message || "Couldn't refresh", "error"); }
    setRefreshing(false);
  };
  if (loading && !d) return <Loading />;
  if (error) return <ErrorState error={error} retry={reload} />;
  const tiles: [string, any, any, string, string, (() => void)?, boolean?][] = [
    ["Income today", money(d.income_today), Wallet, "/admin/ops/reports?tab=daily", "blue", toggle, hidden],
    ["Income this month", money(d.income_month), TrendingUp, "/admin/ops/reports?tab=period", "green", toggle, hidden],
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
        {tiles.map(([label, value, icon, href, tone, toggle, hidden]) => (
          <div key={label} className="relative">
            <Link href={href} className="block transition hover:-translate-y-0.5"><Stat label={label} value={value} icon={icon} tone={tone as any} hint="View all →" /></Link>
            {toggle && <button onClick={toggle} aria-label={hidden ? `Show ${label.toLowerCase()}` : `Hide ${label.toLowerCase()}`} title={hidden ? "Show all amounts" : "Hide all amounts"}
              className="absolute right-3 top-3 rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-white/10 dark:hover:text-white">
              {hidden ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}</button>}
          </div>
        ))}
      </div>
      <div className="flex flex-wrap items-center justify-end gap-3 text-xs text-slate-500">
        <span>Online counts as of {dt(d.at)}</span>
        <Button size="sm" variant="outline" loading={refreshing} onClick={refreshOnline}><RefreshCw className="h-4 w-4" />Refresh online users</Button>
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
        <UsageCard title="Today's data usage" total={d.usage_today} href="/admin/ops/data-usage?period=daily" />
        <UsageCard title="Weekly data usage" total={d.usage_week_total} series={d.usage_week} chart href="/admin/ops/data-usage?period=weekly" />
        <UsageCard title="Monthly data usage" total={d.usage_month_total} series={d.usage_month} chart href="/admin/ops/data-usage?period=monthly" />
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Best-selling packages this month">
          <Table rows={d.best_sellers.map((b: any, i: number) => ({ id: i, ...b }))} empty="No sales yet this month." columns={[
            { key: "package", label: "Package" }, { key: "price", label: "Price", render: (b: any) => money(b.price) },
            { key: "sales", label: "Sales" }, { key: "revenue", label: "Revenue", render: (b: any) => money(b.revenue) }]} />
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
      <PageHeader title="Dashboard" subtitle="Routers, money and who's online right now" actions={<HideAmountsButton />} />
      <div className="mb-6"><QuickActions /></div>
      <OperationsBoard />
      <h2 className="mb-4 mt-10 text-lg font-bold">Business overview</h2>
      <Executive />
    </div>
  );
}

function HideAmountsButton() {
  const { hidden, toggle } = useHideMoney();
  return <Button variant="outline" size="sm" onClick={toggle} data-testid="hide-amounts">{hidden ? <><Eye className="h-4 w-4" />Show amounts</> : <><EyeOff className="h-4 w-4" />Hide amounts</>}</Button>;
}

function Executive() {
  const { data: d, loading, error, reload } = useApi<any>("/analytics/executive/");
  const { money } = useHideMoney();
  if (loading) return <Loading />;
  if (error) return <ErrorState error={error} retry={reload} />;
  const r = d.revenue;
  return (
    <div>
      <p className="mb-4 text-sm text-slate-500">Updated {dt(d.generated_at)} <DemoBadge show={d.has_demo_data} label="Includes demo data" /></p>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat icon={Users} label="Registered customers" value={num(d.customers.total)} hint={`${d.customers.new_30d} new in 30 days`} />
        <Stat icon={ClipboardList} label="Active subscriptions" value={num(d.subscriptions.active)} hint={`${d.subscriptions.grace} in grace · ${d.subscriptions.suspended} suspended · ${d.subscriptions.expired} expired`} tone="green" />
        <MoneyStat icon={Wallet} label="Monthly recurring revenue" value={money(r.mrr)} hint={`Today ${money(r.daily)} · 7d ${money(r.weekly)}`} tone="blue" />
        <Stat icon={TrendingDown} label="Churn (30 days)" value={d.churn.rate_percent != null ? `${d.churn.rate_percent}%` : "—"} hint={`${d.churn.churned_30d} subscriptions lost`} tone="amber" />
        <MoneyStat icon={Wallet} label="Revenue (30 days)" value={money(r.monthly)} hint={`Expenses ${money(r.expenses)}`} />
        <MoneyStat icon={Wallet} label="Net operating income" value={money(r.net_operating_income)} tone={Number(r.net_operating_income) >= 0 ? "green" : "red"} />
        <MoneyStat icon={AlertTriangle} label="Outstanding balances" value={money(r.outstanding)} tone="amber" />
        <Stat icon={UserPlus} label="Suspended customers" value={num(d.customers.suspended)} tone="red" />
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2" title="Daily collections (30 days)"><MoneyChart><AreaSeries data={(r.daily_series ?? []).map((x: any) => ({ date: String(x.date).slice(5), total: Number(x.total) }))} x="date" y="total" format={(v) => `${(v / 1000).toFixed(0)}k`} /></MoneyChart></Card>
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
        <Card title="Revenue by package"><MoneyChart><Bars data={r.by_package.map((x: any) => ({ name: x.product__name, total: Number(x.total) }))} x="name" y="total" format={(v) => `${(v / 1000).toFixed(0)}k`} /></MoneyChart></Card>
        <Card title="Revenue by location"><MoneyChart><Bars data={r.by_location.map((x: any) => ({ name: x.customer__coverage_zone__name, total: Number(x.total) }))} x="name" y="total" color="var(--chart-2)" format={(v) => `${(v / 1000).toFixed(0)}k`} /></MoneyChart></Card>
        <Card title="Payment methods"><MoneyChart><Bars data={r.by_method.map((x: any) => ({ name: x.method, total: Number(x.total) }))} x="name" y="total" color="#10B981" format={(v) => `${(v / 1000).toFixed(0)}k`} /></MoneyChart></Card>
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
