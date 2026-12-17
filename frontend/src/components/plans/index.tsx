"use client";
/**
 * Packages & plans: hotspot / PPPoE / static plans, bandwidth plans (with burst), advanced bandwidth (shared pools),
 * quality of service, hotspot trials, plans under FUP, TV plans and social media bundles.
 */
import clsx from "clsx";
import { ArrowDown, ArrowUp, Copy, Gauge, Plus, RefreshCw, Trash2, Tv } from "lucide-react";
import { useState } from "react";
import { confirmAction } from "@/components/Dialogs";
import { Alert, Badge, Button, Card, ErrorState, Field, Input, Loading, Modal, PageHeader, Select, Table, useToast } from "@/components/ui";
import { api, del, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt, kes } from "@/lib/format";
import { useApi } from "@/lib/hooks";

type Kind = "hotspot" | "pppoe" | "static";
const err = (e: any) => e?.message || "Something went wrong";
const APPS: Record<string, string> = { whatsapp: "WhatsApp", facebook: "Facebook & Messenger", instagram: "Instagram", tiktok: "TikTok", youtube: "YouTube", x: "X (Twitter)", telegram: "Telegram", snapchat: "Snapchat", netflix: "Netflix" };
const UNITS: [string, number][] = [["Minutes", 1], ["Hours", 60], ["Days", 1440], ["Months", 43200]];
const TITLES: Record<Kind, [string, string]> = {
  hotspot: ["Hotspot plans", "Wi-Fi packages sold on the sign-in page, by agents and as vouchers."],
  pppoe: ["PPPoE plans", "Home and business plans for PPPoE customers, with their router address pools."],
  static: ["Static IP plans", "Plans for customers with a fixed address, given out from a static IP pool."],
};

export function validity(min: number) {
  if (!min) return "—";
  if (min % 43200 === 0) return `${min / 43200} month${min / 43200 > 1 ? "s" : ""}`;
  if (min % 1440 === 0) return `${min / 1440} day${min / 1440 > 1 ? "s" : ""}`;
  if (min % 60 === 0) return `${min / 60} hr${min / 60 > 1 ? "s" : ""}`;
  return `${min} min`;
}
function splitValidity(min: number): [number, number] {
  for (const [, m] of [...UNITS].reverse()) if (min && min % m === 0) return [min / m, m];
  return [min || 1, 1];
}
function pushedNote(p: any) {
  if (!p) return "Saved";
  if (p.routers_failed?.length) return `Saved; couldn't reach ${p.routers_failed.join(", ")} yet — use Sync later`;
  return p.routers_updated ? `Saved and sent to ${p.routers_updated} router(s)` : "Saved";
}

/* ================================================================== plans list (hotspot / pppoe / static) */
export function Plans({ kind }: { kind: Kind }) {
  const toast = useToast();
  const { can } = useAuth();
  const manage = can(kind === "hotspot" ? "hotspot.manage" : "catalog.manage");
  const { data, error, reload } = useApi<any>(`/catalog/plans/?kind=${kind}`, [kind]);
  const routers = useApi<any>("/network/router-choices/");
  const [edit, setEdit] = useState<any>(null);
  const [sel, setSel] = useState<number[]>([]);
  const [syncRouter, setSyncRouter] = useState("");
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  const rows: any[] = data.results;
  const toggle = (id: number) => setSel((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));
  const move = async (i: number, d: number) => {
    const ids = rows.map((r) => r.id); const j = i + d; if (j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    try { await post("/catalog/plans/bulk/reorder/", { kind, ids }); reload(); } catch (e) { toast(err(e), "error"); }
  };
  const bulkDelete = async () => {
    if (!(await confirmAction(`Delete ${sel.length} plan(s)? Plans that were already sold or have customers are taken off sale instead, so their records stay.`, { danger: true, okLabel: "Delete" }))) return;
    try { const r = await post("/catalog/plans/bulk/delete/", { kind, ids: sel }); toast(`${r.deleted.length} deleted${r.hidden.length ? `, ${r.hidden.length} taken off sale (already sold)` : ""}`, "success"); setSel([]); reload(); } catch (e) { toast(err(e), "error"); }
  };
  const sync = async () => {
    try { const r = await post("/catalog/plans/bulk/sync/", { kind, ids: sel, router: syncRouter || null }); toast(`${r.plans} plan(s) sent: ${r.routers_updated} router update(s)${r.routers_failed.length ? `; couldn't reach ${r.routers_failed.join(", ")}` : ""}. Routers using RADIUS read speeds at each login.`, r.routers_failed.length ? "error" : "success"); } catch (e) { toast(err(e), "error"); }
  };
  const copy = async (p: any) => { try { await post(`/catalog/plans/${p.id}/copy/`); toast(`Copied. The copy is hidden until you switch it on.`, "success"); reload(); } catch (e) { toast(err(e), "error"); } };
  const [t, sub] = TITLES[kind];
  return (
    <div className="space-y-5" data-testid={`plans-${kind}`}>
      <PageHeader title={t} subtitle={sub} actions={manage && <Button onClick={() => setEdit({})} data-testid="plan-new"><Plus className="h-4 w-4" />New plan</Button>} />
      {manage && <Card>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm text-slate-500">{sel.length ? `${sel.length} selected` : "Tick plans to act on several at once"}</span>
          <div className="ml-auto flex flex-wrap items-center gap-2">
            <Select value={syncRouter} onChange={(e) => setSyncRouter(e.target.value)} placeholder="All routers" options={(routers.data?.results || []).map((r: any) => ({ value: String(r.id), label: r.name }))} />
            <Button variant="outline" onClick={sync} data-testid="plans-sync"><RefreshCw className="h-4 w-4" />{sel.length ? "Sync selected" : "Sync all"} to routers</Button>
            <Button variant="danger" disabled={!sel.length} onClick={bulkDelete} data-testid="plans-delete"><Trash2 className="h-4 w-4" />Delete selected</Button>
          </div>
        </div>
      </Card>}
      <Card>
        <Table rows={rows} noDetails empty="No plans yet." columns={[
          ...(manage ? [{ key: "sel", label: "", render: (p: any) => <input type="checkbox" aria-label={`Select ${p.name}`} checked={sel.includes(p.id)} onChange={() => toggle(p.id)} /> }] : []),
          { key: "name", label: "Plan", render: (p: any) => <div><span className="font-medium">{p.name}</span>
            <div className="mt-1 flex flex-wrap gap-1">{!p.is_active && <Badge tone="slate">hidden</Badge>}{p.is_featured && <Badge tone="amber"><span>{p.popular_label || "Most popular"}</span></Badge>}
              {p.tv_combo && <Badge tone="violet"><span>TV + phone</span></Badge>}{!p.self_purchase && <Badge tone="slate">staff / vouchers only</Badge>}{p.device_pass && <Badge tone="blue">TV pass</Badge>}</div></div> },
          { key: "price", label: "Price", render: (p: any) => kes(p.price) },
          { key: "minutes", label: "Validity", render: (p: any) => validity(p.minutes) },
          { key: "speed", label: "Bandwidth", render: (p: any) => <span>{p.bandwidth_profile_name || `${p.download_mbps}/${p.upload_mbps} Mbps`}{p.shared_pool_name && <span className="block text-xs text-slate-500">pool: {p.shared_pool_name}</span>}</span> },
          ...(kind === "hotspot" ? [{ key: "data", label: "Data", render: (p: any) => p.data_cap_mb ? `${p.data_cap_mb} MB` : "Unlimited" }, { key: "devices", label: "Devices" }] : []),
          ...(kind === "pppoe" ? [{ key: "pools", label: "Pools (active / expired)", render: (p: any) => <span className="font-mono text-xs">{p.active_pool || "—"} / {p.expired_pool || "—"}</span> }] : []),
          ...(kind === "static" ? [{ key: "range", label: "IP range", render: (p: any) => <span className="font-mono text-xs">{p.static_ip_range || "—"}</span> }] : []),
          { key: "priority", label: "Priority", render: (p: any) => p.priority && p.priority !== 8 ? p.priority : "—" },
          ...(kind === "hotspot" ? [{ key: "locations", label: "Sold at", render: (p: any) => p.locations?.length ? p.locations.map((l: any) => l.name).join(", ") : <span className="text-slate-400">nowhere</span> }] : []),
          { key: "in_use", label: kind === "hotspot" ? "Sold (30 days)" : "Customers" },
          ...(manage ? [{ key: "act", label: "", render: (p: any) => { const i = rows.indexOf(p); return <div className="flex items-center gap-1">
            <button aria-label={`Move ${p.name} up`} className="rounded p-1 hover:bg-slate-100 disabled:opacity-30 dark:hover:bg-white/10" disabled={i === 0} onClick={() => move(i, -1)}><ArrowUp className="h-4 w-4" /></button>
            <button aria-label={`Move ${p.name} down`} className="rounded p-1 hover:bg-slate-100 disabled:opacity-30 dark:hover:bg-white/10" disabled={i === rows.length - 1} onClick={() => move(i, 1)}><ArrowDown className="h-4 w-4" /></button>
            <Button size="sm" variant="ghost" onClick={() => copy(p)} aria-label={`Copy ${p.name}`}><Copy className="h-3.5 w-3.5" /></Button>
            <Button size="sm" variant="outline" onClick={() => setEdit(p)}>Edit</Button></div>; } }] : []),
        ]} />
      </Card>
      {edit && <PlanForm kind={kind} plan={edit.id ? edit : undefined} meta={data} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); reload(); }} />}
    </div>
  );
}

function PlanForm({ kind, plan, meta, onClose, onSaved }: { kind: Kind; plan?: any; meta: any; onClose: () => void; onSaved: () => void }) {
  const toast = useToast();
  const locs = useApi<any>(kind === "hotspot" ? "/hotspot/locations/?page_size=200" : null);
  const [v, u] = splitValidity(plan?.minutes || (kind === "hotspot" ? 60 : 43200));
  const [f, setF] = useState<any>(plan ? { ...plan, locations: (plan.locations || []).map((l: any) => l.id), bandwidth_profile: plan.bandwidth_profile || "", shared_pool: plan.shared_pool || "" }
    : { is_active: true, self_purchase: true, is_featured: false, tv_combo: false, download_mbps: 5, upload_mbps: 2, devices: 1, priority: 8, locations: [], bandwidth_profile: "", shared_pool: "" });
  const [num, setNum] = useState(v);
  const [unit, setUnit] = useState(u);
  const [limitType, setLimitType] = useState(plan?.data_cap_mb ? "limited" : "unlimited");
  const [busy, setBusy] = useState(false);
  const set = (k: string, x: any) => setF((o: any) => ({ ...o, [k]: x }));
  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true);
    const body: any = { kind, name: f.name, price: f.price, minutes: Number(num) * unit, is_active: f.is_active, self_purchase: f.self_purchase,
      is_featured: f.is_featured, popular_label: f.popular_label || "", priority: f.priority || 8,
      bandwidth_profile: f.bandwidth_profile || null, shared_pool: f.shared_pool || null };
    if (!f.bandwidth_profile) { body.download_mbps = f.download_mbps; body.upload_mbps = f.upload_mbps; }
    if (kind === "hotspot") Object.assign(body, { devices: f.devices, data_cap_mb: limitType === "limited" ? f.data_cap_mb : "", locations: f.locations, tv_combo: f.tv_combo });
    if (kind === "pppoe") Object.assign(body, { active_pool: f.active_pool || "", expired_pool: f.expired_pool || "" });
    if (kind === "static") body.static_ip_range = f.static_ip_range || "";
    try {
      const r = plan ? await api(`/catalog/plans/${plan.id}/`, { method: "PATCH", json: body }) : await post("/catalog/plans/", body);
      toast(pushedNote(r.pushed), r.pushed?.routers_failed?.length ? "error" : "success"); onSaved();
    } catch (x) { toast(err(x), "error"); }
    setBusy(false);
  };
  // Not inside a <label>: a label would rename the first button to the whole label text for screen readers.
  const YesNo = ({ k, label, hint }: { k: string; label: string; hint?: string }) => (
    <div role="group" aria-label={label}><p className="mb-1.5 text-sm font-medium">{label}</p><div className="flex gap-2">{[true, false].map((b) => (
      <button key={String(b)} type="button" aria-pressed={f[k] === b} onClick={() => set(k, b)} className={clsx("rounded-lg border px-3 py-1.5 text-sm", f[k] === b ? "border-electric-500 bg-electric-500 text-white" : "border-slate-200 dark:border-white/10")}>{b ? "Yes" : "No"}</button>))}</div>
      {hint && <p className="mt-1 text-xs text-slate-500">{hint}</p>}</div>);
  return (
    <Modal open onClose={onClose} title={plan ? `Edit ${plan.name}` : `New ${TITLES[kind][0].replace(" plans", "").toLowerCase()} plan`} wide>
      <form className="space-y-5" onSubmit={save} data-no-edit-pause data-testid="plan-form">
        <div className="grid gap-3 md:grid-cols-4">
          <YesNo k="is_active" label="Status (on sale)" />
          <YesNo k="self_purchase" label="Customers can buy it" hint="No = staff, agents and vouchers only" />
          <YesNo k="is_featured" label="Popular package" hint="Ribbon on the sign-in page" />
          {kind === "hotspot" && <YesNo k="tv_combo" label="TV + phone combo" hint="Buyer can add a TV to the same payment" />}
        </div>
        {f.is_featured && <Field label="Ribbon text" hint='Blank = "Most popular"'><Input value={f.popular_label || ""} maxLength={30} onChange={(e) => set("popular_label", e.target.value)} placeholder="Most popular" /></Field>}
        <div className="grid gap-3 md:grid-cols-3">
          <Field label="Plan name" className="md:col-span-2"><Input required value={f.name || ""} onChange={(e) => set("name", e.target.value)} placeholder={kind === "hotspot" ? "3 hours" : "Home 10 Mbps"} /></Field>
          <Field label="Price (KES)"><Input required type="number" min={1} step="any" value={f.price ?? ""} onChange={(e) => set("price", e.target.value)} /></Field>
          <div><p className="mb-1.5 text-sm font-medium">Validity</p><div className="flex gap-2"><Input required type="number" min={1} aria-label="Validity" value={num} onChange={(e) => setNum(Number(e.target.value))} />
            <Select aria-label="Validity unit" value={String(unit)} onChange={(e) => setUnit(Number(e.target.value))} options={UNITS.map(([l, m]) => ({ value: String(m), label: l }))} /></div></div>
          {kind === "hotspot" && <Field label="Plan type"><Select value={limitType} onChange={(e) => setLimitType(e.target.value)} options={[{ value: "unlimited", label: "Unlimited data" }, { value: "limited", label: "Limited data (bundle)" }]} /></Field>}
          {kind === "hotspot" && limitType === "limited" && <Field label="Data limit (MB)" hint="1 GB = 1024 MB"><Input type="number" min={1} value={f.data_cap_mb ?? ""} onChange={(e) => set("data_cap_mb", e.target.value)} /></Field>}
          {kind === "hotspot" && <Field label="Shared users" hint="1 = one device per purchase"><Input type="number" min={1} max={50} value={f.devices} onChange={(e) => set("devices", e.target.value)} /></Field>}
        </div>
        <div className="rounded-xl border border-slate-200 p-4 dark:border-white/10">
          <p className="mb-3 flex items-center gap-2 text-sm font-semibold"><Gauge className="h-4 w-4 text-electric-500" />Bandwidth</p>
          <div className="grid gap-3 md:grid-cols-3">
            <Field label="Bandwidth plan" hint="Reuse a named speed, or type speeds"><Select value={String(f.bandwidth_profile || "")} onChange={(e) => set("bandwidth_profile", e.target.value)} placeholder="Custom speed"
              options={(meta.bandwidth_profiles || []).map((b: any) => ({ value: String(b.id), label: `${b.name} (${+b.download_mbps}/${+b.upload_mbps} Mbps)` }))} /></Field>
            {!f.bandwidth_profile && <><Field label="Download (Mbps)"><Input type="number" min={0.1} step="any" value={f.download_mbps} onChange={(e) => set("download_mbps", e.target.value)} /></Field>
              <Field label="Upload (Mbps)"><Input type="number" min={0.1} step="any" value={f.upload_mbps} onChange={(e) => set("upload_mbps", e.target.value)} /></Field></>}
            <Field label="Advanced bandwidth (shared pool)" hint="Share a pool equally (PCQ); busy routers only"><Select value={String(f.shared_pool || "")} onChange={(e) => set("shared_pool", e.target.value)} placeholder="None (normal bandwidth)"
              options={(meta.shared_pools || []).map((s: any) => ({ value: String(s.id), label: s.name }))} /></Field>
            <Field label="Priority" hint={meta.settings?.priority_tiers ? "1 = served first when the router is busy" : "Priority tiers are switched off (Quality of service)"}>
              <Select value={String(f.priority || 8)} onChange={(e) => set("priority", Number(e.target.value))} options={[{ value: "8", label: "Default (no priority)" }, ...[1, 2, 3, 4, 5, 6, 7].map((n) => ({ value: String(n), label: n === 1 ? "1 (highest)" : String(n) }))]} /></Field>
          </div>
        </div>
        {kind === "pppoe" && <div className="grid gap-3 md:grid-cols-2">
          <Field label="Active IP pool" hint="Pool name on the router for paid customers"><Input value={f.active_pool || ""} onChange={(e) => set("active_pool", e.target.value)} placeholder="pppoe-pool" /></Field>
          <Field label="Expired IP pool" hint="Optional: expired customers land here and see the payment page"><Input value={f.expired_pool || ""} onChange={(e) => set("expired_pool", e.target.value)} placeholder="expired-pppoe-pool" /></Field>
        </div>}
        {kind === "static" && <Field label="Static IP range (pool)" hint="The router pool your static customers get addresses from"><Input required value={f.static_ip_range || ""} onChange={(e) => set("static_ip_range", e.target.value)} placeholder="static-pool" /></Field>}
        {kind === "hotspot" && <div><p className="mb-2 text-sm font-semibold">Sold at</p><div className="flex flex-wrap gap-2">{(locs.data?.results || locs.data || []).map((l: any) => (
          <label key={l.id} className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-1.5 text-sm dark:border-white/10"><input type="checkbox" checked={f.locations.includes(l.id)} onChange={(e) => set("locations", e.target.checked ? [...f.locations, l.id] : f.locations.filter((x: number) => x !== l.id))} />{l.name}</label>))}</div></div>}
        <div className="flex justify-end gap-2"><Button type="button" variant="ghost" onClick={onClose}>Cancel</Button><Button type="submit" loading={busy} data-testid="plan-save">Save</Button></div>
      </form>
    </Modal>
  );
}

/* ====================================================================================== bandwidth plans */
export function BandwidthPlans() {
  const toast = useToast();
  const { can } = useAuth();
  const manage = can("catalog.manage");
  const { data, error, reload } = useApi<any>("/catalog/plans/bandwidth/");
  const [edit, setEdit] = useState<any>(null);
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  const remove = async (b: any) => { if (!(await confirmAction(`Delete the bandwidth plan "${b.name}"?`, { danger: true }))) return; try { await del(`/catalog/plans/bandwidth/${b.id}/`); reload(); } catch (e) { toast(err(e), "error"); } };
  return (
    <div className="space-y-5" data-testid="bandwidth-plans">
      <PageHeader title="Bandwidth plans" subtitle="Named speeds you reuse across plans. Change one here and every plan using it follows, on every router." actions={manage && <Button onClick={() => setEdit({ burst: false })}><Plus className="h-4 w-4" />New bandwidth</Button>} />
      <Card><Table rows={data.results} noDetails empty="No bandwidth plans yet." columns={[
        { key: "name", label: "Bandwidth name", render: (b: any) => <span className="font-medium">{b.name}</span> },
        { key: "rate", label: "Rate (down / up)", render: (b: any) => `${b.download_mbps} / ${b.upload_mbps} Mbps` },
        { key: "burst", label: "Burst", render: (b: any) => b.burst ? <span className="text-xs">Limit {b.burst_download_mbps}/{b.burst_upload_mbps} Mbps · threshold {b.threshold_download_mbps ?? "—"}/{b.threshold_upload_mbps ?? "—"} · {b.burst_seconds}s</span> : <span className="text-slate-400">off</span> },
        { key: "used_by", label: "Used by", render: (b: any) => b.used_by.length ? b.used_by.map((x: any) => x.name).join(", ") : <span className="text-slate-400">no plans</span> },
        ...(manage ? [{ key: "x", label: "", render: (b: any) => <div className="flex gap-1"><Button size="sm" variant="outline" onClick={() => setEdit(b)}>Edit</Button><Button size="sm" variant="ghost" onClick={() => remove(b)}><Trash2 className="h-3.5 w-3.5" /></Button></div> }] : [])]} /></Card>
      {edit && <BandwidthForm b={edit} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); reload(); }} />}
    </div>
  );
}

function BandwidthForm({ b, onClose, onSaved }: { b: any; onClose: () => void; onSaved: () => void }) {
  const toast = useToast();
  const [f, setF] = useState<any>({ ...b });
  const set = (k: string, v: any) => setF((o: any) => ({ ...o, [k]: v }));
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    try { const r = await post(b.id ? `/catalog/plans/bandwidth/${b.id}/` : "/catalog/plans/bandwidth/", f); toast(r.pushed?.plans ? `Saved; ${r.pushed.plans} plan(s) updated` : "Saved", "success"); onSaved(); } catch (x) { toast(err(x), "error"); }
  };
  const N = (k: string, label: string, hint?: string) => <Field label={label} hint={hint}><Input type="number" min={0.1} step="any" value={f[k] ?? ""} onChange={(e) => set(k, e.target.value)} /></Field>;
  return (
    <Modal open onClose={onClose} title={b.id ? `Edit ${b.name}` : "New bandwidth"}>
      <form className="space-y-4" onSubmit={save} data-no-edit-pause data-testid="bandwidth-form">
        <Field label="Bandwidth name"><Input required value={f.name || ""} onChange={(e) => set("name", e.target.value)} placeholder="5 Mbps" /></Field>
        <div className="grid gap-3 sm:grid-cols-2">{N("download_mbps", "Rate download (Mbps)")}{N("upload_mbps", "Rate upload (Mbps)")}</div>
        <label className="flex items-center gap-2 text-sm font-medium"><input type="checkbox" checked={!!f.burst} onChange={(e) => set("burst", e.target.checked)} />Enable burst (at your own risk)</label>
        {f.burst && <>
          <Alert tone="warning">A wrong burst setting can give customers more speed than they paid for, or stop them connecting. Burst speeds must be above the normal speeds and the thresholds at or below them.</Alert>
          <div className="grid gap-3 sm:grid-cols-2">{N("burst_download_mbps", "Burst limit download (Mbps)")}{N("burst_upload_mbps", "Burst limit upload (Mbps)")}
            {N("threshold_download_mbps", "Threshold download (Mbps)", "Burst stops once average use passes this")}{N("threshold_upload_mbps", "Threshold upload (Mbps)")}
            <Field label="Burst time (seconds)"><Input type="number" min={1} max={3600} value={f.burst_seconds ?? ""} onChange={(e) => set("burst_seconds", e.target.value)} /></Field></div></>}
        <div className="flex justify-end gap-2"><Button type="button" variant="ghost" onClick={onClose}>Cancel</Button><Button type="submit">Save</Button></div>
      </form>
    </Modal>
  );
}

/* ==================================================================================== advanced bandwidth */
export function AdvancedBandwidth() {
  const toast = useToast();
  const { can } = useAuth();
  const manage = can("catalog.manage");
  const { data, error, reload } = useApi<any>("/catalog/plans/pools/");
  const routers = useApi<any>("/network/router-choices/");
  const [rid, setRid] = useState("");
  const script = useApi<any>(`/catalog/plans/pools/?script=1${rid ? `&router=${rid}` : ""}`, [rid, data]);
  const [edit, setEdit] = useState<any>(null);
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  const remove = async (s: any) => { if (!(await confirmAction(`Delete the pool "${s.name}"?`, { danger: true }))) return; try { await del(`/catalog/plans/pools/${s.id}/`); reload(); } catch (e) { toast(err(e), "error"); } };
  const toggle = async (s: any) => { try { await post(`/catalog/plans/pools/${s.id}/`, { is_active: !s.is_active }); reload(); } catch (e) { toast(err(e), "error"); } };
  const rate = (k: number) => (k >= 1000 ? `${k / 1000}M` : `${k}k`);
  return (
    <div className="space-y-5" data-testid="advanced-bandwidth">
      <PageHeader title="Advanced bandwidth (PCQ)" subtitle="A shared pool the whole plan splits equally when it's busy, so the 200th customer online gets the same as the 1st." actions={manage && <Button onClick={() => setEdit({ unit: "Mbps" })}><Plus className="h-4 w-4" />Add pool</Button>} />
      <Alert tone="info"><b>Before you use this:</b> it only helps busy routers with many people online at once. On small routers (hAP lite, RB951, RB2011) leave it off: RouterOS already shares speed well there and this only adds CPU load.</Alert>
      <Card title="How it works">
        <div className="grid gap-4 text-sm text-slate-600 md:grid-cols-2 dark:text-slate-300">
          <p>Normally every customer gets their own queue at their plan speed. When the line is busy, the router serves the queues at the top of its list first, so customers lower down can be left with almost nothing even though they pay the same.</p>
          <p>A pool puts everyone on the plan into one shared pipe and splits it equally among whoever is online. Each customer still keeps their plan speed as a ceiling: they get the smaller of their ceiling and their fair share.</p>
        </div>
        <table className="mt-4 w-full text-left text-sm"><thead><tr className="border-b text-xs uppercase text-slate-500 dark:border-white/10"><th className="py-2">Online on the plan</th><th>Fair share of a 100 Mbps pool</th><th>Plan ceiling</th><th>Each customer gets</th></tr></thead>
          <tbody>{[[5, 20], [20, 5], [40, 2.5], [100, 1]].map(([n, s]) => <tr key={n} className="border-b border-slate-100 dark:border-white/5"><td className="py-1.5">{n}</td><td>{s} Mbps</td><td>5 Mbps</td><td className="font-semibold">{Math.min(5, s)} Mbps</td></tr>)}</tbody></table>
        <p className="mt-3 text-xs text-slate-500">Size the pool to your real line speed (or what the plan should share), and keep it larger than one customer's speed.</p>
      </Card>
      <Card title="Shared pools"><Table rows={data.results} noDetails empty="No pools yet. Add one, then choose it as the Advanced bandwidth of a plan." columns={[
        { key: "name", label: "Name", render: (s: any) => <span className="font-medium">{s.name}</span> },
        { key: "pool", label: "Shared pool (down / up)", render: (s: any) => `${rate(s.download_kbps)} / ${rate(s.upload_kbps)}` },
        { key: "is_active", label: "Status", render: (s: any) => manage ? <button onClick={() => toggle(s)}><Badge tone={s.is_active ? "green" : "slate"}>{s.is_active ? "Enabled" : "Disabled"}</Badge></button> : <Badge tone={s.is_active ? "green" : "slate"}>{s.is_active ? "Enabled" : "Disabled"}</Badge> },
        { key: "used_by", label: "Used by plans", render: (s: any) => s.used_by.length ? s.used_by.map((x: any) => x.name).join(", ") : "0" },
        ...(manage ? [{ key: "x", label: "", render: (s: any) => <div className="flex gap-1"><Button size="sm" variant="outline" onClick={() => setEdit({ ...s, download: s.download_kbps / 1000, upload: s.upload_kbps / 1000, unit: "Mbps" })}>Edit</Button><Button size="sm" variant="ghost" onClick={() => remove(s)}><Trash2 className="h-3.5 w-3.5" /></Button></div> }] : [])]} /></Card>
      <Card title="Router commands" subtitle="Paste on each router that serves these plans. Only plans you attach a pool to are affected." action={<div className="flex gap-2"><Select value={rid} onChange={(e) => setRid(e.target.value)} placeholder="Any router" options={(routers.data?.results || []).map((r: any) => ({ value: String(r.id), label: r.name }))} />
        <Button size="sm" variant="outline" onClick={() => { navigator.clipboard.writeText(script.data?.script || ""); toast("Copied"); }}><Copy className="h-3.5 w-3.5" />Copy</Button></div>}>
        <pre className="max-h-80 overflow-auto rounded-xl bg-slate-900 p-3 text-xs text-slate-100">{script.data?.script || "Loading…"}</pre></Card>
      {edit && <Modal open onClose={() => setEdit(null)} title={edit.id ? `Edit ${edit.name}` : "Add shared pool"}>
        <form className="space-y-3" data-no-edit-pause onSubmit={async (e) => { e.preventDefault(); try { await post(edit.id ? `/catalog/plans/pools/${edit.id}/` : "/catalog/plans/pools/", edit); setEdit(null); reload(); toast("Saved", "success"); } catch (x) { toast(err(x), "error"); } }}>
          <p className="text-sm text-slate-500">The shared pool is the total pipe the whole plan splits equally among active customers. Each customer keeps their plan speed as their ceiling.</p>
          <Field label="Name"><Input required value={edit.name || ""} onChange={(e) => setEdit({ ...edit, name: e.target.value })} placeholder="Rush hour" /></Field>
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Shared pool download"><Input required type="number" min={1} step="any" value={edit.download ?? ""} onChange={(e) => setEdit({ ...edit, download: e.target.value })} /></Field>
            <Field label="Shared pool upload"><Input required type="number" min={1} step="any" value={edit.upload ?? ""} onChange={(e) => setEdit({ ...edit, upload: e.target.value })} /></Field>
            <Field label="Unit"><Select value={edit.unit} onChange={(e) => setEdit({ ...edit, unit: e.target.value })} options={["Mbps", "Kbps"]} /></Field>
          </div>
          <div className="flex justify-end gap-2"><Button type="button" variant="ghost" onClick={() => setEdit(null)}>Cancel</Button><Button type="submit">Save</Button></div>
        </form></Modal>}
    </div>
  );
}

/* ===================================================================================== quality of service */
export function QualityOfService() {
  const toast = useToast();
  const { can } = useAuth();
  const { data, error, reload } = useApi<any>("/catalog/plans/settings/");
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  const set = async (k: string, v: boolean) => { try { await post("/catalog/plans/settings/", { [k]: v }); reload(); toast(v ? "Turned on" : "Turned off", "success"); } catch (e) { toast(err(e), "error"); } };
  const Cap = ({ title, text, status, children }: { title: string; text: string; status: React.ReactNode; children?: React.ReactNode }) => (
    <div className="rounded-2xl border border-slate-200 p-4 dark:border-white/10"><div className="flex items-center gap-2"><p className="font-semibold">{title}</p><span className="ml-auto">{status}</span></div><p className="mt-1 text-sm text-slate-500">{text}</p>{children}</div>);
  return (
    <div className="space-y-5" data-testid="qos">
      <PageHeader title="Quality of service" subtitle="Turn a capability on here; then set its value per plan when you create or edit a plan." />
      <Alert tone="info">QoS helps most on busy routers with many people online. On small routers RouterOS already handles traffic well.</Alert>
      <div className="grid gap-4 md:grid-cols-2">
        <Cap title="Priority tiers" text="Each plan gets a priority from 1 (highest) to 8 (lowest). When a router is congested, higher-priority plans are served first, so Premium feels faster than Basic at the same speed. It rides inside the speed limit the router already applies: no new queues."
          status={<Badge tone={data.priority_tiers ? "green" : "slate"}>{data.priority_tiers ? "Enabled" : "Disabled"}</Badge>}>
          <div className="mt-3 flex flex-wrap gap-1 text-xs">{[["1", "Highest"], ["2-3", "High"], ["4-5", "Normal"], ["6-7", "Low"], ["8", "Lowest"]].map(([n, l]) => <span key={n} className="rounded-lg bg-slate-100 px-2 py-1 dark:bg-white/5"><b>{n}</b> {l}</span>)}</div>
          {can("catalog.manage") && <Button size="sm" className="mt-3" variant={data.priority_tiers ? "outline" : "primary"} onClick={() => set("priority_tiers", !data.priority_tiers)} data-testid="qos-priority">{data.priority_tiers ? "Disable" : "Enable"}</Button>}
        </Cap>
        <Cap title="Fair sharing & calls first" text="One heavy downloader can't slow everyone: PCQ splits the line equally when it's busy, and voice/video calls and DNS go first."
          status={<Badge tone="blue">Router script</Badge>}><Button size="sm" variant="outline" className="mt-3" href="/admin/ops/router-tools">Open Router tools → Fair sharing (QoS)</Button></Cap>
        <Cap title="Shared pools per plan" text="Everyone on a plan shares one pool equally while keeping their own ceiling." status={<Badge tone="blue">Available</Badge>}>
          <Button size="sm" variant="outline" className="mt-3" href="/admin/plans/advanced-bandwidth">Open Advanced bandwidth</Button></Cap>
        <Cap title="Low latency (Smart Queue)" text="Bufferbloat control (fq_codel / CAKE) so big downloads stop adding lag to calls and gaming. Applied per router at the bottleneck." status={<Badge tone="slate">Coming soon</Badge>} />
      </div>
    </div>
  );
}

/* ======================================================================================== hotspot trials */
export function HotspotTrials() {
  const toast = useToast();
  const [loc, setLoc] = useState("");
  const { data, error, reload } = useApi<any>(`/catalog/plans/trials/${loc ? `?location=${loc}` : ""}`, [loc]);
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  const save = async (id: number, minutes: number) => {
    if (minutes > 0 && !(await confirmAction(`Give ${minutes} free minutes a day at this venue? Each phone and each device gets it once a day.`))) return;
    try { await post("/catalog/plans/trials/", { location: id, free_minutes: minutes }); reload(); toast(minutes ? "Free trial is on" : "Free trial is off", "success"); } catch (e) { toast(err(e), "error"); }
  };
  return (
    <div className="space-y-5" data-testid="trials">
      <PageHeader title="Hotspot trials" subtitle="Let new guests try the Wi-Fi before paying: a few free minutes, once a day per phone number and per device." />
      <Alert tone="warning">A trial is free internet. It's off unless the owner turns it on, every change is recorded, and a phone or device that already had its trial today must pay.</Alert>
      <Card title="Trial on / off per venue"><Table rows={data.locations} noDetails empty="No hotspot venues yet." columns={[
        { key: "name", label: "Venue" }, { key: "router", label: "Router" },
        { key: "free_minutes", label: "Trial", render: (l: any) => l.free_minutes ? <Badge tone="green">{l.free_minutes} min a day</Badge> : <Badge tone="slate">Off</Badge> },
        { key: "used_today", label: "Used today" },
        ...(data.can_change ? [{ key: "x", label: "", render: (l: any) => <div className="flex items-center gap-2">
          <Select value={String(l.free_minutes)} onChange={(e) => save(l.id, Number(e.target.value))} options={[0, 5, 10, 15, 30, 60].map((m) => ({ value: String(m), label: m ? `${m} minutes` : "Off" }))} /></div> }] : [])]} />
        {!data.can_change && <p className="mt-3 text-xs text-slate-500">Only the owner or a super admin can turn trials on or off.</p>}</Card>
      <Card title="Trial users" subtitle="Everyone who used a free trial in the last 7 days." action={<Select value={loc} onChange={(e) => setLoc(e.target.value)} placeholder="All venues" options={data.locations.map((l: any) => ({ value: String(l.id), label: l.name }))} />}>
        <Table rows={data.users} noDetails empty="Nobody used a trial in the last 7 days." columns={[{ key: "started_at", label: "When", render: (u: any) => dt(u.started_at) }, { key: "phone", label: "Phone" }, { key: "mac", label: "Device", render: (u: any) => <span className="font-mono text-xs">{u.mac || "—"}</span> },
          { key: "location", label: "Venue" }, { key: "mb", label: "Data (MB)" }, { key: "status", label: "Status", render: (u: any) => <Badge tone={u.status === "active" ? "green" : "slate"}>{u.status}</Badge> }]} /></Card>
    </div>
  );
}

/* ======================================================================================= plans under FUP */
export function PlansUnderFup() {
  const toast = useToast();
  const { can } = useAuth();
  const { data, reload } = useApi<any>("/catalog/plans/fup/");
  const [pick, setPick] = useState<any>(null);
  if (!data) return <Loading />;
  const save = async () => { try { await post("/catalog/plans/fup/", { profile: pick.id, plans: pick.plans }); setPick(null); reload(); toast("Saved", "success"); } catch (e) { toast(err(e), "error"); } };
  return (
    <Card title="Plans under FUP" subtitle="Put a whole plan under a FUP profile: everyone on it follows that rule (a customer's own FUP setting still wins)." >
      <Table rows={data.profiles} noDetails empty="Create a FUP profile first." columns={[{ key: "name", label: "FUP profile", render: (f: any) => <span className="font-medium">{f.name}</span> },
        { key: "plans", label: "Plans under this FUP", render: (f: any) => f.plans.length ? f.plans.map((p: any) => `${p.name} (${p.kind})`).join(", ") : <span className="text-slate-400">none</span> },
        ...(can("catalog.manage") ? [{ key: "x", label: "", render: (f: any) => <Button size="sm" variant="outline" onClick={() => setPick({ id: f.id, name: f.name, plans: f.plans.map((p: any) => p.id) })}>Choose plans</Button> }] : [])]} />
      {pick && <Modal open onClose={() => setPick(null)} title={`Plans under ${pick.name}`}>
        <div className="max-h-96 space-y-1 overflow-auto">{data.plans.map((p: any) => (
          <label key={p.id} className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm hover:bg-slate-50 dark:hover:bg-white/5"><input type="checkbox" checked={pick.plans.includes(p.id)} onChange={(e) => setPick({ ...pick, plans: e.target.checked ? [...pick.plans, p.id] : pick.plans.filter((x: number) => x !== p.id) })} />
            {p.name} <span className="text-xs text-slate-400">{p.kind}</span>{p.fup_profile && p.fup_profile !== pick.id && <Badge tone="amber" className="ml-auto">has another FUP</Badge>}</label>))}</div>
        <div className="mt-4 flex justify-end gap-2"><Button variant="ghost" onClick={() => setPick(null)}>Cancel</Button><Button onClick={save}>Save</Button></div>
      </Modal>}
    </Card>
  );
}

/* ============================================================================================ TV plans */
export function TvPlans() {
  const toast = useToast();
  const { can } = useAuth();
  const manage = can("hotspot.manage");
  const { data, error, reload } = useApi<any>("/catalog/plans/?kind=hotspot");
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  const setTv = async (p: any, on: boolean) => { try { await post("/ops/plan-options/", { id: p.id, device_pass: on }); reload(); } catch (e) { toast(err(e), "error"); } };
  const setMain = async (on: boolean) => { try { await post("/catalog/plans/settings/", { tv_on_main: on }); reload(); } catch (e) { toast(err(e), "error"); } };
  return (
    <div className="space-y-5" data-testid="tv-plans">
      <PageHeader title="TV plans" subtitle={'Choose which plans appear under "Connect a smart TV or decoder" on the sign-in page. A TV pass connects one device by its MAC address, no sign-in needed.'} />
      <Card>
        <label className="flex items-start gap-3 text-sm"><input type="checkbox" className="mt-1" disabled={!can("catalog.manage")} checked={data.settings.tv_on_main} onChange={(e) => setMain(e.target.checked)} data-testid="tv-on-main" />
          <span><b>Also show TV plans on the main price list</b><span className="block text-slate-500">Off: TV plans show only under "Connect a TV". On: they also show with the normal packages.</span></span></label>
      </Card>
      <Card><Table rows={data.results} noDetails columns={[{ key: "name", label: "Plan", render: (p: any) => <span className="font-medium">{p.name}</span> }, { key: "price", label: "Price", render: (p: any) => kes(p.price) },
        { key: "minutes", label: "Validity", render: (p: any) => validity(p.minutes) }, { key: "loc", label: "Sold at", render: (p: any) => p.locations.map((l: any) => l.name).join(", ") || "—" },
        { key: "device_pass", label: "TV plan", render: (p: any) => <label className="flex items-center gap-2"><input type="checkbox" disabled={!manage} checked={p.device_pass} onChange={(e) => setTv(p, e.target.checked)} aria-label={`TV plan ${p.name}`} />{p.device_pass ? <Badge tone="blue">Selected</Badge> : <span className="text-xs text-slate-400">Not selected</span>}</label> },
        { key: "combo", label: "TV + phone combo", render: (p: any) => p.tv_combo ? <Badge tone="violet">Yes</Badge> : <span className="text-xs text-slate-400">Set in Hotspot plans</span> }]} /></Card>
      <p className="text-xs text-slate-500"><Tv className="mr-1 inline h-3.5 w-3.5" />Venues must allow device passes (Hotspot → Locations) for the TV option to show.</p>
    </div>
  );
}

/* ================================================================================= social media bundles */
export function SocialBundles() {
  const toast = useToast();
  const { can } = useAuth();
  const manage = can("hotspot.manage");
  const { data, error, reload } = useApi<any>("/catalog/plans/social/");
  const [apps, setApps] = useState<string[] | null>(null);
  const [pk, setPk] = useState<number[] | null>(null);
  const chosen = apps ?? data?.chosen ?? [];
  const picked = pk ?? (data?.packages || []).filter((p: any) => p.social_apps?.length).map((p: any) => p.id);
  const dirty = apps !== null || pk !== null;
  const save = async () => { try { await post("/catalog/plans/social/", { apps: chosen, packages: picked }); setApps(null); setPk(null); reload(); toast("Saved. Paste the router commands below on each venue router.", "success"); } catch (e) { toast(err(e), "error"); } };
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  return (
    <div className="space-y-5" data-testid="social-bundles">
      <PageHeader title="Social media bundles" subtitle="Turn a data package into a social bundle: when the data runs out the customer isn't cut off — the apps you tick keep working until the package time ends." />
      <Alert tone="info">The package time doesn't change: a 1-hour package still ends after 1 hour. Only the data cut-off changes. Start with one venue and a cheap package: buy it, use up the data, and check the apps.</Alert>
      <Card title="1. Apps that stay open after the data is finished" subtitle="The same apps apply to every bundle below.">
        <div className="flex flex-wrap gap-2">{data.apps.map((a: string) => (
          <label key={a} className={clsx("flex items-center gap-2 rounded-xl border px-3 py-2 text-sm", chosen.includes(a) ? "border-electric-500 bg-electric-500/5" : "border-slate-200 dark:border-white/10")}>
            <input type="checkbox" disabled={!manage} checked={chosen.includes(a)} onChange={(e) => setApps(e.target.checked ? [...chosen, a] : chosen.filter((x: string) => x !== a))} />{APPS[a] || a}</label>))}</div>
      </Card>
      <Card title="2. Data packages that become social bundles" subtitle="Only hotspot packages with a data limit are listed. It applies to purchases made after you save.">
        <Table rows={data.packages} noDetails empty="No hotspot packages with a data limit yet. Give a package a data limit in Hotspot plans first." columns={[
          { key: "x", label: "Bundle", render: (p: any) => <input type="checkbox" disabled={!manage} aria-label={`Social bundle ${p.name}`} checked={picked.includes(p.id)} onChange={(e) => setPk(e.target.checked ? [...picked, p.id] : picked.filter((x: number) => x !== p.id))} /> },
          { key: "name", label: "Package" }, { key: "price", label: "Price", render: (p: any) => kes(p.price) }, { key: "minutes", label: "Validity", render: (p: any) => validity(p.minutes) },
          { key: "data_cap_mb", label: "Data", render: (p: any) => `${p.data_cap_mb} MB` },
          { key: "s", label: "Status", render: (p: any) => p.social_apps?.length ? <Badge tone="green">Social bundle</Badge> : <Badge tone="slate">Normal</Badge> }]} />
        {manage && <div className="mt-4 flex gap-2"><Button onClick={save} disabled={!dirty} data-testid="social-save">Save</Button>{dirty && <Button variant="ghost" onClick={() => { setApps(null); setPk(null); }}>Undo changes</Button>}</div>}
      </Card>
      <Card title="Router commands" action={<Button size="sm" variant="outline" onClick={() => { navigator.clipboard.writeText(data.script || ""); toast("Copied"); }}><Copy className="h-3.5 w-3.5" />Copy</Button>}>
        <pre className="max-h-80 overflow-auto rounded-xl bg-slate-900 p-3 text-xs text-slate-100">{data.script}</pre></Card>
    </div>
  );
}
