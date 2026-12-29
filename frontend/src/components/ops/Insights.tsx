"use client";
/** Dashboard additions (getting-started checklist, greeting, per-type tiles, live router cards, traffic in the last
 *  hour, top users, yearly analytics, per-router data and revenue, recent transactions) and Company Progress. */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { CheckCircle2, Circle, Cpu, MemoryStick, Moon, Sun, X } from "lucide-react";
import { Bars, GroupBars, Lines, MoneyChart } from "@/components/Charts";
import { Badge, Button, Card, ErrorState, Field, Input, Loading, Modal, PageHeader, Select, Stat, Table, useToast } from "@/components/ui";
import { post } from "@/lib/api";
import { dt, money, num } from "@/lib/format";
import { useAuth } from "@/lib/auth";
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
  const { can } = useAuth();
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
      {can("payments.view") && <RecentTransactions rows={data.recent} />}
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

/** Says whether sample customers and test payments are counted. ``onToggle`` adds the button (Company progress). */
export function SamplesNote({ s, onToggle }: { s: any; onToggle?: () => void }) {
  if (!s || !(s.customers > 0 || s.payments > 0) || (s.shown && !onToggle)) return null;
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-100" data-testid="samples-note">
      <p>{s.shown ? "These figures include sample data, which isn't real business: " : "Not counted here, because it isn't real business: "}
        {num(s.customers)} sample customer{s.customers === 1 ? "" : "s"} and {num(s.payments)} test payment{s.payments === 1 ? "" : "s"}{s.amount != null && s.payments > 0 ? <> ({money(s.amount)})</> : null}.</p>
      {onToggle && <button type="button" className="link shrink-0" onClick={onToggle}>{s.shown ? "Show real figures only" : "Include sample data"}</button>}
    </div>
  );
}

/* ================================================================= Company progress */
const pct = (p: number | null) => (p == null ? null : `${p > 0 ? "▲ +" : p < 0 ? "▼ " : ""}${p.toLocaleString("en-KE", { maximumFractionDigits: 1 })}%`);

function Compared({ label, c, show }: { label: string; c: any; show: (v: any) => React.ReactNode }) {
  const p = pct(c.percent);
  return (
    <div className="rounded-xl border border-slate-200 p-4 dark:border-white/10">
      <p className="text-xs text-slate-500">{label}</p>
      <p className="mt-1 text-2xl font-bold">{show(c.now)}</p>
      <p className="mt-1 text-xs"><span className={`font-semibold ${c.percent > 0 ? "text-emerald-600" : c.percent < 0 ? "text-red-600" : "text-slate-500"}`}>{p ?? "Nothing to compare yet"}</span>{p && <span className="text-slate-500"> · was {show(c.before)}</span>}</p>
    </div>
  );
}

function Bar({ percent, done }: { percent: number; done?: boolean }) {
  return <div className="mt-2 h-2.5 rounded-full bg-slate-100 dark:bg-white/10"><div className={`h-2.5 rounded-full ${done ? "bg-emerald-500" : "bg-electric-500"}`} style={{ width: `${Math.max(0, Math.min(100, percent))}%` }} /></div>;
}

function Targets({ d, reload }: { d: any; reload: () => void }) {
  const [open, setOpen] = useState(false);
  const row = (label: string, t: any, show: (v: any) => React.ReactNode) => {
    const done = Number(t.done), goal = Number(t.target || 0), p = goal ? (100 * done) / goal : 0;
    return (
      <div key={label}>
        <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm"><span className="font-medium">{label}</span>
          <span>{goal ? <><b>{show(done)}</b> of {show(goal)} · {Math.floor(p)}%</> : <><b>{show(done)}</b> <span className="text-slate-500">· no target set</span></>}</span></div>
        <Bar percent={p} done={p >= 100} />
        {goal > 0 && <p className="mt-1 text-xs text-slate-500">{p >= 100 ? "Target reached" : <>{show(goal - done)} to go</>}</p>}
      </div>);
  };
  return (
    <Card title="Targets this month" action={d.can_set_goals && <Button size="sm" variant="outline" onClick={() => setOpen(true)}>Set targets</Button>}>
      <div className="space-y-5" data-testid="targets">
        {row("New customers", d.targets.customers, (v) => num(v))}
        {d.targets.sales && row("Sales", d.targets.sales, (v) => money(v))}
      </div>
      {open && <SetTargets d={d} onClose={() => setOpen(false)} saved={() => { setOpen(false); reload(); }} />}
    </Card>
  );
}

function SetTargets({ d, onClose, saved }: { d: any; onClose: () => void; saved: () => void }) {
  const [f, setF] = useState({ customers: d.targets.customers.target ?? "", sales: d.targets.sales?.target ?? "", milestones: d.milestones.rows.map((r: any) => r.target).join(", ") });
  const [error, setError] = useState("");
  const toast = useToast();
  const save = async () => {
    setError("");
    try { await post("/ops/insights/company-goals/", f); toast("Targets saved", "success"); saved(); } catch (e: any) { setError(e?.message || "Couldn't save"); }
  };
  return (
    <Modal open onClose={onClose} title="Set targets">
      <div className="space-y-4" data-no-edit-pause>
        <Field label="New customers each month" hint="Leave blank for no target"><Input inputMode="numeric" value={f.customers} onChange={(e) => setF({ ...f, customers: e.target.value })} /></Field>
        <Field label="Sales each month (KES)" hint="Leave blank for no target"><Input inputMode="numeric" value={f.sales} onChange={(e) => setF({ ...f, sales: e.target.value })} /></Field>
        <Field label="Customer milestones" hint="Up to 5 numbers, separated by commas"><Input value={f.milestones} onChange={(e) => setF({ ...f, milestones: e.target.value })} /></Field>
        {error && <p className="text-sm text-red-600">{error}</p>}
        <div className="flex justify-end gap-2"><Button variant="ghost" onClick={onClose}>Cancel</Button><Button onClick={save}>Save targets</Button></div>
      </div>
    </Modal>
  );
}

function Countdown({ m }: { m: any }) {
  return (
    <Card title="Road to more customers" subtitle={`${num(m.total)} customer${m.total === 1 ? "" : "s"} now${m.per_month ? ` · about ${m.per_month} new a month` : ""}`}>
      <div className="space-y-5" data-testid="milestones">{m.rows.map((r: any) => (
        <div key={r.target}>
          <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm"><span className="font-medium">{num(r.target)} customers</span><span>{r.reached ? <b className="text-emerald-600">Reached</b> : <><b>{num(r.left)}</b> to go</>}</span></div>
          <Bar percent={r.percent} done={r.reached} />
          {!r.reached && <p className="mt-1 text-xs text-slate-500">{r.date ? `Around ${new Date(`${r.date}T12:00:00`).toLocaleDateString("en-KE", { month: "long", year: "numeric" })} at the pace of the last 90 days` : r.far ? "More than 10 years at the current pace" : "Too early to give a date: it needs a month of history and at least 5 new customers"}</p>}
        </div>))}</div>
    </Card>
  );
}

function ProfitByMonth({ p, year }: { p: any; year: number }) {
  const rows = [...p.months.filter((m: any, i: number) => !m.future && (Number(m.sales) || Number(m.expenses) || i === p.months.length - 1 || p.months[i + 1].future)).map((m: any) => ({ id: m.month, ...m })), { id: "t", month: "Total", ...p.totals }];
  const chart = p.months.map((m: any) => ({ month: m.month, sales: Number(m.sales), expenses: Number(m.expenses) }));
  return (
    <Card title="Profit by month" subtitle={`Sales less the expenses recorded under Money → Expenses, in KES · ${year}`}>
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
        <MoneyChart height={260}><GroupBars data={chart} x="month" ys={[{ key: "sales", name: "Sales", color: "#10b981" }, { key: "expenses", name: "Expenses", color: "#ef4444" }]} format={kes} height={260} /></MoneyChart>
        <Table rows={rows} noDetails empty="Nothing yet." columns={[{ key: "month", label: "Month" }, { key: "sales", label: "Sales", render: (r: any) => money(r.sales) }, { key: "expenses", label: "Expenses", render: (r: any) => money(r.expenses) },
          { key: "profit", label: "Profit", render: (r: any) => <span className={`font-semibold ${Number(r.profit) < 0 ? "text-red-600" : Number(r.profit) > 0 ? "text-emerald-600" : ""}`}>{money(r.profit)}</span> }]} />
      </div>
    </Card>
  );
}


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
      <SamplesNote s={s} onToggle={() => setSamples(s.shown ? "hide" : "show")} />
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-2"><Targets d={d} reload={reload} /><Countdown m={d.milestones} /></div>
      <Card title="Compared with before" subtitle={d.is_this_year ? "Up to today, against the same days of last month and last year" : `${d.year} against ${d.year - 1}`}>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4" data-testid="compare">
          {d.compare.month && <Compared label="New customers · this month" c={d.compare.month.customers} show={(v) => num(v)} />}
          {d.compare.month?.sales && <Compared label="Sales · this month" c={d.compare.month.sales} show={(v) => money(v)} />}
          <Compared label={`New customers · ${d.is_this_year ? "this year" : d.year}`} c={d.compare.year.customers} show={(v) => num(v)} />
          {d.compare.year.sales && <Compared label={`Sales · ${d.is_this_year ? "this year" : d.year}`} c={d.compare.year.sales} show={(v) => money(v)} />}
        </div>
      </Card>
      <CustomersChart a={d} months={months}><MonthRow months={d.months} k="customers" /></CustomersChart>
      {hasMoney && <EarningsChart a={d} months={months}><MonthRow months={d.months} k="earnings" isMoney /></EarningsChart>}
      {d.profit && <ProfitByMonth p={d.profit} year={d.year} />}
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
