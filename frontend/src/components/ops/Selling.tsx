"use client";
/** Customers, activation lists, data usage, block list, agents, device passes, loyalty, plan options, compensation, bulk. */
import dynamic from "next/dynamic";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { confirmAction } from "@/components/Dialogs";
import { Alert, Badge, Button, Card, ErrorState, Field, Input, Loading, Modal, PageHeader, Pagination, Select, Stat, Table, Textarea, useToast } from "@/components/ui";
import { api, post } from "@/lib/api";
import { BindingTools, ImportCsv } from "./Favorites";
import { AgentSalesReport } from "./Vouchers";
import { CodeHistory } from "./Activation";
import { useAuth } from "@/lib/auth";
import { dt, kes, num, money, moneyText, toInput } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const CoverageMap = dynamic(() => import("@/components/CoverageMap"), { ssr: false, loading: () => <div className="h-[420px] animate-pulse rounded-2xl bg-slate-100 dark:bg-white/5" /> });
export const bytes = (n: number) => { if (!n) return "0 B"; const u = ["B", "KB", "MB", "GB", "TB"]; const i = Math.min(4, Math.floor(Math.log(n) / Math.log(1024))); return `${(n / 1024 ** i).toFixed(i ? 1 : 0)} ${u[i]}`; };
const err = (e: any) => e?.message || "Something went wrong";

/* ------------------------------------------------------------------ activation lists (now in ./Activation) */
export { UsersList } from "./Activation";

/* ------------------------------------------------------------------ data usage */
export function DataUsage() { return <Suspense><DataUsageInner /></Suspense>; }
function DataUsageInner() {
  const sp = useSearchParams();
  const period = sp.get("period") || "daily";
  const [type, setType] = useState("");
  const [order, setOrder] = useState("highest");
  const [router, setRouter] = useState("");
  const [q, setQ] = useState("");
  const [qq, setQq] = useState("");
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(20);
  const [history, setHistory] = useState<string | null>(null);
  const { can } = useAuth();
  const seeCustomers = can("customers.view") || can("subscriptions.view");
  useEffect(() => { const t = setTimeout(() => { setQq(q.trim()); setPage(1); }, 400); return () => clearTimeout(t); }, [q]);  // no reload on every key
  useEffect(() => setPage(1), [period, type, order, router]);
  const qs = new URLSearchParams(Object.entries({ period, order, type, router, q: qq }).filter(([, v]) => v) as any).toString();
  const { data, loading, error, reload } = useApi<any>(`/ops/reports/data-usage/?${qs}`, [qs]);
  const routers = useApi<any>("/network/router-choices/");
  const rows: any[] = data?.results || [];
  const shown = rows.slice((page - 1) * size, page * size);
  const day = (d: string) => new Date(d).toLocaleDateString("en-KE", { weekday: "short", day: "numeric", month: "short", timeZone: "Africa/Nairobi" });
  const range = data ? (period === "daily" ? `Today, ${day(data.since)}` : `${day(data.since)} – today`) : "";
  const TYPE: Record<string, string> = { pppoe: "PPPoE", static: "Static", hotspot: "Wi-Fi" };
  const csv = () => {
    const head = ["user", "name", "phone", "router", "type", "plan", "upload_bytes", "download_bytes", "total_bytes"];
    const body = rows.map((r) => [r.username, r.name, r.phone, r.router, TYPE[r.type] || r.type, r.plan, r.upload, r.download, r.total]
      .map((v) => `"${String(v ?? "").replace(/"/g, '""')}"`).join(","));
    const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([[head.join(","), ...body].join("\n")], { type: "text/csv" }));
    a.download = `data-usage-${period}-${new Date().toISOString().slice(0, 10)}.csv`; a.click();
  };
  return (
    <div>
      <PageHeader title={`${period[0].toUpperCase()}${period.slice(1)} data usage`} subtitle={`How much each customer downloaded and uploaded${range ? ` · ${range}` : ""}.`}
        actions={<div className="flex gap-2"><Button variant="outline" onClick={csv} disabled={!rows.length}>CSV</Button><Button variant="outline" onClick={reload}>Refresh</Button></div>} />
      <div className="mb-4 flex flex-wrap gap-2">
        {["daily", "weekly", "monthly"].map((p) => <Button key={p} size="sm" href={`/admin/ops/data-usage?period=${p}`} variant={p === period ? "primary" : "outline"}>{p === "daily" ? "Today" : p === "weekly" ? "This week" : "This month"}</Button>)}
        <div className="w-36"><Select aria-label="Type" value={type} onChange={(e) => setType(e.target.value)} options={[{ value: "", label: "All types" }, { value: "hotspot", label: "Wi-Fi" }, { value: "pppoe", label: "PPPoE" }, { value: "static", label: "Static" }]} /></div>
        <div className="w-44"><Select aria-label="Router" value={router} onChange={(e) => setRouter(e.target.value)} options={[{ value: "", label: "All routers" }, ...(routers.data?.results || []).map((r: any) => ({ value: String(r.id), label: r.name }))]} /></div>
        <div className="w-44"><Select aria-label="Sort" value={order} onChange={(e) => setOrder(e.target.value)} options={[{ value: "highest", label: "Highest usage" }, { value: "lowest", label: "Lowest usage" }, { value: "downloaders", label: "Top downloaders" }, { value: "uploaders", label: "Top uploaders" }, { value: "username", label: "By username" }]} /></div>
        <div className="w-28"><Select aria-label="Rows per page" value={String(size)} onChange={(e) => { setSize(+e.target.value); setPage(1); }} options={["20", "50", "100"].map((n) => ({ value: n, label: `Show ${n}` }))} /></div>
        <div className="ml-auto w-64"><Input placeholder="Search name, phone, login, code…" value={q} onChange={(e) => setQ(e.target.value)} /></div>
      </div>
      {loading && !data ? <Loading /> : error ? <ErrorState error={error} retry={reload} /> : (<>
        <div className="mb-4 grid gap-4 sm:grid-cols-4">
          <Stat label="Downloaded" value={bytes(data.totals.download)} /><Stat label="Uploaded" value={bytes(data.totals.upload)} tone="green" />
          <Stat label="Home customers" value={num(data.totals.home ?? 0)} tone="slate" /><Stat label="Wi-Fi codes" value={num(data.totals.wifi ?? 0)} tone="amber" />
        </div>
        <Card title={`${num(data.count ?? rows.length)} users`}><Table rows={shown.map((r: any, i: number) => ({ id: `${page}-${i}`, ...r }))} empty="No usage recorded for this period yet." columns={[
          { key: "username", label: "User", render: (r: any) => <span className="font-mono text-xs">{r.username}</span> },
          { key: "name", label: "Name / phone", render: (r: any) => r.customer_id && seeCustomers ? <Link className="link" href={`/admin/customers/${r.customer_id}`} onClick={(e) => e.stopPropagation()}>{r.name || r.phone}</Link> : (r.name || r.phone || "—") },
          { key: "router", label: "Router" }, { key: "type", label: "Type", render: (r: any) => TYPE[r.type] || r.type }, { key: "plan", label: "Plan" },
          { key: "upload", label: "Upload", render: (r: any) => bytes(r.upload) }, { key: "download", label: "Download", render: (r: any) => bytes(r.download) },
          { key: "total", label: "Total", render: (r: any) => <b>{bytes(r.total)}</b> },
          { key: "share", label: "Share", render: (r: any) => { const t = data.totals.download + data.totals.upload; const pc = t ? (r.total / t) * 100 : 0;
            return <div className="flex items-center gap-2"><div className="h-1.5 w-16 rounded bg-slate-100 dark:bg-white/10"><div className="h-1.5 rounded bg-electric-500" style={{ width: `${Math.min(100, pc)}%` }} /></div><span className="text-xs">{pc.toFixed(pc < 1 && pc > 0 ? 1 : 0)}%</span></div>; } }]}
          detailActions={(r: any) => <>
            {r.customer_id && seeCustomers && <Button size="sm" href={`/admin/customers/${r.customer_id}`}>View customer</Button>}
            {r.kind === "wifi" && r.username !== "free time" && seeCustomers && <Button size="sm" variant="outline" onClick={() => setHistory(r.username)}>Code history</Button>}
          </>} />
          <Pagination page={page} count={rows.length} pageSize={size} onPage={setPage} />
        </Card>
        <p className="mt-2 text-xs text-slate-500">Wi-Fi: every code used during the period, with all the data of its sign-ins (routers report a sign-in's running total). Home customers: data measured in the period.</p>
      </>)}
      <div className="mt-6 grid gap-4 xl:grid-cols-2">
        <BusyHours />
        <HeavyUsers seeCustomers={seeCustomers} onCode={setHistory} />
      </div>
      <CodeHistory code={history} onClose={() => setHistory(null)} />
    </div>
  );
}

/** When the internet is busiest: average data per hour (home) and Wi-Fi devices online per hour. */
function BusyHours() {
  const [days, setDays] = useState("7");
  const { data } = useApi<any>(`/ops/reports/busy-hours/?days=${days}`, [days]);
  const hours: any[] = data?.hours || [];
  const maxB = Math.max(1, ...hours.map((h) => h.avg_bytes));
  const maxW = Math.max(1, ...hours.map((h) => h.avg_wifi_online));
  return (
    <Card title="Busiest hours" action={<div className="w-36"><Select aria-label="Busy hours period" value={days} onChange={(e) => setDays(e.target.value)} options={[{ value: "7", label: "Last 7 days" }, { value: "30", label: "Last 30 days" }]} /></div>}>
      {!data ? <Loading /> : !data.peak ? <p className="py-6 text-center text-sm text-slate-500">No usage readings in this period yet.</p> : <>
        <p className="mb-3 text-sm text-slate-600 dark:text-slate-300">Busiest around <b>{data.peak}</b>, quietest daytime hour around <b>{data.quiet}</b> — a good time for a happy-hour price.</p>
        <div className="flex h-40 items-end gap-[3px]" data-testid="busy-hours">
          {hours.map((h) => <div key={h.hour} className="group relative flex h-full flex-1 flex-col justify-end gap-[2px]" title={`${h.label}: ${bytes(h.avg_bytes)} home data · ${h.avg_wifi_online} Wi-Fi devices online (average)`}>
            <div className="rounded-t bg-amber-400/80" style={{ height: `${(h.avg_wifi_online / maxW) * 35}%` }} />
            <div className={`rounded-t ${h.label === data.peak ? "bg-red-500" : "bg-electric-500"}`} style={{ height: `${(h.avg_bytes / maxB) * 60}%` }} />
          </div>)}
        </div>
        <div className="mt-1 flex justify-between text-[10px] text-slate-500"><span>00:00</span><span>06:00</span><span>12:00</span><span>18:00</span><span>23:00</span></div>
        <div className="mt-2 flex gap-4 text-xs text-slate-500"><span className="flex items-center gap-1"><span className="h-2 w-3 rounded bg-electric-500" />Home data (average per day)</span><span className="flex items-center gap-1"><span className="h-2 w-3 rounded bg-amber-400" />Wi-Fi devices online</span></div>
      </>}
    </Card>
  );
}

/** Customers who used far more than usual on a day — could be sharing, a virus or reselling. Shown only; nothing changes. */
function HeavyUsers({ seeCustomers, onCode }: { seeCustomers: boolean; onCode: (c: string) => void }) {
  const yday = new Date(Date.now() - 86400e3).toLocaleDateString("en-CA", { timeZone: "Africa/Nairobi" });
  const [day, setDay] = useState(yday);
  const { data } = useApi<any>(`/ops/reports/heavy-users/?day=${day}`, [day]);
  const rows: any[] = data?.results || [];
  return (
    <Card title="Heavy users" action={<Input aria-label="Heavy users day" type="date" className="!w-44 !py-1" value={day} max={new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Nairobi" })} onChange={(e) => e.target.value && setDay(e.target.value)} />}>
      {!data ? <Loading /> : <>
        <p className="mb-3 text-sm text-slate-600 dark:text-slate-300">At least <b>{data.min_gb} GB</b> in the day and 3× their usual daily use (home), or {data.min_gb} GB on one Wi-Fi code. Could be sharing, a virus or reselling. Nothing is changed for them.</p>
        {!rows.length ? <p className="py-4 text-center text-sm text-slate-500" data-testid="heavy-empty">Nobody used unusually much that day.</p> :
          <div className="divide-y divide-slate-100 dark:divide-white/10" data-testid="heavy-users">{rows.map((r, i) => <div key={i} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
            <div><p className="font-semibold">{r.kind === "plan" && r.customer_id && seeCustomers ? <Link className="link" href={`/admin/customers/${r.customer_id}`}>{r.name || r.user}</Link> : (r.name || r.user)}</p>
              <p className="text-xs text-slate-500">{r.kind === "wifi" ? `Wi-Fi code ${r.user} · ${r.devices} device${r.devices === 1 ? "" : "s"}` : r.user} · {r.plan}</p></div>
            <div className="text-right"><p className="font-bold">{bytes(r.total)}</p><p className="text-xs text-slate-500">{r.times ? `${r.times}× usual (${bytes(r.usual)}/day)` : r.kind === "plan" ? "no usual use yet" : ""}</p>
              {r.kind === "wifi" && seeCustomers && <button className="link text-xs" onClick={() => onCode(r.user)}>Code history</button>}</div>
          </div>)}</div>}
      </>}
    </Card>
  );
}

/* ------------------------------------------------------------------ customers' map */
const PIN_LABEL: Record<string, string> = { online: "Online", offline: "Offline", expired: "Plan ended", noplan: "No plan yet", unknown: "Not checked" };
const PIN_COLOR: Record<string, string> = { online: "#10B981", offline: "#F59E0B", expired: "#EF4444", noplan: "#94A3B8", unknown: "#0B1F4D" };

export function CustomerMap() {
  const { data, loading } = useApi<any>("/ops/customer-map/");
  const [show, setShow] = useState<Record<string, boolean>>({});
  const all = (data?.results || []) as any[];
  const counts: Record<string, number> = all.reduce((m: Record<string, number>, p: any) => ({ ...m, [p.status]: (m[p.status] || 0) + 1 }), {} as Record<string, number>);
  const pts = all.filter((p) => show[p.status] !== false).map((p) => ({ lat: p.lat, lng: p.lng, status: `pin-${p.status}`,
    label: `${p.name} (${p.account}) — ${PIN_LABEL[p.status] || p.status}${p.plan ? ` · ${p.plan}` : ""}${p.address ? ` · ${p.address}` : ""}` }));
  return (
    <div>
      <PageHeader title="Customers' locations" subtitle="Service addresses with GPS (only where the customer agreed), coloured by how each customer is doing right now. Many orange pins together point to an outage in that area." />
      <div className="mb-3 flex flex-wrap gap-2" data-testid="map-legend">
        {Object.keys(PIN_LABEL).filter((k) => counts[k]).map((k) => (
          <button key={k} type="button" onClick={() => setShow((s) => ({ ...s, [k]: s[k] === false }))} aria-pressed={show[k] !== false}
            className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-sm ${show[k] === false ? "opacity-40" : ""} border-slate-200 dark:border-white/10`}>
            <span className="h-3 w-3 rounded-full" style={{ background: PIN_COLOR[k] }} />{PIN_LABEL[k]} <b>{counts[k]}</b></button>
        ))}
      </div>
      {loading ? <Loading /> : <><CoverageMap points={pts} height={560} /><p className="mt-2 text-sm text-slate-500">{all.length} customers on the map. Tap a colour above to hide or show it.</p></>}
    </div>
  );
}

/* ------------------------------------------------------------------ block list */
export function BlockList() {
  const { can } = useAuth();
  const manage = can("hotspot.manage");
  return <ResourcePage title="Block list" subtitle="A phone number or device on this list can't buy Wi-Fi, use free time or sign in with a code."
    endpoint="/ops/blocked/" canCreate={manage} createLabel="Block a number or device"
    actions={manage ? [{ label: "Unblock", method: "delete", endpoint: (r: any) => `/ops/blocked/${r.id}/`, confirm: "Unblock this number or device? It can buy Wi-Fi and sign in again." }] : []}
    filters={[{ name: "kind", label: "Type", options: [{ value: "phone", label: "Phone" }, { value: "mac", label: "Device" }] }]}
    columns={[{ key: "kind", label: "Type" }, { key: "value", label: "Number / device", render: (r: any) => <span className="font-mono">{r.value}</span> },
      { key: "name", label: "Name" }, { key: "reason", label: "Reason" }, { key: "blocked_by_name", label: "Blocked by" }, dateCol("created_at", "When")]}
    fields={[{ name: "kind", type: "select", required: true, options: [{ value: "phone", label: "Phone number" }, { value: "mac", label: "Device (MAC address)" }] },
      { name: "value", label: "Phone or MAC address", required: true }, { name: "name" }, { name: "reason", required: true }]} />;
}

/* ------------------------------------------------------------------ voucher agents */
export function Agents() {
  const { can } = useAuth();
  const toast = useToast();
  const [gen, setGen] = useState<any>(null);
  const [top, setTop] = useState<any>(null);
  const [form, setForm] = useState<any>({});
  const [k, setK] = useState(0);
  const pkgs = useApi<any>("/catalog/products/?category=hotspot&page_size=100");
  const report = useApi<any>("/ops/agents/report/?days=30", [k]);
  const run = async (fn: () => Promise<any>, ok: string) => { try { await fn(); toast(ok, "success"); setGen(null); setTop(null); setForm({}); setK(k + 1); } catch (e) { toast(err(e), "error"); } };
  return (
    <TabbedPage title="Voucher agents" subtitle="Sellers buy Wi-Fi codes from a float they've paid you, and keep a commission. Codes are only made when the float covers them." tabs={[
      { value: "agents", label: "Agents", render: () => (<>
        <ResourcePage key={k} title="Agents" endpoint="/ops/agents/" canCreate={can("hotspot.manage")} canEdit={can("hotspot.manage")} createLabel="Add agent"
          columns={[{ key: "name", label: "Agent" }, { key: "phone", label: "Phone" }, { key: "float_balance", label: "Float", render: (a: any) => money(a.float_balance) },
            { key: "commission_percent", label: "Commission", render: (a: any) => `${a.commission_percent}%` }, { key: "location_name", label: "Location" },
            { key: "is_active", label: "Active", render: (a: any) => a.is_active ? <Badge tone="green">yes</Badge> : <Badge>no</Badge> }]}
          actions={[...(can("finance.vouchers") ? [{ label: "Record float paid", onClick: (a: any) => setTop(a) }] : []),
            ...(can("hotspot.manage") ? [{ label: "Take codes", onClick: (a: any) => setGen(a) }] : [])]}
          fields={[{ name: "name", required: true }, { name: "phone", required: true }, { name: "commission_percent", type: "number", label: "Commission %" },
            { name: "location", type: "select", optionsFrom: { endpoint: "/hotspot/locations/", label: "name" } }, { name: "is_active", type: "checkbox", label: "Active" }]} />
        <Modal open={!!top} onClose={() => setTop(null)} title={`Float paid by ${top?.name}`}>
          <div className="space-y-3"><Field label="Amount (KES)"><Input type="number" value={form.amount || ""} onChange={(e) => setForm({ ...form, amount: e.target.value })} /></Field>
            <Field label="M-Pesa code or receipt"><Input value={form.reference || ""} onChange={(e) => setForm({ ...form, reference: e.target.value })} /></Field>
            <Button onClick={() => run(() => post(`/ops/agents/${top.id}/topup/`, form), "Float recorded")}>Save</Button></div>
        </Modal>
        <Modal open={!!gen} onClose={() => setGen(null)} title={`Codes for ${gen?.name} (float ${moneyText(gen?.float_balance)})`}>
          <div className="space-y-3"><Field label="Package"><Select value={form.product || ""} onChange={(e) => setForm({ ...form, product: e.target.value })} placeholder="Choose…"
            options={(pkgs.data?.results || []).map((p: any) => ({ value: p.id, label: `${p.name} — ${kes(p.price)}` }))} /></Field>
            <Field label="How many"><Input type="number" value={form.quantity || ""} onChange={(e) => setForm({ ...form, quantity: e.target.value })} /></Field>
            <Button onClick={() => run(() => post(`/ops/agents/${gen.id}/generate/`, form), "Codes made — print them from Vouchers")}>Make codes</Button></div>
        </Modal></>) },
      { value: "sales", label: "Agent sales report", render: () => <AgentSalesReport /> },
    ]} />
  );
}

/* ------------------------------------------------------------------ device passes */
export function DevicePasses() {
  const { user, can } = useAuth();
  const owner = ["super_admin", "isp_owner"].includes(user?.role || "");
  return <div className="space-y-6"><DevicePassList owner={owner} />{can("hotspot.manage") && <BindingTools />}</div>;
}
function DevicePassList({ owner }: { owner: boolean }) {
  return <ResourcePage title="TV & device passes" subtitle="Smart TVs and decoders can't use the sign-in page: customers pay by M-Pesa on the sign-in page (TV pass) and the device is let through until its time is up, then removed automatically. Turn passes on per location in Hotspot → Locations."
    endpoint="/ops/device-passes/" canCreate={owner} createLabel="Give a free pass (owner)"
    filters={[{ name: "status", label: "Status", options: ["pending", "active", "expired", "removed"] }]}
    columns={[{ key: "name", label: "Device" }, { key: "mac_address", label: "MAC", render: (r: any) => <span className="font-mono text-xs">{r.mac_address}</span> },
      { key: "location_name", label: "Location" }, { key: "product_name", label: "Pass" }, { key: "phone", label: "Paid by" }, statusCol(),
      dateCol("expires_at", "Ends"), { key: "on_router", label: "On router", render: (r: any) => r.on_router ? "yes" : "waiting" }]}
    actions={[{ label: "Remove now", endpoint: (r: any) => `/ops/device-passes/${r.id}/remove/`, show: (r: any) => r.status === "active", confirm: "Take this device off the Wi-Fi now?" }]}
    fields={[{ name: "location", type: "select", required: true, optionsFrom: { endpoint: "/hotspot/locations/", label: "name" } },
      { name: "mac_address", label: "Device MAC address", required: true }, { name: "name", label: "Device name" },
      { name: "product", type: "select", required: true, optionsFrom: { endpoint: "/catalog/products/?category=hotspot", label: "name" } }, { name: "phone" }]} />;
}

/* ------------------------------------------------------------------ loyalty */
export function Loyalty() {
  const toast = useToast();
  const { user } = useAuth();
  const { data, loading, reload } = useApi<any>("/ops/loyalty/");
  const pkgs = useApi<any>("/catalog/products/?category=hotspot&page_size=100");
  const [f, setF] = useState<any>(null);
  useEffect(() => { if (data && !f) setF(data.settings); }, [data, f]);
  if (loading || !f) return <Loading />;
  const owner = ["super_admin", "isp_owner"].includes(user?.role || "");
  return (
    <div className="space-y-6">
      <PageHeader title="Loyalty points" subtitle="Wi-Fi buyers earn points for every shilling; at the target they get a free code by SMS." />
      <Card title="Rules">
        {!owner && <Alert tone="info" className="mb-3">Only the owner can change these (rewards are free Wi-Fi).</Alert>}
        <div className="grid gap-3 sm:grid-cols-4">
          <Field label="On"><Select disabled={!owner} value={f.enabled ? "1" : ""} onChange={(e) => setF({ ...f, enabled: !!e.target.value })} options={[{ value: "1", label: "On" }, { value: "", label: "Off" }]} /></Field>
          <Field label="Points per KES 100"><Input disabled={!owner} type="number" value={f.points_per_100} onChange={(e) => setF({ ...f, points_per_100: e.target.value })} /></Field>
          <Field label="Points for a reward"><Input disabled={!owner} type="number" value={f.threshold} onChange={(e) => setF({ ...f, threshold: e.target.value })} /></Field>
          <Field label="Reward"><Select disabled={!owner} value={f.reward_product || ""} placeholder="Choose package…" onChange={(e) => setF({ ...f, reward_product: e.target.value })}
            options={(pkgs.data?.results || []).map((p: any) => ({ value: p.id, label: p.name }))} /></Field>
        </div>
        {owner && <Button className="mt-3" onClick={async () => { try { await post("/ops/loyalty/", f); toast("Saved", "success"); reload(); } catch (e) { toast(err(e), "error"); } }}>Save rules</Button>}
      </Card>
      <Card title="Members"><Table rows={data.accounts.map((a: any) => ({ id: a.phone, ...a }))} empty="Nobody has points yet." columns={[
        { key: "phone", label: "Phone" }, { key: "points", label: "Points now" }, { key: "lifetime_points", label: "All-time points" },
        { key: "rewards_issued", label: "Rewards" }, dateCol("last_reward_at", "Last reward")]} /></Card>
    </div>
  );
}

/* ------------------------------------------------------------------ plan options: schedules, TV plans, app bundles */
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
export function PlanOptions({ mode }: { mode: "schedule" | "apps" }) {
  const toast = useToast();
  const { data, loading, reload } = useApi<any>("/ops/plan-options/");
  const script = useApi<any>(mode === "apps" ? "/ops/routers/0/app-bundles/" : null);
  const save = async (body: any) => { try { await post("/ops/plan-options/", body); reload(); toast("Saved", "success"); } catch (e) { toast(err(e), "error"); } };
  if (loading) return <Loading />;
  const rows = (data.results as any[]).filter((p) => mode === "apps" ? true : p.category === "hotspot");
  return (
    <div className="space-y-6">
      <PageHeader title={mode === "apps" ? "App-only & social bundles" : "Plan schedules & TV plans"}
        subtitle={mode === "apps" ? "Sell a package that opens only chosen apps (e.g. WhatsApp + TikTok). Tick the apps; then paste the router rules below on each venue router."
          : "Choose when each Wi-Fi package shows on the sign-in page (night plans, weekend plans), and which packages are TV / device passes."} />
      <Card><Table rows={rows} columns={mode === "apps" ? [
        { key: "name", label: "Package" }, { key: "price", label: "Price", render: (p: any) => kes(p.price) },
        { key: "allowed_apps", label: "Apps it opens (none ticked = full internet)", render: (p: any) => (
          <div className="flex flex-wrap gap-2">{(data.apps as string[]).map((a) => (
            <label key={a} className="flex items-center gap-1 text-xs"><input type="checkbox" checked={p.allowed_apps.includes(a)}
              onChange={(e) => save({ id: p.id, allowed_apps: e.target.checked ? [...p.allowed_apps, a] : p.allowed_apps.filter((x: string) => x !== a) })} />{a}</label>))}</div>) }] : [
        { key: "name", label: "Package" }, { key: "price", label: "Price", render: (p: any) => kes(p.price) },
        { key: "visible_from", label: "Shown from", render: (p: any) => <Input type="time" defaultValue={p.visible_from?.slice(0, 5) || ""} onBlur={(e) => e.target.value !== (p.visible_from?.slice(0, 5) || "") && save({ id: p.id, visible_from: e.target.value })} /> },
        { key: "visible_until", label: "Until", render: (p: any) => <Input type="time" defaultValue={p.visible_until?.slice(0, 5) || ""} onBlur={(e) => e.target.value !== (p.visible_until?.slice(0, 5) || "") && save({ id: p.id, visible_until: e.target.value })} /> },
        { key: "visible_days", label: "Days (none = every day)", render: (p: any) => (
          <div className="flex gap-1">{DAYS.map((d, i) => { const on = (p.visible_days || "").includes(String(i)); return (
            <button key={d} type="button" onClick={() => save({ id: p.id, visible_days: on ? p.visible_days.replace(String(i), "") : (p.visible_days || "") + i })}
              className={`rounded px-1.5 py-0.5 text-[11px] ${on ? "bg-electric-500 text-white" : "bg-slate-100 dark:bg-white/10"}`}>{d}</button>); })}</div>) },
        { key: "device_pass", label: "TV / device pass", render: (p: any) => <input type="checkbox" checked={p.device_pass} onChange={(e) => save({ id: p.id, device_pass: e.target.checked })} /> },
        { key: "visible_now", label: "On sale now", render: (p: any) => p.visible_now ? <Badge tone="green">yes</Badge> : <Badge>no</Badge> }]} noDetails /></Card>
      {mode === "apps" && <Card title="Router rules for app-only packages" action={<Button size="sm" variant="outline" onClick={() => navigator.clipboard.writeText(script.data?.script || "")}>Copy</Button>}>
        <pre className="max-h-80 overflow-auto rounded-lg bg-slate-900 p-3 text-xs text-slate-100">{script.data?.script || script.data?.error || "Loading…"}</pre></Card>}
    </div>
  );
}

/* ------------------------------------------------------------------ compensation */
/** Compensations NetPilot prepared after router outages (30+ min): nothing is added until someone approves. */
function DraftedCompensations({ onDone }: { onDone: () => void }) {
  const toast = useToast();
  const { can, user } = useAuth();
  const owner = ["super_admin", "isp_owner"].includes(user?.role || "");
  const decide = can("subscriptions.manage") || owner;  // dismiss: managers; add the time: the owner only
  const { data, reload } = useApi<any>("/ops/compensations/?status=preview&drafted_automatically=true&page_size=50");
  const rows: any[] = data?.results || [];
  const [open, setOpen] = useState<number | null>(null);
  if (!rows.length) return null;
  const act = async (r: any, what: "apply" | "dismiss") => {
    if (!(await confirmAction(what === "apply" ? `Add ${r.minutes} minutes to ${r.affected_count} customers?` : "Dismiss this compensation? Nothing is added."))) return;
    try { await post(`/ops/compensations/${r.id}/${what}/`); toast(what === "apply" ? "Time added" : "Dismissed", "success"); reload(); onDone(); } catch (e) { toast(err(e), "error"); }
  };
  return (
    <div data-testid="drafted"><Card title={`Drafted for you · ${rows.length}`} subtitle="After each router outage of 30 minutes or more, NetPilot prepares the compensation. Nothing is added until it's approved.">
      <div className="divide-y divide-slate-100 dark:divide-white/10">
        {rows.map((r) => <div key={r.id} className="py-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div><p className="text-sm font-semibold">{r.reason}</p>
              <p className="text-xs text-slate-500">+{r.minutes} min for {r.affected_count} customers · <button className="link" onClick={() => setOpen(open === r.id ? null : r.id)}>{open === r.id ? "hide" : "see who"}</button></p></div>
            {decide ? <div className="flex items-center gap-2">{owner ? <Button size="sm" onClick={() => act(r, "apply")}>Approve — add the time</Button> : <Badge tone="amber">Waiting for the owner</Badge>}<Button size="sm" variant="outline" onClick={() => act(r, "dismiss")}>Dismiss</Button></div>
              : <Badge tone="amber">Waiting for the owner</Badge>}
          </div>
          {open === r.id && <ul className="mt-2 grid gap-1 text-xs text-slate-600 sm:grid-cols-2">{(r.affected || []).map((a: any, i: number) => <li key={i}>{a.who} · {a.plan}</li>)}</ul>}
        </div>)}
      </div>
    </Card></div>
  );
}

export function Compensate() {
  const toast = useToast();
  const { user } = useAuth();
  const owner = ["super_admin", "isp_owner"].includes(user?.role || "");
  const routers = useApi<any>("/network/router-choices/");
  const [f, setF] = useState<any>({ service_type: "all", minutes: 60 });
  const [run, setRun] = useState<any>(null);
  const [k, setK] = useState(0);
  const preview = async () => { try { setRun(await post("/ops/compensations/", { ...f, router: f.router || null })); } catch (e) { toast(err(e), "error"); } };
  const quick = (h: number) => { const end = new Date(); const start = new Date(end.getTime() - h * 3600e3); const iso = (d: Date) => toInput(d); setF({ ...f, outage_start: iso(start), outage_end: iso(end), minutes: h * 60 }); };
  return (
    <div className="space-y-6">
      <PageHeader title="Compensate users" subtitle="After an outage, add the lost time to everyone it affected. Limited to the outage length (+1 hour, max 3 days) and recorded with your reason." />
      <DraftedCompensations onDone={() => setK(k + 1)} />
      <Card title="1. The outage">
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Started"><Input type="datetime-local" value={f.outage_start || ""} onChange={(e) => setF({ ...f, outage_start: e.target.value })} /></Field>
          <Field label="Ended"><Input type="datetime-local" value={f.outage_end || ""} onChange={(e) => setF({ ...f, outage_end: e.target.value })} /></Field>
          <Field label="Minutes to add"><Input type="number" value={f.minutes} onChange={(e) => setF({ ...f, minutes: e.target.value })} /></Field>
          <Field label="Who"><Select value={f.service_type} onChange={(e) => setF({ ...f, service_type: e.target.value })} options={[{ value: "all", label: "Everyone" }, { value: "pppoe", label: "Home (PPPoE)" }, { value: "static", label: "Static IP" }, { value: "hotspot", label: "Hotspot codes" }]} /></Field>
          <Field label="Router (optional)"><Select value={f.router || ""} onChange={(e) => setF({ ...f, router: e.target.value })} placeholder="All routers" options={(routers.data?.results || []).map((r: any) => ({ value: r.id, label: r.name }))} /></Field>
          <Field label="Reason (recorded)"><Input value={f.reason || ""} onChange={(e) => setF({ ...f, reason: e.target.value })} placeholder="e.g. Starlink down at Kitengela" /></Field>
          <Field label="Skip routers offline for more than" hint="Their customers had no internet to lose. 0 = don't skip."><div className="flex items-center gap-2"><Input type="number" min="0" className="w-24" value={f.skip_offline_days ?? 0} onChange={(e) => setF({ ...f, skip_offline_days: e.target.value })} /><span className="text-sm">day(s)</span></div></Field>
          <label className="flex items-center gap-2 pt-6 text-sm"><input type="checkbox" checked={!!f.notify} onChange={(e) => setF({ ...f, notify: e.target.checked })} />SMS each affected customer their new end time</label>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-1.5 text-sm"><span className="text-slate-500">Add:</span>
          {[["30", "30 min"], ["60", "1 hr"], ["180", "3 hrs"], ["360", "6 hrs"], ["720", "12 hrs"], ["1440", "1 day"]].map(([m, l]) => <button key={m} type="button" className={`rounded-full px-2.5 py-1 text-xs ${String(f.minutes) === m ? "bg-electric-500 text-white" : "bg-slate-100 dark:bg-white/10"}`} onClick={() => setF({ ...f, minutes: +m })}>{l}</button>)}
          <button type="button" className="rounded-full bg-slate-100 px-2.5 py-1 text-xs dark:bg-white/10" onClick={() => { if (f.outage_start && f.outage_end) setF({ ...f, minutes: Math.max(1, Math.round((new Date(f.outage_end).getTime() - new Date(f.outage_start).getTime()) / 60000)) }); }}>Match outage</button></div>
        <div className="mt-3 flex flex-wrap gap-2"><Button size="sm" variant="outline" onClick={() => quick(1)}>Last 1 hour</Button><Button size="sm" variant="outline" onClick={() => quick(3)}>Last 3 hours</Button>
          <Button size="sm" variant="outline" onClick={() => quick(24)}>Last 24 hours</Button><Button onClick={preview} disabled={!f.outage_start || !f.outage_end || (f.reason || "").trim().length < 3}>Preview who's affected</Button>
          {(!f.outage_start || !f.outage_end || (f.reason || "").trim().length < 3) && <span className="self-center text-xs text-slate-500">Fill in when it started and ended (or tap Last 1 hour…) and the reason.</span>}</div>
      </Card>
      {run && <Card title={`2. ${run.affected_count} affected`} action={run.status === "preview" && (!owner ? <Badge tone="amber">Only the owner can add the time</Badge> : <Button onClick={async () => {
        if (!(await confirmAction(`Add ${run.minutes} minutes to ${run.affected_count} plans/codes?`))) return;
        try { setRun(await post(`/ops/compensations/${run.id}/apply/`)); toast("Time added", "success"); setK(k + 1); } catch (e) { toast(err(e), "error"); } }}>Add the time</Button>)}>
        {run.status === "applied" && <Alert tone="success" className="mb-3">Done — {run.affected_count} customers got {run.minutes} minutes.</Alert>}
        {run.skipped?.length > 0 && <Alert tone="info" className="mb-3">Skipped routers offline for more than {run.skip_offline_days} day(s): {run.skipped.join(", ")}.</Alert>}
        <Table rows={run.affected.map((a: any, i: number) => ({ ...a, id: i }))} empty="Nobody was affected." columns={[{ key: "who", label: "Customer / code" }, { key: "type", label: "Type" }, { key: "plan", label: "Plan" }, { key: "router", label: "Router" }, dateCol("expires_at", "Currently ends")]} />
      </Card>}
      <ResourcePage key={k} title="Past compensations" endpoint="/ops/compensations/?status=applied" columns={[dateCol("created_at", "When"), { key: "reason", label: "Reason" }, { key: "minutes", label: "Minutes" }, { key: "affected_count", label: "Customers" }, statusCol()]} />
    </div>
  );
}

/* ------------------------------------------------------------------ bulk changes */
export function Bulk() {
  const toast = useToast();
  const { user } = useAuth();
  const routers = useApi<any>("/network/router-choices/");
  const plans = useApi<any>("/catalog/products/?category=internet&page_size=200");
  const [kind, setKind] = useState("plan");
  const [f, setF] = useState<any>({});
  const [rows, setRows] = useState<any[] | null>(null);
  const body = () => ({ service_type: f.service_type, router: f.router, plan: f.plan, status: f.status, reason: f.reason,
    params: kind === "expiry" ? { expires_at: f.expires_at } : kind === "plan" ? { plan: f.new_plan } : { router: f.new_router } });
  const ro = (routers.data?.results || []).map((r: any) => ({ value: r.id, label: r.name }));
  const po = (plans.data?.results || []).map((p: any) => ({ value: p.id, label: p.name }));
  return (
    <div className="space-y-6">
      <PageHeader title="Bulk changes" subtitle="Change many customers at once. Every change is recorded with your reason. Moving expiry dates (free time) is for the owner only." />
      <div className="flex gap-2">{[["plan", "Change plan"], ["router", "Move to another router"], ["expiry", "Change expiry date"]].map(([v, l]) =>
        <Button key={v} variant={kind === v ? "primary" : "outline"} onClick={() => { setKind(v); setRows(null); }}>{l}</Button>)}</div>
      {kind === "expiry" && !["super_admin", "isp_owner"].includes(user?.role || "") && <Alert tone="warning">Only the owner can change expiry dates in bulk.</Alert>}
      <Card title="Which customers">
        <div className="grid gap-3 sm:grid-cols-4">
          <Field label="Type"><Select value={f.service_type || ""} onChange={(e) => setF({ ...f, service_type: e.target.value })} placeholder="All" options={[{ value: "pppoe", label: "PPPoE" }, { value: "static", label: "Static" }]} /></Field>
          <Field label="Router"><Select value={f.router || ""} onChange={(e) => setF({ ...f, router: e.target.value })} placeholder="All" options={ro} /></Field>
          <Field label="Current plan"><Select value={f.plan || ""} onChange={(e) => setF({ ...f, plan: e.target.value })} placeholder="All" options={po} /></Field>
          <Field label="Status"><Select value={f.status || ""} onChange={(e) => setF({ ...f, status: e.target.value })} placeholder="Any" options={["active", "grace", "expired", "suspended"]} /></Field>
        </div>
      </Card>
      <Card title="The change">
        <div className="grid gap-3 sm:grid-cols-2">
          {kind === "plan" && <Field label="New plan"><Select value={f.new_plan || ""} onChange={(e) => setF({ ...f, new_plan: e.target.value })} placeholder="Choose…" options={po} /></Field>}
          {kind === "router" && <Field label="New router"><Select value={f.new_router || ""} onChange={(e) => setF({ ...f, new_router: e.target.value })} placeholder="Choose…" options={ro} /></Field>}
          {kind === "expiry" && <Field label="New expiry"><Input type="datetime-local" value={f.expires_at || ""} onChange={(e) => setF({ ...f, expires_at: e.target.value })} /></Field>}
          <Field label="Reason (recorded)"><Input value={f.reason || ""} onChange={(e) => setF({ ...f, reason: e.target.value })} /></Field>
        </div>
        <div className="mt-3 flex gap-2">
          <Button variant="outline" onClick={async () => { try { setRows((await post(`/ops/bulk/${kind}/`, { ...body(), preview: true })).results); } catch (e) { toast(err(e), "error"); } }}>Preview</Button>
          <Button disabled={!rows?.length} onClick={async () => { if (!(await confirmAction(`Apply to ${rows!.length} customers?`))) return;
            try { const r = await post(`/ops/bulk/${kind}/`, body()); toast(`Changed ${r.affected} customers`, "success"); setRows(null); } catch (e) { toast(err(e), "error"); } }}>Apply</Button>
        </div>
      </Card>
      {rows && <Card title={`${rows.length} customers`}><Table rows={rows} columns={[{ key: "who", label: "Customer" }, { key: "plan", label: "Plan" }, statusCol(), dateCol("expires_at", "Expires")]} /></Card>}
      <Card title="Import customers from a router"><p className="text-sm text-slate-500">Moving from another system? <Link className="link" href="/admin/ops/import">Import PPPoE logins from a MikroTik</Link>.</p></Card>
    </div>
  );
}

/* ------------------------------------------------------------------ import from router */
export function ImportFromRouter() {
  return <TabbedPage title="Import customers" subtitle="Bring existing customers into NetPilot from a MikroTik or a spreadsheet." tabs={[
    { value: "router", label: "Import from router", render: () => <ImportRouterInner /> }, { value: "csv", label: "Import from CSV", render: () => <ImportCsv /> }]} />;
}
function ImportRouterInner() {
  const toast = useToast();
  const { user } = useAuth();
  const routers = useApi<any>("/network/router-choices/");
  const plans = useApi<any>("/catalog/products/?category=internet&page_size=200");
  const [router, setRouter] = useState("");
  const [rows, setRows] = useState<any[] | null>(null);
  const [pick, setPick] = useState<Record<string, boolean>>({});
  const [f, setF] = useState<any>({});
  const scan = async () => { try { const r = await api<any>(`/ops/routers/${router}/import-scan/`); if (r.error) throw new Error(r.error); setRows(r.rows); setPick(Object.fromEntries(r.rows.filter((x: any) => !x.known).map((x: any) => [x.username, true]))); } catch (e) { toast(err(e), "error"); } };
  const owner = ["super_admin", "isp_owner"].includes(user?.role || "");
  return (
    <div className="space-y-6">
      <Alert tone="info">Customers imported here wait for payment, unless the owner sets the date their current paid time ends.</Alert>
      <Card title="1. Scan a router"><div className="flex gap-2"><div className="w-72"><Select value={router} onChange={(e) => setRouter(e.target.value)} placeholder="Choose router…" options={(routers.data?.results || []).map((r: any) => ({ value: r.id, label: r.name }))} /></div><Button disabled={!router} onClick={scan}>Scan</Button></div></Card>
      {rows && <Card title={`2. ${rows.filter((r) => !r.known).length} new logins found`}>
        <Table rows={rows.map((r) => ({ ...r, id: r.username }))} noDetails columns={[
          { key: "pick", label: "", render: (r: any) => r.known ? null : <input type="checkbox" checked={!!pick[r.username]} onChange={(e) => setPick({ ...pick, [r.username]: e.target.checked })} /> },
          { key: "username", label: "Login" }, { key: "profile", label: "Router profile" }, { key: "known", label: "In NetPilot", render: (r: any) => r.known ? <Badge tone="green">already</Badge> : <Badge>new</Badge> }]} />
        <div className="mt-4 grid gap-3 sm:grid-cols-3">
          <Field label="Plan for them"><Select value={f.package || ""} onChange={(e) => setF({ ...f, package: e.target.value })} placeholder="Choose…" options={(plans.data?.results || []).map((p: any) => ({ value: p.id, label: p.name }))} /></Field>
          <Field label="Login password" hint="Router passwords can't be read; customers' routers need this password."><Input value={f.default_password || ""} onChange={(e) => setF({ ...f, default_password: e.target.value })} /></Field>
          {owner && <Field label="Already paid until (owner, optional)"><Input type="datetime-local" value={f.active_until || ""} onChange={(e) => setF({ ...f, active_until: e.target.value })} /></Field>}
          {owner && f.active_until && <Field label="Why they're already paid"><Input value={f.reason || ""} onChange={(e) => setF({ ...f, reason: e.target.value })} /></Field>}
        </div>
        <Button className="mt-3" onClick={async () => { try { const r = await post(`/ops/routers/${router}/import/`, { ...f, rows: rows.filter((x) => pick[x.username]) }); toast(`${r.created} customers imported`, "success"); scan(); } catch (e) { toast(err(e), "error"); } }}>Import selected</Button>
      </Card>}
    </div>
  );
}
