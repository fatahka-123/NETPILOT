"use client";
/** Customers, activation lists, data usage, block list, agents, device passes, loyalty, plan options, compensation, bulk. */
import dynamic from "next/dynamic";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { confirmAction } from "@/components/Dialogs";
import { Alert, Badge, Button, Card, ErrorState, Field, Input, Loading, Modal, PageHeader, Select, Stat, Table, Textarea, useToast } from "@/components/ui";
import { api, post } from "@/lib/api";
import { BindingTools, ImportCsv } from "./Favorites";
import { useAuth } from "@/lib/auth";
import { dt, kes, num, money, moneyText } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const CoverageMap = dynamic(() => import("@/components/CoverageMap"), { ssr: false });
export const bytes = (n: number) => { if (!n) return "0 B"; const u = ["B", "KB", "MB", "GB", "TB"]; const i = Math.min(4, Math.floor(Math.log(n) / Math.log(1024))); return `${(n / 1024 ** i).toFixed(i ? 1 : 0)} ${u[i]}`; };
const err = (e: any) => e?.message || "Something went wrong";

/* ------------------------------------------------------------------ activation lists */
const VIEWS: Record<string, [string, string]> = {
  active: ["Active users", "Everyone with a running plan or Wi-Fi code."],
  expired: ["Expired users", "Plans that ran out or were suspended, and Wi-Fi codes that ended this week."],
  online: ["Online users", "Signed in right now (home logins seen on routers, and Wi-Fi sessions)."],
  offline: ["Offline users", "Paying customers whose login isn't connected right now — worth a call if it lasts."],
  roaming: ["Roaming users", "Home customers online through a different router than their own."],
  fup: ["Fair-usage (FUP) users", "Customers who passed their data threshold and are on the slower speed until renewal."],
  grace: ["Grace period users", "Plan ended but still online during the grace time."],
};

export function UsersList({ view }: { view: string }) {
  return <Suspense><UsersInner view={view} /></Suspense>;
}
function UsersInner({ view }: { view: string }) {
  const sp = useSearchParams();
  const [type, setType] = useState(sp.get("type") || "");
  const [q, setQ] = useState("");
  const { data, loading, error, reload } = useApi<any>(`/ops/lists/${view}/${type ? `?type=${type}` : ""}`, [type]);
  const [title, sub] = VIEWS[view] || ["Users", ""];
  const rows = (data?.results || []).filter((r: any) => !q || `${r.username} ${r.customer}`.toLowerCase().includes(q.toLowerCase()));
  return (
    <div>
      <PageHeader title={title} subtitle={sub} actions={<Button variant="outline" onClick={reload}>Refresh</Button>} />
      <div className="mb-4 flex flex-wrap gap-2">
        {[["", "All"], ["hotspot", "Hotspot"], ["pppoe", "PPPoE"], ["static", "Static IP"]].map(([v, l]) => (
          <Button key={v} size="sm" variant={type === v ? "primary" : "outline"} onClick={() => setType(v)}>{l}</Button>))}
        <div className="ml-auto w-64"><Input placeholder="Search name or login…" value={q} onChange={(e) => setQ(e.target.value)} /></div>
      </div>
      {loading && !data ? <Loading /> : error ? <ErrorState error={error} retry={reload} /> : (
        <Card title={`${num(rows.length)} ${title.toLowerCase()}`}>
          <Table rows={rows} empty="Nobody in this list right now." columns={view === "roaming" ? [
            { key: "username", label: "Login" }, { key: "customer", label: "Customer" }, { key: "home_router", label: "Home router" },
            { key: "now_on", label: "Now on" }, { key: "plan", label: "Plan" }, statusCol()] : [
            { key: "username", label: "Login / code", render: (r: any) => <span className="font-mono text-xs">{r.username || "—"}</span> },
            { key: "customer", label: "Customer" }, { key: "plan", label: "Plan" }, { key: "type", label: "Type", render: (r: any) => <Badge>{r.type}</Badge> },
            dateCol("expires_at", "Expires"), { key: "router", label: "Router" },
            { key: "online", label: "Now", render: (r: any) => r.online ? <Badge tone="green">online</Badge> : <Badge>offline</Badge> }, statusCol()]} />
        </Card>)}
    </div>
  );
}

/* ------------------------------------------------------------------ data usage */
export function DataUsage() { return <Suspense><DataUsageInner /></Suspense>; }
function DataUsageInner() {
  const sp = useSearchParams();
  const period = sp.get("period") || "daily";
  const [type, setType] = useState("");
  const [order, setOrder] = useState("highest");
  const [q, setQ] = useState("");
  const { data, loading, error, reload } = useApi<any>(`/ops/reports/data-usage/?period=${period}&order=${order}${type ? `&type=${type}` : ""}${q ? `&q=${encodeURIComponent(q)}` : ""}`, [period, type, order, q]);
  return (
    <div>
      <PageHeader title={`${period[0].toUpperCase()}${period.slice(1)} data usage`} subtitle="How much each customer downloaded and uploaded." />
      <div className="mb-4 flex flex-wrap gap-2">
        {["daily", "weekly", "monthly"].map((p) => <Button key={p} size="sm" href={`/admin/ops/data-usage?period=${p}`} variant={p === period ? "primary" : "outline"}>{p}</Button>)}
        <div className="w-40"><Select aria-label="Type" value={type} onChange={(e) => setType(e.target.value)} options={[{ value: "", label: "All types" }, { value: "hotspot", label: "Hotspot" }, { value: "pppoe", label: "PPPoE" }, { value: "static", label: "Static" }]} /></div>
        <div className="w-44"><Select aria-label="Sort" value={order} onChange={(e) => setOrder(e.target.value)} options={[{ value: "highest", label: "Highest usage" }, { value: "lowest", label: "Lowest usage" }, { value: "downloaders", label: "Top downloaders" }, { value: "uploaders", label: "Top uploaders" }, { value: "username", label: "By name" }]} /></div>
        <div className="ml-auto w-56"><Input placeholder="Search user…" value={q} onChange={(e) => setQ(e.target.value)} /></div>
      </div>
      {loading && !data ? <Loading /> : error ? <ErrorState error={error} retry={reload} /> : (<>
        <div className="mb-4 grid gap-4 sm:grid-cols-3">
          <Stat label="Downloaded" value={bytes(data.totals.download)} /><Stat label="Uploaded" value={bytes(data.totals.upload)} tone="green" />
          <Stat label="Users" value={num(data.results.length)} tone="slate" />
        </div>
        <Card><Table rows={data.results.map((r: any, i: number) => ({ id: i, ...r }))} empty="No usage recorded for this period yet." columns={[
          { key: "username", label: "User", render: (r: any) => <span className="font-mono text-xs">{r.username}</span> }, { key: "name", label: "Name / phone" },
          { key: "router", label: "Router" }, { key: "type", label: "Type" }, { key: "plan", label: "Plan" },
          { key: "upload", label: "Upload", render: (r: any) => bytes(r.upload) }, { key: "download", label: "Download", render: (r: any) => bytes(r.download) },
          { key: "total", label: "Total", render: (r: any) => <b>{bytes(r.total)}</b> }]} /></Card>
      </>)}
    </div>
  );
}

/* ------------------------------------------------------------------ customers' map */
export function CustomerMap() {
  const { data, loading } = useApi<any>("/customers/locations/?page_size=1000");
  const pts = (data?.results || []).filter((l: any) => l.latitude).map((l: any) => ({ lat: Number(l.latitude), lng: Number(l.longitude), label: `${l.customer_name || l.customer} — ${l.address_line || ""}`, status: "online" }));
  return (
    <div>
      <PageHeader title="Customers' locations" subtitle="Service addresses with GPS (only where the customer agreed)." />
      {loading ? <Loading /> : <><CoverageMap points={pts} height={560} /><p className="mt-2 text-sm text-slate-500">{pts.length} customers on the map.</p></>}
    </div>
  );
}

/* ------------------------------------------------------------------ block list */
export function BlockList() {
  return <ResourcePage title="Block list" subtitle="A phone number or device on this list can't buy Wi-Fi, use free time or sign in with a code."
    endpoint="/ops/blocked/" canCreate canDelete createLabel="Block a number or device"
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
      { value: "sales", label: "Agent sales report", render: () => report.loading ? <Loading /> : (
        <Card title="Last 30 days"><Table rows={(report.data || []).map((r: any) => ({ id: r.agent_id, ...r }))} empty="No agent codes yet." columns={[
          { key: "agent", label: "Agent" }, { key: "issued", label: "Codes issued" }, { key: "face_value", label: "Face value", render: (r: any) => money(r.face_value) },
          { key: "sold", label: "Used by buyers" }, { key: "sold_value", label: "Used value", render: (r: any) => money(r.sold_value) },
          { key: "commission_earned", label: "Commission", render: (r: any) => money(r.commission_earned) }, { key: "float_balance", label: "Float left", render: (r: any) => money(r.float_balance) }]} /></Card>) },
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
export function Compensate() {
  const toast = useToast();
  const routers = useApi<any>("/network/routers/?page_size=200");
  const [f, setF] = useState<any>({ service_type: "all", minutes: 60 });
  const [run, setRun] = useState<any>(null);
  const [k, setK] = useState(0);
  const preview = async () => { try { setRun(await post("/ops/compensations/", { ...f, router: f.router || null })); } catch (e) { toast(err(e), "error"); } };
  const quick = (h: number) => { const end = new Date(); const start = new Date(end.getTime() - h * 3600e3); const iso = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 16); setF({ ...f, outage_start: iso(start), outage_end: iso(end), minutes: h * 60 }); };
  return (
    <div className="space-y-6">
      <PageHeader title="Compensate users" subtitle="After an outage, add the lost time to everyone it affected. Limited to the outage length (+1 hour, max 3 days) and recorded with your reason." />
      <Card title="1. The outage">
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Started"><Input type="datetime-local" value={f.outage_start || ""} onChange={(e) => setF({ ...f, outage_start: e.target.value })} /></Field>
          <Field label="Ended"><Input type="datetime-local" value={f.outage_end || ""} onChange={(e) => setF({ ...f, outage_end: e.target.value })} /></Field>
          <Field label="Minutes to add"><Input type="number" value={f.minutes} onChange={(e) => setF({ ...f, minutes: e.target.value })} /></Field>
          <Field label="Who"><Select value={f.service_type} onChange={(e) => setF({ ...f, service_type: e.target.value })} options={[{ value: "all", label: "Everyone" }, { value: "pppoe", label: "Home (PPPoE)" }, { value: "static", label: "Static IP" }, { value: "hotspot", label: "Hotspot codes" }]} /></Field>
          <Field label="Router (optional)"><Select value={f.router || ""} onChange={(e) => setF({ ...f, router: e.target.value })} placeholder="All routers" options={(routers.data?.results || []).map((r: any) => ({ value: r.id, label: r.name }))} /></Field>
          <Field label="Reason (recorded)"><Input value={f.reason || ""} onChange={(e) => setF({ ...f, reason: e.target.value })} placeholder="e.g. Starlink down at Kitengela" /></Field>
        </div>
        <div className="mt-3 flex flex-wrap gap-2"><Button size="sm" variant="outline" onClick={() => quick(1)}>Last 1 hour</Button><Button size="sm" variant="outline" onClick={() => quick(3)}>Last 3 hours</Button>
          <Button size="sm" variant="outline" onClick={() => quick(24)}>Last 24 hours</Button><Button onClick={preview}>Preview who's affected</Button></div>
      </Card>
      {run && <Card title={`2. ${run.affected_count} affected`} action={run.status === "preview" && <Button onClick={async () => {
        if (!(await confirmAction(`Add ${run.minutes} minutes to ${run.affected_count} plans/codes?`))) return;
        try { setRun(await post(`/ops/compensations/${run.id}/apply/`)); toast("Time added", "success"); setK(k + 1); } catch (e) { toast(err(e), "error"); } }}>Add the time</Button>}>
        {run.status === "applied" && <Alert tone="success" className="mb-3">Done — {run.affected_count} customers got {run.minutes} minutes.</Alert>}
        <Table rows={run.affected.map((a: any, i: number) => ({ ...a, id: i }))} empty="Nobody was affected." columns={[{ key: "who", label: "Customer / code" }, { key: "type", label: "Type" }, { key: "plan", label: "Plan" }, { key: "router", label: "Router" }, dateCol("expires_at", "Currently ends")]} />
      </Card>}
      <ResourcePage key={k} title="Past compensations" endpoint="/ops/compensations/" columns={[dateCol("created_at", "When"), { key: "reason", label: "Reason" }, { key: "minutes", label: "Minutes" }, { key: "affected_count", label: "Customers" }, statusCol()]} />
    </div>
  );
}

/* ------------------------------------------------------------------ bulk changes */
export function Bulk() {
  const toast = useToast();
  const { user } = useAuth();
  const routers = useApi<any>("/network/routers/?page_size=200");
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
  const routers = useApi<any>("/network/routers/?page_size=200");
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
