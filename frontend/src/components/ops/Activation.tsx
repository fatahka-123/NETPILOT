"use client";
/** Activation lists — all prepaid users, active, expired, online, offline, roaming, FUP, grace — with how they
 *  paid, last seen, today's data, whether they connected, why they're off, FUP, live counters, filters, CSV,
 *  Sync all / by router, Disconnect now and reconnection SMS (also in bulk). */
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { MessageSquare, PlugZap, RefreshCw, Wifi, WifiOff } from "lucide-react";
import { confirmAction } from "@/components/Dialogs";
import { Alert, Badge, Button, Card, ErrorState, Field, Input, Loading, Modal, PageHeader, Pagination, Select, Stat, Table, useToast } from "@/components/ui";
import { post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt, num } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const err = (e: any) => e?.message || "Something went wrong";
const bytes = (n: number) => { if (!n) return "0 B"; const u = ["B", "KB", "MB", "GB", "TB"]; const i = Math.min(4, Math.floor(Math.log(n) / Math.log(1024))); return `${(n / 1024 ** i).toFixed(i ? 1 : 0)} ${u[i]}`; };
const ago = (iso?: string) => { if (!iso) return "Never"; const s = (Date.now() - new Date(iso).getTime()) / 1000; if (s < 90) return "Now"; if (s < 3600) return `${Math.round(s / 60)} min ago`; if (s < 86400) return `${Math.round(s / 3600)} h ago`; return `${Math.round(s / 86400)} d ago`; };

const VIEWS: Record<string, [string, string]> = {
  all: ["Prepaid users", "Every home and Wi-Fi customer with how they paid, when they were last seen, today's data, and why anyone is disconnected."],
  active: ["Active users", "Everyone with a running plan or Wi-Fi code."],
  expired: ["Expired users", "Plans that ran out or were suspended, and Wi-Fi codes that ended this week. Send them a one-tap renew link."],
  online: ["Online users", "Signed in right now (home logins seen on routers, and Wi-Fi sessions)."],
  offline: ["Offline users", "Paying customers whose login isn't connected right now — the reason column says why."],
  roaming: ["Roaming users", "Customers who moved from their own MikroTik to another one: their session is tracked on the new router."],
  fup: ["FUP users", "Customers who used up their fair-usage data limit and are on the slower speed until the period starts afresh."],
  vouchers: ["Voucher customers", "People who signed in with a printed or agent voucher in the last 30 days."],
  never: ["Paid, not connected", "Plans that started more than 2 hours ago where the customer hasn't come online since — usually the installation or the customer's router. You're told about each one after 6 hours."],
  grace: ["Grace period users", "Plan ended but still online during the grace time (your grace time is set to 0 hours, so this list stays empty)."],
};

export function UsersList({ view }: { view: string }) { return <Suspense><UsersInner view={view} /></Suspense>; }
function UsersInner({ view }: { view: string }) {
  const sp = useSearchParams();
  const toast = useToast();
  const { can } = useAuth();
  const [type, setType] = useState(sp.get("type") || "");
  const [router, setRouter] = useState("");
  const [status, setStatus] = useState("");
  const [source, setSource] = useState("");
  const [q, setQ] = useState("");
  const [qq, setQq] = useState("");
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(20);
  const [sel, setSel] = useState<Record<string, boolean>>({});
  const [live, setLive] = useState(view === "online" || view === "offline");
  const [syncOpen, setSyncOpen] = useState(false);
  useEffect(() => { const t = setTimeout(() => { setQq(q); setPage(1); }, 400); return () => clearTimeout(t); }, [q]);
  const qs = new URLSearchParams(Object.entries({ type, router, status, fup_source: source, q: qq }).filter(([, v]) => v) as any).toString();
  const { data, loading, error, reload } = useApi<any>(`/ops/lists/${view}/${qs ? `?${qs}` : ""}`, [view, qs]);
  const routers = useApi<any>("/network/router-choices/");
  useEffect(() => { if (!live) return; const t = setInterval(reload, 30000); return () => clearInterval(t); }, [live, reload]);
  const [title, sub] = VIEWS[view] || ["Users", ""];
  const rows: any[] = data?.results || [];
  const shown = rows.slice((page - 1) * size, page * size);
  const ids = Object.keys(sel).filter((k) => sel[k]);
  const canManage = can("customers.manage") || can("network.manage");
  const canMessage = can("customers.manage") || can("notifications.manage");
  const seeCustomers = can("customers.view") || can("subscriptions.view");
  const [history, setHistory] = useState<string | null>(null);
  const [msgIds, setMsgIds] = useState<string[] | null>(null);
  const disconnect = async (r: any) => {
    if (!(await confirmAction(`Disconnect ${r.customer || r.username} now? A paid customer reconnects by itself; an unpaid one stays off.`))) return;
    try { toast((await post("/ops/lists/disconnect/", { id: r.id })).message, "success"); reload(); } catch (e) { toast(err(e), "error"); }
  };
  const smsTo = (list: string[]) => {
    const plans = list.filter((i) => !i.startsWith("h"));
    if (!plans.length) return toast("Pick home customers (Wi-Fi buyers renew on the Wi-Fi page)", "error");
    setMsgIds(plans);
  };
  const csv = () => {
    const head = ["username", "customer", "phone", "plan", "type", "created", "expires", "paid_by", "router", "status", "last_seen", "data_today_bytes", "was_connected", "disconnection_reason", "fup", "fup_source"];
    const body = rows.map((r) => [r.username, r.customer, r.phone, r.plan, r.type, r.created_at, r.expires_at, r.method, r.router, r.status, r.last_seen, r.data_today, r.was_connected ? "yes" : "no", r.reason, r.fup ? "yes" : "no", r.fup_source]
      .map((v) => `"${String(v ?? "").replace(/"/g, '""')}"`).join(","));
    const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([[head.join(","), ...body].join("\n")], { type: "text/csv" })); a.download = `${view}-users.csv`; a.click();
  };
  const c = data?.counts || {};
  const rich = view === "all" || view === "offline" || view === "expired" || view === "never";
  const columns: any[] = view === "roaming" ? [
    { key: "username", label: "Username", render: (r: any) => <span className="font-mono text-xs">{r.username}</span> }, { key: "customer", label: "Customer" }, { key: "plan", label: "Plan" },
    { key: "type", label: "Type", render: (r: any) => <Badge>{r.type}</Badge> }, { key: "created_at", label: "Created", render: (r: any) => dt(r.created_at) }, { key: "expires_at", label: "Expires", render: (r: any) => dt(r.expires_at) },
    { key: "home_router", label: "Home router" }, { key: "now_on", label: "Now on", render: (r: any) => <Badge tone="amber">{r.now_on}</Badge> }, { key: "status", label: "Status", render: (r: any) => <Badge>{r.status}</Badge> },
    { key: "online", label: "Connection", render: () => <Badge tone="green">online</Badge> }] : [
    ...(view !== "online" && canMessage ? [{ key: "sel", label: "", render: (r: any) => <input type="checkbox" aria-label={`Select ${r.username}`} checked={!!sel[r.id]} onChange={(e) => setSel({ ...sel, [r.id]: e.target.checked })} onClick={(e) => e.stopPropagation()} /> }] : []),
    { key: "username", label: "Username", render: (r: any) => <span className="font-mono text-xs">{r.username || "—"}</span> },
    { key: "customer", label: "Customer", render: (r: any) => r.customer_id && seeCustomers ? <Link className="link" href={`/admin/customers/${r.customer_id}`} onClick={(e) => e.stopPropagation()}>{r.customer}</Link> : r.customer },
    { key: "plan", label: "Plan" }, { key: "type", label: "Type", render: (r: any) => <Badge>{r.type}</Badge> },
    ...(view === "fup" ? [{ key: "original_profile", label: "Original profile" }, { key: "fup_source", label: "FUP source", render: (r: any) => <span title={r.fup_label}>{r.fup_source}</span> }] : []),
    { key: "created_at", label: "Created", render: (r: any) => dt(r.created_at) }, { key: "expires_at", label: "Expires", render: (r: any) => dt(r.expires_at) },
    { key: "method", label: "Paid by" }, { key: "router", label: "Router" },
    { key: "status", label: "Status", render: (r: any) => <Badge tone={r.status === "active" ? "green" : r.status === "expired" ? "red" : "slate"}>{r.status}</Badge> },
    { key: "online", label: "Connection", render: (r: any) => r.online ? <span className="flex items-center gap-1 text-emerald-600"><Wifi className="h-3.5 w-3.5" />online</span> : <span className="flex items-center gap-1 text-slate-400"><WifiOff className="h-3.5 w-3.5" />offline</span> },
    ...(view !== "roaming" ? [{ key: "devices", label: "Devices", render: (r: any) => r.kind === "wifi" ? (r.devices || 1) : "—" }] : []),
    { key: "last_seen", label: "Last seen", render: (r: any) => <span title={r.last_seen ? dt(r.last_seen) : ""}>{ago(r.last_seen)}</span> },
    ...(rich ? [{ key: "data_today", label: "Daily data", render: (r: any) => bytes(r.data_today) },
      { key: "was_connected", label: "Was connected?", render: (r: any) => r.was_connected ? <Badge tone="green">yes</Badge> : <Badge tone="amber">never</Badge> },
      { key: "reason", label: "Disconnection reason", render: (r: any) => r.reason ? <span className="text-xs text-red-600">{r.reason}</span> : "—" },
      { key: "fup", label: "FUP", render: (r: any) => r.fup ? <Badge tone="amber">{r.fup_source || "slowed"}</Badge> : "—" }] : []),
  ];
  const syncable = ["all", "active", "expired", "online", "offline"].includes(view);
  return (
    <div className="space-y-4">
      <PageHeader title={title} subtitle={sub} actions={<div className="flex flex-wrap gap-2">
        {syncable && canManage && <Button variant="outline" onClick={() => setSyncOpen(true)}><RefreshCw className="h-4 w-4" />Sync</Button>}
        <Button variant="outline" onClick={csv}>CSV</Button>
        {(view === "online" || view === "offline" || view === "never") && <Button variant={live ? "primary" : "outline"} onClick={() => setLive(!live)}>{live ? "Live · every 30 s" : "Live updates off"}</Button>}
        <Button variant="outline" onClick={reload}>Refresh</Button>
        <Button href="/admin/ops/users-directory">Recharge account</Button></div>} />
      {view !== "roaming" && <div className="grid grid-cols-2 gap-3 lg:grid-cols-4" data-testid="counters">
        <Stat label={view === "all" ? "Total users" : view === "never" ? "Not connected" : `Total ${view}`} value={num(c.total)} /><Stat label="Hotspot" value={num(c.hotspot)} tone="amber" />
        <Stat label="PPPoE" value={num(c.pppoe)} tone="green" /><Stat label="Static" value={num(c.static)} tone="slate" /></div>}
      <div className="flex flex-wrap items-center gap-2">
        {!["roaming", "fup", "grace", "never"].includes(view) && [["", `All ${view === "all" ? "users" : view}`], ["hotspot", "Hotspot"], ["static", "Static"], ["pppoe", "PPPoE"]].map(([v, l]) => (
          <Button key={v} size="sm" variant={type === v ? "primary" : "outline"} onClick={() => { setType(v); setPage(1); }}>{l}{data && type === "" && v ? ` ${num(c[v])}` : ""}</Button>))}
        <div className="w-44"><Select aria-label="Router" value={router} onChange={(e) => { setRouter(e.target.value); setPage(1); }} options={[{ value: "", label: "All routers" }, ...(routers.data?.results || []).map((r: any) => ({ value: String(r.id), label: r.name }))]} /></div>
        {(view === "roaming" || view === "fup") && <div className="w-36"><Select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)} options={[{ value: "", label: "All status" }, { value: "active", label: "Active" }, { value: "expired", label: "Expired" }]} /></div>}
        {view === "fup" && <div className="w-44"><Select aria-label="FUP source" value={source} onChange={(e) => setSource(e.target.value)} options={[{ value: "", label: "All FUP sources" }, { value: "user", label: "Per user" }, { value: "plan", label: "Plan" }]} /></div>}
        <div className="w-28"><Select aria-label="Rows per page" value={String(size)} onChange={(e) => { setSize(+e.target.value); setPage(1); }} options={["10", "20", "50", "100"].map((n) => ({ value: n, label: `Show ${n}` }))} /></div>
        <div className="ml-auto w-72"><Input placeholder="Search name, phone, login, code, MAC…" value={q} onChange={(e) => setQ(e.target.value)} /></div>
      </div>
      {ids.length > 0 && <Alert tone="info"><div className="flex flex-wrap items-center gap-3"><span>{ids.length} selected</span>
        <Button size="sm" onClick={() => smsTo(ids)}><MessageSquare className="h-4 w-4" />Send renew link</Button><button className="text-sm link" onClick={() => setSel({})}>Clear</button></div></Alert>}
      {loading && !data ? <Loading /> : error ? <ErrorState error={error} retry={reload} /> : (
        <Card title={`${num(rows.length)} ${title.toLowerCase()}`}>
          <Table rows={shown} empty="Nobody in this list right now." columns={columns}
            detailActions={view === "roaming" ? undefined : (r: any) => <>
              {r.customer_id && seeCustomers && <Button size="sm" href={`/admin/customers/${r.customer_id}`}>View</Button>}
              {r.customer_id && seeCustomers && <Button size="sm" variant="outline" href={`/admin/customers/${r.customer_id}?do=recharge`}>Recharge</Button>}
              {r.kind === "wifi" && r.username && r.username !== "free time" && seeCustomers && <Button size="sm" variant="outline" onClick={() => setHistory(r.username)} data-testid="code-history">Code history</Button>}
              {r.online && (can("network.change") || canManage) && <Button size="sm" variant="outline" onClick={() => disconnect(r)}><PlugZap className="h-4 w-4" />Disconnect now</Button>}
              {r.kind === "plan" && canMessage && !["active", "grace"].includes(r.status) && <Button size="sm" variant="outline" onClick={() => smsTo([String(r.id)])}><MessageSquare className="h-4 w-4" />Send renew link</Button>}
            </>} />
          <Pagination page={page} count={rows.length} pageSize={size} onPage={setPage} />
        </Card>)}
      <CodeHistory code={history} onClose={() => setHistory(null)} />
      <RenewLinkModal ids={msgIds} onClose={() => setMsgIds(null)} onDone={() => setSel({})} />
      <SyncModal open={syncOpen} onClose={() => setSyncOpen(false)} routers={routers.data?.results || []} onDone={reload} />
    </div>
  );
}

/** The whole story of one Wi-Fi code — settles "I paid but it cut me off". */
export function CodeHistory({ code, onClose }: { code: string | null; onClose: () => void }) {
  const { data, loading, error } = useApi<any>(code ? `/ops/wifi-codes/${encodeURIComponent(code)}/history/` : null, [code]);
  const tone: Record<string, string> = { green: "bg-emerald-500", blue: "bg-sky-500", amber: "bg-amber-500", red: "bg-red-500", slate: "bg-slate-400" };
  return (
    <Modal open={!!code} onClose={onClose} title={`Wi-Fi code ${code || ""}`}>
      {loading && !data ? <Loading /> : error ? <Alert tone="error">{err(error)}</Alert> : data && <div className="space-y-4" data-testid="code-history-body">
        <div className="grid grid-cols-2 gap-2 text-sm">
          <Stat label="Package" value={data.package} /><Stat label={data.minutes_left ? "Time left" : "Status"} value={data.minutes_left ? (data.minutes_left >= 60 ? `${Math.floor(data.minutes_left / 60)} h ${data.minutes_left % 60} min` : `${data.minutes_left} min`) : data.status} tone={data.minutes_left ? "green" : "slate"} />
          <Stat label="Devices" value={num(data.devices.length)} /><Stat label="Data used" value={bytes(data.data_used_bytes)} />
        </div>
        <p className="text-sm text-slate-500">{data.bought}{data.price ? ` · KES ${data.price}` : ""}{data.phone ? ` · ${data.phone}` : ""} · {data.location}{data.devices.length ? ` · ${data.devices.join(", ")}` : ""}</p>
        <ol className="relative space-y-3 border-l border-slate-200 pl-4 dark:border-white/10">
          {data.events.map((e: any, i: number) => <li key={i} className="relative">
            <span className={`absolute -left-[21px] top-1.5 h-2.5 w-2.5 rounded-full ${tone[e.tone] || tone.slate}`} />
            <p className="text-xs text-slate-500">{dt(e.at)}</p><p className="text-sm">{e.what}</p></li>)}
        </ol>
      </div>}
    </Modal>
  );
}

/** Renew link to customers whose plan ended — WhatsApp first (SMS costs money per message). */
function RenewLinkModal({ ids, onClose, onDone }: { ids: string[] | null; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const [channel, setChannel] = useState("whatsapp");
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<any>(null);
  useEffect(() => { if (ids) setRes(null); }, [ids]);
  return (
    <Modal open={!!ids} onClose={onClose} title={`Send a renew link to ${ids?.length || 0} customer${ids?.length === 1 ? "" : "s"}`}>
      <div className="space-y-3">
        <p className="text-sm text-slate-500">Each customer gets their own one-tap link to pay and reconnect, no login needed. Customers whose plan is still running are skipped.</p>
        <Field label="Send by"><Select value={channel} onChange={(e) => setChannel(e.target.value)} options={[{ value: "whatsapp", label: "WhatsApp" }, { value: "sms", label: "SMS (costs per message)" }, { value: "telegram", label: "Telegram (customers who connected it)" }]} /></Field>
        {res && <Alert tone={res.failed || res.skipped ? "warning" : "success"}>{res.sent} sent{res.skipped ? ` · ${res.skipped} skipped` : ""}{res.failed ? ` · ${res.failed} failed` : ""}{res.problems?.length ? <ul className="mt-1 list-disc pl-5 text-xs">{res.problems.map((x: string) => <li key={x}>{x}</li>)}</ul> : null}</Alert>}
        <Button loading={busy} onClick={async () => { setBusy(true); try { const r = await post("/ops/lists/reconnect-sms/", { ids, channel }); setRes(r); toast(`Renew link sent to ${r.sent}`, "success"); onDone(); } catch (e) { toast(err(e), "error"); } setBusy(false); }}>Send</Button>
      </div>
    </Modal>
  );
}

function SyncModal({ open, onClose, routers, onDone }: { open: boolean; onClose: () => void; routers: any[]; onDone: () => void }) {
  const toast = useToast();
  const [router, setRouter] = useState("");
  const [res, setRes] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) setRes(null); }, [open]);
  return (
    <Modal open={open} onClose={onClose} title="Sync customers to routers">
      <div className="space-y-3">
        <p className="text-sm text-slate-500">Re-adds every <b>paid</b> customer's login, speed and access to the router, and switches off anyone who hasn't paid. Use it after a router was reset or replaced, or after changes made directly on a router.</p>
        <Field label="Routers"><Select value={router} onChange={(e) => setRouter(e.target.value)} options={[{ value: "", label: "Sync all — every router (re-add customers)" }, ...routers.map((r) => ({ value: String(r.id), label: `Sync by router: ${r.name}` }))]} /></Field>
        {res && <Alert tone={res.failed ? "warning" : "success"}>{res.added} paid customers re-added · {res.switched_off} unpaid switched off{res.failed ? ` · ${res.failed} failed` : ""}{res.errors?.length ? <ul className="mt-1 list-disc pl-5 text-xs">{res.errors.map((x: string) => <li key={x}>{x}</li>)}</ul> : null}</Alert>}
        <Button loading={busy} onClick={async () => { setBusy(true); try { setRes(await post("/ops/lists/sync/", router ? { router } : {})); onDone(); toast("Sync finished", "success"); } catch (e) { toast(err(e), "error"); } setBusy(false); }}>{router ? "Sync this router" : "Sync all"}</Button>
      </div>
    </Modal>
  );
}

/* ---------------------------------------------------------------- the Wi-Fi login page on/off (safe) */
export function HotspotServer() {
  const toast = useToast();
  const nav = useRouter();
  const { user } = useAuth();
  const owner = ["super_admin", "isp_owner"].includes(user?.role || "");
  const routers = useApi<any>("/network/routers/?page_size=200");
  const locs = useApi<any>("/hotspot/locations/?page_size=200");
  const pauses = useApi<any>("/ops/hotspot-pauses/");
  const [dlg, setDlg] = useState<any>(null);
  const paused: Record<string, any> = Object.fromEntries((pauses.data?.results || []).map((p: any) => [String(p.router_id), p]));
  // Only routers that run a Wi-Fi login page (home/PPPoE routers have none to switch off).
  const hsIds = new Set((locs.data?.results || []).map((l: any) => String(l.router)).filter(Boolean));
  const hsRouters = (routers.data?.results || []).filter((r: any) => r.role === "hotspot" || hsIds.has(String(r.id)) || paused[String(r.id)]);
  const resume = async (r: any) => { try { await post(`/ops/routers/${r.id}/hotspot/`, { enabled: true }); toast("Login page is back on", "success"); pauses.reload(); window.dispatchEvent(new Event("np-hotspot-pause")); } catch (e) { toast(err(e), "error"); } };
  return (
    <div className="space-y-4">
      <PageHeader title="Disable hotspot server" subtitle="Switch the Wi-Fi login page off on a router for a set time — for example while M-Pesa payments are down." />
      <Alert tone="warning">While the login page is off, <b>everyone on that router gets internet for free</b>, without paying or signing in. So only the owner can do it, a reason is required, and it always comes back on by itself (at most 3 hours). A red notice stays on every staff screen until it's back on.</Alert>
      {!owner && <Alert tone="info">Only the owner can switch the login page off. You can switch it back ON if it's off.</Alert>}
      {routers.loading || locs.loading ? <Loading /> : <Card><Table rows={hsRouters} empty="No hotspot routers yet. Routers that run a Wi-Fi login page show here." noDetails onRowClick={(r: any) => nav.push(`/admin/hotspot/routers/${r.id}`)} columns={[
        { key: "name", label: "Router name" }, { key: "host", label: "IP address" },
        { key: "hs", label: "Hotspot server", render: (r: any) => paused[String(r.id)] ? <Badge tone="red">Disabled · back on in {paused[String(r.id)].minutes_left} min</Badge> : <Badge tone="green">Enabled</Badge> },
        { key: "why", label: "Reason", render: (r: any) => paused[String(r.id)] ? `${paused[String(r.id)].reason} (${paused[String(r.id)].by})` : "—" },
        { key: "m", label: "Manage", render: (r: any) => paused[String(r.id)] ? <Button size="sm" onClick={() => resume(r)}>Enable hotspot server</Button>
          : owner ? <Button size="sm" variant="danger" onClick={() => setDlg({ router: r, minutes: "20", reason: "" })}>Disable hotspot server</Button> : "—" }]} /></Card>}
      <Modal open={!!dlg} onClose={() => setDlg(null)} title={`Disable the login page on ${dlg?.router?.name}`}>
        <div className="space-y-3">
          <Alert tone="warning">Everyone on {dlg?.router?.name} will get free internet until it comes back on.</Alert>
          <Field label="Turn back on automatically after"><Select value={dlg?.minutes || "20"} onChange={(e) => setDlg({ ...dlg, minutes: e.target.value })} options={[["20", "20 minutes"], ["40", "40 minutes"], ["60", "1 hour"], ["120", "2 hours"], ["180", "3 hours"]].map(([v, l]) => ({ value: v, label: l }))} /></Field>
          <Field label="Reason (recorded)"><Input value={dlg?.reason || ""} onChange={(e) => setDlg({ ...dlg, reason: e.target.value })} placeholder="e.g. M-Pesa STK is down" /></Field>
          <Button variant="danger" disabled={(dlg?.reason || "").trim().length < 5} onClick={async () => {
            try { await post(`/ops/routers/${dlg.router.id}/hotspot/`, { enabled: false, minutes: dlg.minutes, reason: dlg.reason }); toast("Login page off — it comes back on by itself", "success"); setDlg(null); pauses.reload(); window.dispatchEvent(new Event("np-hotspot-pause")); }
            catch (e) { toast(err(e), "error"); } }}>Disable for {(({ "20": "20 minutes", "40": "40 minutes", "60": "1 hour", "120": "2 hours", "180": "3 hours" } as any)[dlg?.minutes || "20"])}</Button>
        </div>
      </Modal>
    </div>
  );
}

/** Red notice on staff screens while any router's Wi-Fi login page is off (free internet there). */
export function HotspotPauseBanner() {
  const { can, user } = useAuth();
  const staff = !!user && !["residential_customer", "business_customer", "hotspot_customer", "partner", "vendor", "student"].includes(user.role) && (can("network.view") || ["super_admin", "isp_owner"].includes(user.role));
  const { data, reload } = useApi<any>(staff ? "/ops/hotspot-pauses/" : null, [staff]);
  useEffect(() => {
    if (!staff) return;
    const t = setInterval(reload, 60000);
    const on = () => reload();
    window.addEventListener("np-hotspot-pause", on);
    return () => { clearInterval(t); window.removeEventListener("np-hotspot-pause", on); };
  }, [staff, reload]);
  const rows = data?.results || [];
  if (!rows.length) return null;
  return (
    <div role="alert" data-testid="hotspot-pause-banner" className="mb-4 rounded-xl border border-red-300 bg-red-50 p-3 text-sm text-red-800 dark:border-red-500/40 dark:bg-red-500/10 dark:text-red-200">
      <b>Wi-Fi login page is OFF — free internet:</b> {rows.map((p: any) => `${p.router} (back on in ${p.minutes_left} min · ${p.reason})`).join("; ")}.{" "}
      <Link className="font-semibold underline" href="/admin/ops/hotspot-server">Manage</Link>
    </div>
  );
}
