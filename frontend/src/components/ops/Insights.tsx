"use client";
/** Dashboard additions (getting-started checklist, greeting, per-type tiles, live router cards, traffic in the last
 *  hour, top users, yearly analytics, per-router data and revenue, recent transactions) and Company Progress. */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { CheckCircle2, Circle, Cpu, MemoryStick, Moon, Sun, X } from "lucide-react";
import { Bars, Lines, MoneyChart } from "@/components/Charts";
import { Badge, Card, ErrorState, Loading, PageHeader, Select, Stat, Table } from "@/components/ui";
import { dt, money, num } from "@/lib/format";
import { useApi } from "@/lib/hooks";

export const bytes = (n: number) => { if (!n) return "0 B"; const u = ["B", "KB", "MB", "GB", "TB"]; const i = Math.min(4, Math.floor(Math.log(n) / Math.log(1024))); return `${(n / 1024 ** i).toFixed(i ? 1 : 0)} ${u[i]}`; };
const gb = (n: number) => +(n / 1e9).toFixed(2);

/* ---------------------------------------------------------------- getting started + greeting */
export function WelcomeStrip({ data }: { data: any }) {
  const [hidden, setHidden] = useState(true);
  useEffect(() => { try { setHidden(localStorage.getItem("np-checklist-skipped") === "1"); } catch { setHidden(false); } }, []);
  const g = data.greeting;
  const c = data.checklist;
  const Icon = g.shift === "Day shift" ? Sun : Moon;
  return (
    <div className="space-y-4">
      <div className="card flex flex-wrap items-center gap-4 p-5" data-testid="greeting">
        <span className="rounded-xl bg-amber-50 p-3 text-amber-500 dark:bg-amber-500/10"><Icon className="h-6 w-6" /></span>
        <div className="min-w-0 flex-1">
          <p className="text-lg font-semibold">{g.text}</p>
          <p className="text-sm text-slate-500">{g.note}</p>
        </div>
        <div className="flex gap-2"><Badge tone="green">{num(g.online_now)} online right now</Badge><Badge>{g.shift}</Badge></div>
      </div>
      {c.done < c.total && !hidden && (
        <Card title="Getting started checklist" subtitle="Complete these steps to launch. You can skip for now and come back anytime."
          action={<button className="flex items-center gap-1 text-sm text-slate-500 hover:text-slate-800" onClick={() => { setHidden(true); try { localStorage.setItem("np-checklist-skipped", "1"); } catch { /* */ } }}><X className="h-4 w-4" />Skip for now</button>}>
          <div className="mb-3 h-2 rounded-full bg-slate-100 dark:bg-white/10"><div className="h-2 rounded-full bg-electric-500" style={{ width: `${(100 * c.done) / c.total}%` }} /></div>
          <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-5">{c.steps.map((s: any) => (
            <li key={s.key} className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 p-3 text-sm dark:border-white/10">
              <span className="flex items-center gap-2">{s.done ? <CheckCircle2 className="h-4 w-4 text-emerald-500" /> : <Circle className="h-4 w-4 text-slate-300" />}<span className={s.done ? "text-slate-400 line-through" : ""}>{s.label}</span></span>
              {!s.done && <Link className="link shrink-0 text-xs" href={s.href}>Open</Link>}
            </li>))}</ul>
          <p className="mt-2 text-xs text-slate-500">{c.done}/{c.total} completed</p>
        </Card>)}
      {c.done < c.total && hidden && <button className="text-xs link" onClick={() => { setHidden(false); try { localStorage.removeItem("np-checklist-skipped"); } catch { /* */ } }}>Show getting-started checklist ({c.done}/{c.total})</button>}
    </div>
  );
}

/* ---------------------------------------------------------------- status by service type */
export function TypeTiles({ t }: { t: any }) {
  const box = (label: string, x: any) => (
    <Card key={label} title={label}>
      <dl className="grid grid-cols-3 gap-2 text-center text-sm">
        <div><dt className="text-xs text-slate-500">Online</dt><dd className="text-xl font-bold text-emerald-600">{num(x.online)}</dd></div>
        <div><dt className="text-xs text-slate-500">Offline</dt><dd className="text-xl font-bold text-amber-600">{num(x.offline)}</dd></div>
        <div><dt className="text-xs text-slate-500">Expired</dt><dd className="text-xl font-bold text-red-600">{num(x.expired)}</dd></div>
      </dl>
    </Card>
  );
  return (
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-5" data-testid="type-tiles">
      {box("Hotspot users", t.hotspot)}{box("PPPoE users", t.pppoe)}{box("Static users", t.static)}
      <Stat label="Total subscribers" value={num(t.total_subscribers)} /><Stat label="Total active users" value={num(t.total_active)} tone="green" />
    </div>
  );
}

/* ---------------------------------------------------------------- router cards */
export function RouterCards({ routers }: { routers: any[] }) {
  return (
    <Card title="Routers status" subtitle="Live from each router's check-in — online/offline, users, CPU, memory and uptime">
      {routers.length === 0 ? <p className="text-sm text-slate-500">No routers yet.</p> : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3" data-testid="router-cards">{routers.map((r) => {
          const on = r.status === "online";
          return (
            <div key={r.id} className="rounded-xl border border-slate-200 p-4 dark:border-white/10">
              <div className="flex items-center justify-between"><p className="font-semibold">{r.name}</p><Badge tone={on ? "green" : "red"}>{on ? "ONLINE" : "OFFLINE"}</Badge></div>
              <p className="mt-1 text-xs text-slate-500">Users now: {r.hotspot_now} Hotspot · {r.pppoe_now} PPPoE</p>
              <dl className="mt-3 grid grid-cols-2 gap-2 text-xs">
                <div><dt className="text-slate-500">{on ? "Uptime" : "Offline for"}</dt><dd className="font-semibold">{(on ? r.uptime : r.offline_for) || "N/A"}</dd></div>
                <div><dt className="text-slate-500">Reached by</dt><dd className="font-semibold">{r.link}</dd></div>
                <div><dt className="flex items-center gap-1 text-slate-500"><Cpu className="h-3 w-3" />CPU</dt><dd className="font-semibold">{r.cpu != null ? `${Math.round(r.cpu)}%` : "N/A"}</dd>
                  {r.cpu != null && <div className="mt-1 h-1.5 rounded-full bg-slate-100 dark:bg-white/10"><div className={`h-1.5 rounded-full ${r.cpu > 85 ? "bg-red-500" : r.cpu > 60 ? "bg-amber-500" : "bg-emerald-500"}`} style={{ width: `${Math.min(100, r.cpu)}%` }} /></div>}</div>
                <div><dt className="flex items-center gap-1 text-slate-500"><MemoryStick className="h-3 w-3" />Memory free</dt><dd className="font-semibold">{r.memory_free != null ? `${r.memory_free}%` : "N/A"}</dd></div>
              </dl>
            </div>);
        })}</div>)}
    </Card>
  );
}

/* ---------------------------------------------------------------- traffic, top users, recent */
export function TrafficHour({ tr }: { tr: any }) {
  const has = tr.points.some((p: any) => p.download_mbps || p.upload_mbps);
  return (
    <Card title="Traffic · last hour" subtitle={`5-minute steps · average ${tr.avg_mbps} Mbps`}>
      <div className="mb-2 grid grid-cols-3 gap-2 text-center text-sm">
        <div><p className="text-xs text-slate-500">↓ Download</p><p className="font-semibold">{bytes(tr.download_bytes)}</p></div>
        <div><p className="text-xs text-slate-500">↑ Upload</p><p className="font-semibold">{bytes(tr.upload_bytes)}</p></div>
        <div><p className="text-xs text-slate-500">Total</p><p className="font-semibold">{bytes(tr.download_bytes + tr.upload_bytes)}</p></div>
      </div>
      {has ? <Lines data={tr.points} x="time" ys={[{ key: "download_mbps", name: "Download Mbps", color: "var(--chart-1)" }, { key: "upload_mbps", name: "Upload Mbps", color: "var(--chart-2)" }]} height={200} />
        : <p className="py-10 text-center text-sm text-slate-500">Live traffic appears here once your routers report usage.</p>}
    </Card>
  );
}

export function TopUsers({ title, sub, rows }: { title: string; sub: string; rows: any[] }) {
  const nav = useRouter();
  return <Card title={title} subtitle={sub}><Table rows={rows.map((r, i) => ({ id: i, ...r }))} noDetails empty="No users yet."
    onRowClick={rows.some((r) => r.customer_id) ? (r: any) => { if (r.customer_id) nav.push(`/admin/customers/${r.customer_id}`); } : undefined} columns={[
    { key: "phone", label: "Phone" }, { key: "package", label: "Package" }, { key: "bytes", label: "Data used", render: (r: any) => bytes(r.bytes) }]} /></Card>;
}

export function RecentTransactions({ rows }: { rows: any[] }) {
  const nav = useRouter();
  return <Card title="Recent transactions" subtitle="Last 5 completed payments" action={<Link className="text-sm link" href="/admin/finance">All payments</Link>}>
    <Table rows={rows.map((r, i) => ({ id: i, ...r }))} noDetails empty="No transactions yet."
      onRowClick={rows.some((r) => r.customer_id) ? (r: any) => { if (r.customer_id) nav.push(`/admin/customers/${r.customer_id}`); } : undefined} columns={[
      { key: "phone", label: "Phone" }, { key: "amount", label: "Amount", render: (r: any) => money(r.amount) }, { key: "method", label: "Method" },
      { key: "at", label: "Date & time", render: (r: any) => dt(r.at) }, { key: "status", label: "Status", render: (r: any) => <Badge tone="green">{r.status}</Badge> }]} /></Card>;
}

/* ---------------------------------------------------------------- yearly analytics + per router */
/** `perYear={false}` leaves out the Jan–Dec customer and earnings charts (Company progress shows them itself, with the
 *  figures underneath). Amounts are only there for staff who may see financial reports. */
export function Analytics({ a, perYear = true }: { a: any; perYear?: boolean }) {
  const nav = useRouter();
  const openRouter = (r: any) => { if (r.router_id) nav.push(`/admin/hotspot/routers/${r.router_id}`); };
  const months = yearRows(a.months);
  const hasMoney = a.money_visible !== false;
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {perYear && <CustomersChart a={a} months={months} />}
        {perYear && hasMoney && <EarningsChart a={a} months={months} />}
        <Card title="Weekly data usage" subtitle="This week · Mon–Sun"><Bars data={a.week.map((w: any) => ({ ...w, "Data used": gb(w.data_bytes) }))} x="day" y="Data used" height={220} format={(v: number) => `${v} GB`} /></Card>
        <Card title="Monthly data usage" subtitle={`Hotspot + PPPoE + Static · Jan–Dec ${a.year}`}><Bars data={months} x="month" y="Data used" height={220} format={(v: number) => `${v} GB`} /></Card>
      </div>
      {perYear && <GrowthChart a={a} months={months} />}
      <div className={hasMoney ? "grid grid-cols-1 gap-6 xl:grid-cols-2" : ""}>
        <Card title="Average data usage per router" subtitle="Averaged over the days each router has reported"><Table rows={a.routers.filter((r: any) => r.daily_avg != null).map((r: any, i: number) => ({ id: i, ...r }))} noDetails onRowClick={openRouter} empty="No routers yet." columns={[
          { key: "router", label: "Router" }, { key: "status", label: "Status", render: (r: any) => <Badge tone={r.status === "online" ? "green" : r.status === "unknown" ? "slate" : "red"}>{r.status}</Badge> },
          { key: "daily_avg", label: "Daily average", render: (r: any) => bytes(r.daily_avg) }, { key: "weekly_avg", label: "Weekly average", render: (r: any) => bytes(r.weekly_avg) },
          { key: "monthly_avg", label: "Monthly average", render: (r: any) => bytes(r.monthly_avg) }]} /></Card>
        {hasMoney && <Card title="Revenue per router" subtitle="Money received, less refunds"><Table rows={[...a.routers.map((r: any, i: number) => ({ id: i, ...r })), { id: "t", router: "Total", status: "", ...a.revenue_totals }]} noDetails onRowClick={openRouter} empty="No router revenue yet." columns={[
          { key: "router", label: "Router" }, { key: "today", label: "Today", render: (r: any) => money(r.today) }, { key: "yesterday", label: "Yesterday", render: (r: any) => money(r.yesterday) },
          { key: "month", label: "This month", render: (r: any) => money(r.month) }, { key: "year", label: a.is_this_year === false ? String(a.year) : "This year", render: (r: any) => money(r.year) }]} /></Card>}
      </div>
    </div>
  );
}

const yearRows = (months: any[]) => months.map((m: any) => ({ ...m, "New customers": m.customers, Earnings: Number(m.earnings || 0), "Data used": gb(m.data_bytes) }));
const kes = (v: number) => Number(v).toLocaleString("en-KE", { maximumFractionDigits: 0 });

function CustomersChart({ a, months, children }: { a: any; months: any[]; children?: React.ReactNode }) {
  return <Card title="Monthly registered customers" subtitle={`New customers · Jan–Dec ${a.year}`}><Bars data={months} x="month" y="New customers" height={220} />{children}</Card>;
}
function EarningsChart({ a, months, children }: { a: any; months: any[]; children?: React.ReactNode }) {
  return <Card title="Monthly sales" subtitle={`Money received in KES, less refunds · Jan–Dec ${a.year}`}><MoneyChart height={220}><Bars data={months} x="month" y="Earnings" height={220} format={kes} /></MoneyChart>{children}</Card>;
}
function GrowthChart({ a, months, children }: { a: any; months: any[]; children?: React.ReactNode }) {
  return <Card title="Customer growth" subtitle={`Total customers at the end of each month · ${a.year}`}><Lines data={months} x="month" ys={[{ key: "cumulative_customers", name: "Customers", color: "var(--chart-1)" }]} height={220} />{children}</Card>;
}

/** Everything new on the dashboard, in one block (used by the admin dashboard). */
/** The dashboard's extra numbers (by service type, routers, top users…). Fetched once by the dashboard and shared:
 *  the welcome strip, the service-type counts under "Total online", and the rest further down. Kept fresh by the
 *  page's Live auto-update (every 15 s, paused when the owner pauses Live). */
export function useDashboardInsights(router: string) {
  return useApi<any>(`/ops/insights/dashboard/${router ? `?router=${router}` : ""}`, [router]);
}

export function DashboardMore({ insights }: { insights: { data: any; error: any; reload: () => void } }) {
  const { data, error, reload } = insights;
  const an = useApi<any>("/ops/insights/analytics/");
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  return (
    <div className="space-y-6" data-testid="dashboard-more">
      <RouterCards routers={data.routers} />
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
        <div className="xl:col-span-1"><TrafficHour tr={data.traffic} /></div>
        <TopUsers title="Top users of the day" sub="Top 5 by data used today" rows={data.top_today} />
        <TopUsers title="Top users of the week" sub="Top 5 by data used (last 7 days)" rows={data.top_week} />
      </div>
      <h2 className="pt-2 text-lg font-semibold">Performance analytics</h2>
      {an.data ? <Analytics a={an.data} /> : <Loading />}
      <RecentTransactions rows={data.recent} />
    </div>
  );
}

/** Greeting strip: uses the dashboard's shared numbers; fetches its own whole-system copy only while a router
 *  filter is on (the greeting always speaks for the whole company). */
export function DashboardWelcome({ shared, filtered = false }: { shared?: any; filtered?: boolean }) {
  const { data } = useApi<any>(filtered ? "/ops/insights/dashboard/" : null, [filtered]);
  const d = filtered ? data : shared;
  return d ? <WelcomeStrip data={d} /> : null;
}

/* ================================================================= Company progress */
export function CompanyProgress() {
  const [year, setYear] = useState("");
  const [samples, setSamples] = useState("");
  const { data: d, error, reload } = useApi<any>(`/ops/insights/company-progress/?year=${year}&samples=${samples}`, [year, samples]);
  if (error && !d) return <ErrorState error={error} retry={reload} />;
  if (!d) return <><PageHeader title="Company progress" subtitle="Customers, sales, vouchers, routers and services." /><Loading /></>;
  const months = yearRows(d.months);
  const hasMoney = d.money_visible;
  const best = (title: string, rows: any[]) => <Card key={title} title={title}><Table rows={rows.map((r, i) => ({ id: i, ...r }))} noDetails empty="No sales yet." columns={[
    { key: "package", label: "Package" }, { key: "sales", label: "Sales" },
    ...(hasMoney ? [{ key: "price", label: "Price now", render: (r: any) => money(r.price) }, { key: "revenue", label: "Revenue", render: (r: any) => money(r.revenue) }] : [])]} /></Card>;
  const s = d.samples;
  return (
    <div className="space-y-6">
      <PageHeader title="Company progress" subtitle={`Customers, sales, vouchers, routers and services in ${d.year}.`}
        actions={<div className="w-32" data-no-edit-pause><Select aria-label="Year" value={year || String(d.year)} onChange={(e) => setYear(e.target.value)} options={d.years.map(String)} /></div>} />
      {(s.customers > 0 || s.payments > 0) && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-100" data-testid="samples-note">
          <p>{s.shown ? "These figures include sample data, which isn't real business: " : "Not counted here, because it isn't real business: "}
            {num(s.customers)} sample customer{s.customers === 1 ? "" : "s"} and {num(s.payments)} test payment{s.payments === 1 ? "" : "s"}{hasMoney && s.payments > 0 ? <> ({money(s.amount)})</> : null}.</p>
          <button type="button" className="link shrink-0" onClick={() => setSamples(s.shown ? "hide" : "show")}>{s.shown ? "Show real figures only" : "Include sample data"}</button>
        </div>)}
      <CustomersChart a={d} months={months}><MonthRow months={d.months} k="customers" /></CustomersChart>
      {hasMoney && <EarningsChart a={d} months={months}><MonthRow months={d.months} k="earnings" isMoney /></EarningsChart>}
      <GrowthChart a={d} months={months}><MonthRow months={d.months} k="cumulative_customers" /></GrowthChart>
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
        {best(`Best selling packages (${d.is_this_year ? "this year" : d.year})`, d.best_year)}
        {d.is_this_year && [best("Best selling packages (this month)", d.best_month), best("Best selling packages (last 7 days)", d.best_week), best("Best selling packages (today)", d.best_day)]}
      </div>
      <h2 className="pt-2 text-lg font-semibold">Right now</h2>
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <Card title="Voucher stock (unused)" action={<Link className="text-sm link" href="/admin/ops/voucher-stock">Automatic stock</Link>}>
          <Table rows={d.voucher_stock.map((r: any, i: number) => ({ id: i, ...r }))} noDetails empty="No unused vouchers." columns={[{ key: "package", label: "Package" }, { key: "count", label: "Vouchers in stock" }]} /></Card>
        <Card title="Active users by service type" className="lg:col-span-2">
          <div className="grid gap-3 sm:grid-cols-3" data-testid="by-type">{d.by_service_type.map((t: any) => (
            <div key={t.type} className="rounded-xl border border-slate-200 p-4 text-center dark:border-white/10">
              <p className="text-xs text-slate-500">{TYPE_NAMES[t.type] || t.type}</p><p className="text-3xl font-bold">{num(t.count)}</p>
              <div className="mt-2 h-2 rounded-full bg-slate-100 dark:bg-white/10"><div className="h-2 rounded-full bg-electric-500" style={{ width: `${t.percent}%` }} /></div>
              <p className="mt-1 text-xs text-slate-500">{t.percent}%</p></div>))}</div>
        </Card>
      </div>
      <Card title="Transactions per router (this month)"><Table rows={d.transactions_per_router.map((r: any, i: number) => ({ id: i, ...r }))} noDetails empty="No routers yet." columns={[
        { key: "router", label: "Router name" }, { key: "transactions", label: "Transactions" }, { key: "completed_percent", label: "Completed", render: (r: any) => (r.completed_percent == null ? "—" : `${r.completed_percent}%`) },
        ...(hasMoney ? [{ key: "amount", label: "Amount received", render: (r: any) => money(r.amount) }] : [])]} /></Card>
      <Analytics a={d} perYear={false} />
    </div>
  );
}

const TYPE_NAMES: Record<string, string> = { hotspot: "Hotspot", pppoe: "PPPoE", static: "Static" };

function MonthRow({ months, k, isMoney }: { months: any[]; k: string; isMoney?: boolean }) {
  return (
    <div className="overflow-x-auto"><table className="w-full text-center text-sm"><thead><tr>{months.map((m) => <th key={m.month} className="px-2 py-1 text-xs font-medium uppercase text-slate-500">{m.month}</th>)}</tr></thead>
      <tbody><tr>{months.map((m) => <td key={m.month} className="whitespace-nowrap px-2 py-1 font-semibold">{m.future ? <span className="text-slate-400">—</span> : isMoney ? money(m[k]) : num(m[k])}</td>)}</tr></tbody></table></div>
  );
}
