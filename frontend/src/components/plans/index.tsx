"use client";
/**
 * Packages/Plans — laid out like Fast Hotspot, section by section: Hotspot Plans, PPPOE Plans, Static IP Plans,
 * Bandwidth Plans, Advanced Bandwidth, Quality of Service, Hotspot Trials, FUP, Schedule Plans, TV Plans,
 * Social Media Bundles, App Only Packages.
 */
import clsx from "clsx";
import { ArrowDown, ArrowUp, Copy, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { confirmAction } from "@/components/Dialogs";
import { Alert, Badge, Button, ErrorState, Field, Input, Loading, Modal, Select, useToast } from "@/components/ui";
import { api, del, patch, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt } from "@/lib/format";
import { useApi, useUnsavedEdits } from "@/lib/hooks";

type Kind = "hotspot" | "pppoe" | "static";
const err = (e: any) => e?.message || "Something went wrong";
const kes = (v: any) => `KES ${Number(v || 0).toLocaleString("en-KE", { maximumFractionDigits: 2 })}`;
const ALL_APPS: [string, string][] = [["whatsapp", "WhatsApp"], ["facebook", "Facebook"], ["instagram", "Instagram"], ["tiktok", "TikTok"], ["youtube", "YouTube"], ["x", "X (Twitter)"], ["telegram", "Telegram"], ["snapchat", "Snapchat"], ["netflix", "Netflix"]];
const SOCIAL_APPS: [string, string][] = [["whatsapp", "WhatsApp"], ["facebook", "Facebook & Messenger"], ["instagram", "Instagram"], ["tiktok", "TikTok"], ["youtube", "YouTube"], ["x", "X (Twitter)"], ["telegram", "Telegram"]];
const VALIDITY_UNITS: [string, number][] = [["Mins", 1], ["Hrs", 60], ["Days", 1440], ["Months", 43200]];

const ONE: Record<string, string> = { Mins: "Min", Hrs: "Hr", Days: "Day", Months: "Month" };
export function validity(min: number) {
  if (!min) return "—";
  for (const [l, m] of [...VALIDITY_UNITS].reverse()) if (min % m === 0) return `${min / m} ${min / m === 1 ? ONE[l] : l}`;
  return `${min} Mins`;
}
function split(min: number, units: [string, number][]): [number | "", number] {
  if (!min) return ["", units[0][1]];
  for (const [, m] of [...units].reverse()) if (min % m === 0) return [min / m, m];
  return [min, 1];
}

/* ------------------------------------------------------------------------------------------ layout bits */
function Box({ title, right, children, className }: { title?: React.ReactNode; right?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <section className={clsx("card overflow-hidden", className)}>
      {title !== undefined && <header className="flex flex-wrap items-center gap-2 border-b border-slate-200 bg-electric-500 px-5 py-3 text-white dark:border-white/10">
        <h2 className="text-base font-semibold">{title}</h2><div className="ml-auto flex flex-wrap gap-2">{right}</div></header>}
      <div className="p-5">{children}</div>
    </section>
  );
}
function Row({ label, children, help, required }: { label: string; children: React.ReactNode; help?: React.ReactNode; required?: boolean }) {
  return (
    <div className="grid gap-1 border-b border-slate-100 py-3 last:border-0 sm:grid-cols-[14rem_1fr] sm:items-start sm:gap-4 dark:border-white/5">
      <div className="pt-2 text-sm font-semibold text-slate-700 dark:text-slate-200">{label}{required && <span className="text-red-500"> *</span>}</div>
      <div>{children}{help && <p className="mt-1 text-xs text-slate-500">{help}</p>}</div>
    </div>
  );
}
function Radios({ name, value, options, onChange }: { name: string; value: any; options: [any, string][]; onChange: (v: any) => void }) {
  return <div className="flex flex-wrap gap-4 pt-2" role="radiogroup" aria-label={name}>{options.map(([v, l]) => (
    <label key={String(v)} className="flex items-center gap-1.5 text-sm"><input type="radio" name={name} checked={value === v} onChange={() => onChange(v)} />{l}</label>))}</div>;
}
function Th({ children }: { children?: React.ReactNode }) { return <th className="whitespace-nowrap border-b px-2 py-2 text-left text-[11px] font-bold uppercase tracking-wide text-slate-500 dark:border-white/10">{children}</th>; }
function Td({ children, className }: { children?: React.ReactNode; className?: string }) { return <td className={clsx("border-b border-slate-100 px-2 py-2 align-top text-sm dark:border-white/5", className)}>{children}</td>; }
function Switch({ on, onChange, label, disabled }: { on: boolean; onChange: () => void; label: string; disabled?: boolean }) {
  return <button type="button" role="switch" aria-checked={on} aria-label={label} title={label} disabled={disabled} onClick={onChange}
    className={clsx("relative inline-flex h-5 w-9 items-center rounded-full transition disabled:opacity-50", on ? "bg-electric-500" : "bg-slate-300 dark:bg-white/20")}>
    <span className={clsx("inline-block h-4 w-4 transform rounded-full bg-white shadow transition", on ? "translate-x-4" : "translate-x-0.5")} /></button>;
}
function useTable<T>(rows: T[], text: (r: T) => string, initial = 10) {
  const [q, setQ] = useState("");
  const [size, setSize] = useState(initial);
  const [page, setPage] = useState(1);
  const shown = rows.filter((r) => !q || text(r).toLowerCase().includes(q.toLowerCase()));
  const pages = size ? Math.max(1, Math.ceil(shown.length / size)) : 1;
  const cur = Math.min(page, pages);
  const slice = size ? shown.slice((cur - 1) * size, cur * size) : shown;
  const controls = (sizes: number[] = [10, 20, 50]) => (
    <div className="mb-3 flex flex-wrap items-center gap-3 text-sm">
      <div className="flex items-center gap-2"><span>Show</span><select className="input !w-auto !py-1" aria-label="Rows per page" value={size} onChange={(e) => { setSize(Number(e.target.value)); setPage(1); }}>
        {sizes.map((n) => <option key={n} value={n}>{n}</option>)}<option value={0}>All</option></select><span>entries</span></div>
      <div className="ml-auto flex items-center gap-2"><span>Search</span><Input aria-label="Search" className="!w-56 !py-1" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} /></div>
    </div>);
  const pager = pages > 1 ? (
    <div className="mt-3 flex items-center justify-end gap-1 text-sm">
      <button className="rounded px-2 py-1 hover:bg-slate-100 disabled:opacity-40 dark:hover:bg-white/10" disabled={cur === 1} onClick={() => setPage(cur - 1)}>«</button>
      {Array.from({ length: pages }, (_, i) => i + 1).map((n) => <button key={n} onClick={() => setPage(n)} className={clsx("rounded px-2.5 py-1", n === cur ? "bg-electric-500 text-white" : "hover:bg-slate-100 dark:hover:bg-white/10")}>{n}</button>)}
      <button className="rounded px-2 py-1 hover:bg-slate-100 disabled:opacity-40 dark:hover:bg-white/10" disabled={cur === pages} onClick={() => setPage(cur + 1)}>»</button>
    </div>) : null;
  return { slice, controls, pager, count: shown.length };
}
function routerOptions(r: any) { return (r?.results || []).map((x: any) => ({ value: String(x.id), label: x.name })); }
function Done({ onClick, label }: { onClick: () => void; label: string }) {
  return <div className="mt-4 flex items-center gap-2 text-sm"><Button type="submit">{label}</Button><span>Or</span><button type="button" className="link" onClick={onClick}>Cancel</button></div>;
}

/* ============================================================== Hotspot / PPPOE / Static IP plans */
const LIST_TITLE: Record<Kind, string> = { hotspot: "Hotspot Plans", pppoe: "PPPOE Plans", static: "Static IP Plans" };
const FORM_TITLE: Record<Kind, string> = { hotspot: "Service Plan", pppoe: "PPPoE Plan", static: "Static Plan" };

export function Plans({ kind }: { kind: Kind }) {
  const toast = useToast();
  const { can } = useAuth();
  const manage = can(kind === "hotspot" ? "hotspot.manage" : "catalog.manage");
  const { data, error, reload } = useApi<any>(`/catalog/plans/?kind=${kind}`, [kind]);
  const routers = useApi<any>("/network/router-choices/");
  const [form, setForm] = useState<any>(null);
  const [sel, setSel] = useState<number[]>([]);
  const [modal, setModal] = useState<"" | "sync" | "copy" | "help">("");
  const [reorder, setReorder] = useState(false);
  const rows: any[] = data?.results || [];
  const t = useTable(rows, (p) => `${p.name} ${p.router_name} ${p.bandwidth_profile_name}`);
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  if (form) return <PlanForm kind={kind} plan={form.id ? form : undefined} meta={data} routers={routers.data} onDone={(saved) => { setForm(null); if (saved) reload(); }} />;
  if (reorder) return <Reorder rows={rows} routers={routers.data} onDone={(saved) => { setReorder(false); if (saved) reload(); }} />;

  const syncAll = async () => {
    if (!(await confirmAction(`This will sync/send all ${kind === "hotspot" ? "hotspot" : kind === "pppoe" ? "PPPoE" : "static"} plans to all MikroTik routers.`))) return;
    try { const r = await post("/catalog/plans/bulk/sync/", { kind }); toast(`${r.plans} plans sent: ${r.routers_updated} router update(s)${r.routers_failed.length ? `; couldn't reach ${r.routers_failed.join(", ")}` : ""}. Routers on RADIUS read the speed at each login.`, r.routers_failed.length ? "error" : "success"); } catch (e) { toast(err(e), "error"); }
  };
  const remove = async (ids: number[]) => {
    if (!ids.length) return toast("Tick the plans to delete first.", "error");
    if (!(await confirmAction(`Delete ${ids.length} plan(s)? Plans that were already sold or have customers are disabled instead, so their records stay.`, { danger: true, okLabel: "Delete" }))) return;
    try { const r = await post("/catalog/plans/bulk/delete/", { kind, ids }); toast(`${r.deleted.length} deleted${r.hidden.length ? `, ${r.hidden.length} disabled (already sold)` : ""}`, "success"); setSel([]); reload(); } catch (e) { toast(err(e), "error"); }
  };
  const flip = async (p: any, field: string) => { try { await patch(`/catalog/plans/${p.id}/`, { [field]: !p[field] }); reload(); } catch (e) { toast(err(e), "error"); } };
  const allOnPage = t.slice.length > 0 && t.slice.every((p: any) => sel.includes(p.id));

  return (
    <div className="space-y-4" data-testid={`plans-${kind}`}>
      <CapacityStrip />
      <Box title={LIST_TITLE[kind]} right={<>
        <Button size="sm" variant="secondary" onClick={() => setModal("help")}>Watch Me</Button>
        {manage && <>
          <Button size="sm" variant="secondary" onClick={syncAll} data-testid="plans-sync">Sync All-Readd Plans</Button>
          <Button size="sm" variant="secondary" onClick={() => setModal("sync")}>Sync by Router</Button>
          {kind !== "static" && <Button size="sm" variant="secondary" onClick={() => setModal("copy")}>Copy Plans</Button>}
          <Button size="sm" variant="danger" onClick={() => remove(sel)} data-testid="plans-delete">Delete Selected</Button>
          {kind === "hotspot" && <Button size="sm" variant="secondary" onClick={() => setReorder(true)} data-testid="plans-reorder">Reorder</Button>}
        </>}</>}>
        <div className="mb-3 flex justify-end">{manage && <Button onClick={() => setForm({})} data-testid="plan-new">New Service Plan</Button>}</div>
        {t.controls()}
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead><tr>
              {manage && <Th><input type="checkbox" aria-label="Select all" checked={allOnPage} onChange={() => setSel(allOnPage ? sel.filter((id) => !t.slice.some((p: any) => p.id === id)) : Array.from(new Set([...sel, ...t.slice.map((p: any) => p.id)])))} /></Th>}
              <Th>Plan Name</Th>
              {kind === "hotspot" && <Th>Plan Type</Th>}
              <Th>Bandwidth Plans</Th>
              {kind !== "static" && <Th>Advanced Bandwidth</Th>}
              <Th>Plan Price</Th>
              {kind === "hotspot" && <><Th>Shared Users</Th><Th>Time Limit</Th><Th>Data Limit</Th></>}
              <Th>Plan Validity</Th>
              {kind === "pppoe" && <><Th>Active Pool</Th><Th>Expired IP Pool</Th></>}
              {kind === "static" && <Th>Pool</Th>}
              {kind !== "static" && <><Th>Status</Th><Th>Client Can Purchase</Th></>}
              {kind === "hotspot" && <><Th>Popular</Th><Th>Combo</Th></>}
              <Th>Routers</Th><Th>Manage</Th><Th>ID</Th>
            </tr></thead>
            <tbody>
              {t.slice.map((p: any) => (
                <tr key={p.id}>
                  {manage && <Td><input type="checkbox" aria-label={`Select ${p.name}`} checked={sel.includes(p.id)} onChange={() => setSel(sel.includes(p.id) ? sel.filter((x) => x !== p.id) : [...sel, p.id])} /></Td>}
                  <Td className="font-medium">{p.name}{p.happy_price && <span className="mt-0.5 block text-[11px] font-normal text-emerald-600" title="Happy hour">Happy hour KES {Number(p.happy_price)} · {p.happy_from?.slice(0, 5)}–{p.happy_until?.slice(0, 5)}</span>}</Td>
                  {kind === "hotspot" && <Td>{p.plan_type}</Td>}
                  <Td>{p.bandwidth_profile_name || `${p.download_mbps}/${p.upload_mbps} Mbps`}</Td>
                  {kind !== "static" && <Td>{p.shared_pool_name || "-"}</Td>}
                  <Td className="whitespace-nowrap">{kes(p.price)}</Td>
                  {kind === "hotspot" && <><Td>{p.devices}</Td><Td>{p.time_limit_minutes ? validity(p.time_limit_minutes) : "0 Hrs"}</Td>
                    <Td>{p.data_cap_mb ? (p.data_cap_mb % 1024 === 0 ? `${p.data_cap_mb / 1024} GB` : `${p.data_cap_mb} MB`) : "0 MB"}</Td></>}
                  <Td className="whitespace-nowrap">{validity(p.minutes)}</Td>
                  {kind === "pppoe" && <><Td>{p.active_pool || "N/A"}</Td><Td>{p.expired_pool || "N/A"}</Td></>}
                  {kind === "static" && <Td>{p.static_ip_range || "N/A"}</Td>}
                  {kind !== "static" && <><Td>{p.is_active ? "Enabled" : "Disabled"}</Td><Td>{p.self_purchase ? "Yes" : "No"}</Td></>}
                  {kind === "hotspot" && <><Td><Switch on={p.is_featured} disabled={!manage} label={`Popular ribbon on ${p.name}`} onChange={() => flip(p, "is_featured")} /></Td>
                    <Td><Switch on={p.tv_combo} disabled={!manage} label={`TV + phone combo on ${p.name}`} onChange={() => flip(p, "tv_combo")} /></Td></>}
                  <Td>{p.router_name || (p.locations || []).map((l: any) => l.router || l.name).filter(Boolean).join(", ") || (kind === "hotspot" ? <span className="text-amber-600">Not on sale — choose a router</span> : "All")}</Td>
                  <Td><div className="flex gap-1">{manage && <><Button size="sm" onClick={() => setForm(p)}>Edit</Button>
                    <Button size="sm" variant="danger" aria-label={`Delete ${p.name}`} onClick={() => remove([p.id])}><Trash2 className="h-3.5 w-3.5" /></Button></>}</div></Td>
                  <Td className="text-slate-500">{p.id}</Td>
                </tr>))}
              {!t.slice.length && <tr><Td className="py-6 text-center text-slate-500">No data available in table</Td></tr>}
            </tbody>
          </table>
        </div>
        {t.pager}
      </Box>
      {modal === "sync" && <SyncModal kind={kind} routers={routers.data} onClose={() => setModal("")} />}
      {modal === "copy" && <CopyModal kind={kind} routers={routers.data} onClose={(done) => { setModal(""); if (done) reload(); }} />}
      {modal === "help" && <Modal open onClose={() => setModal("")} title={`How to create ${LIST_TITLE[kind]}`}>
        <ol className="list-decimal space-y-2 pl-5 text-sm">
          <li>Create the speed first in <b>Bandwidth Plans</b> (e.g. 5MBPS).</li>
          <li>Click <b>New Service Plan</b>, give it a name, pick the bandwidth, price, validity and the router.</li>
          {kind === "hotspot" && <li>Unlimited plans run for the whole validity. Limited plans stop at the time limit, the data limit or both.</li>}
          {kind === "pppoe" && <li>Choose the router's Active IP Pool; the Expired IP Pool is optional.</li>}
          <li>Save. NetPilot puts the plan on the router; use <b>Sync All-Readd Plans</b> if a router was offline.</li>
        </ol></Modal>}
    </div>
  );
}

function SyncModal({ kind, routers, onClose }: { kind: Kind; routers: any; onClose: () => void }) {
  const toast = useToast();
  const [r, setR] = useState("");
  return (
    <Modal open onClose={onClose} title="Select Router to Sync">
      <div className="space-y-4"><label className="block text-sm font-semibold">Router<Select className="mt-1" value={r} onChange={(e) => setR(e.target.value)} placeholder="Select Router" options={routerOptions(routers)} /></label>
        <div className="flex justify-end"><Button disabled={!r} onClick={async () => { try { const x = await post("/catalog/plans/bulk/sync/", { kind, router: r }); toast(`${x.plans} plan(s) synced${x.routers_failed.length ? `; couldn't reach ${x.routers_failed.join(", ")}` : ""}`, x.routers_failed.length ? "error" : "success"); onClose(); } catch (e) { toast(err(e), "error"); } }}>Sync Now</Button></div></div>
    </Modal>
  );
}

function CopyModal({ kind, routers, onClose }: { kind: Kind; routers: any; onClose: (done: boolean) => void }) {
  const toast = useToast();
  const [s, setS] = useState(""), [t, setT] = useState("");
  return (
    <Modal open onClose={() => onClose(false)} title={`Copy ${kind === "hotspot" ? "Hotspot" : "PPPoE"} Plans Between Routers`}>
      <div className="space-y-4">
        <p className="text-sm text-slate-500">Copies all enabled {kind === "hotspot" ? "Hotspot" : "PPPoE"} plans from the source router to the target router. Plans whose name already exists on the target are skipped.</p>
        <label className="block text-sm font-semibold">Source Router<Select className="mt-1" value={s} onChange={(e) => setS(e.target.value)} placeholder="Select Source Router" options={routerOptions(routers)} /></label>
        <label className="block text-sm font-semibold">Target Router<Select className="mt-1" value={t} onChange={(e) => setT(e.target.value)} placeholder="Select Target Router" options={routerOptions(routers)} /></label>
        <div className="flex justify-end"><Button disabled={!s || !t} onClick={async () => { try { const r = await post("/catalog/plans/bulk/copy/", { kind, source: s, target: t }); toast(`${r.copied.length} copied${r.skipped.length ? `, ${r.skipped.length} skipped (already there)` : ""}`, "success"); onClose(true); } catch (e) { toast(err(e), "error"); } }}>Copy Plans</Button></div>
      </div>
    </Modal>
  );
}

function Reorder({ rows, routers, onDone }: { rows: any[]; routers: any; onDone: (saved: boolean) => void }) {
  const toast = useToast();
  const [router, setRouter] = useState("");
  const [order, setOrder] = useState<any[]>(rows);
  const rname = (routers?.results || []).find((r: any) => String(r.id) === router)?.name;
  const shown = router ? order.filter((p) => p.router === Number(router) || (p.locations || []).some((l: any) => l.router === rname)) : order;
  const move = (p: any, d: number) => { const i = order.indexOf(p); const j = i + d; if (j < 0 || j >= order.length) return; const o = [...order]; [o[i], o[j]] = [o[j], o[i]]; setOrder(o); };
  const arrange = (how: string) => setOrder([...order].sort((a, b) => how === "high" ? b.price - a.price : how === "low" ? a.price - b.price : a.name.localeCompare(b.name)));
  return (
    <Box title="Hotspot Plans" right={<Button size="sm" variant="secondary" onClick={() => onDone(false)}>Done</Button>}>
      <Alert tone="info" className="mb-4">Move items to reorder. Click Save Order to keep the new order; the sign-in page shows plans in this order.</Alert>
      <div className="mb-4 flex flex-wrap items-center gap-3 text-sm">
        <label className="flex items-center gap-2">Router<Select value={router} onChange={(e) => setRouter(e.target.value)} placeholder="All Routers" options={routerOptions(routers)} /></label>
        <span className="text-slate-500">Arrange by</span>
        <Button size="sm" variant="outline" onClick={() => arrange("high")}>Price: High to Low</Button>
        <Button size="sm" variant="outline" onClick={() => arrange("low")}>Price: Low to High</Button>
        <Button size="sm" variant="outline" onClick={() => arrange("name")}>Name: A to Z</Button>
      </div>
      <p className="mb-2 text-xs text-slate-500">Arranging only previews the new order. Click Save Order to keep it.</p>
      <ul className="space-y-2" data-testid="reorder-list">{shown.map((p) => (
        <li key={p.id} className="flex items-center gap-3 rounded-xl border border-slate-200 px-3 py-2 dark:border-white/10">
          <div className="flex flex-col"><button aria-label={`Move ${p.name} up`} onClick={() => move(p, -1)} className="rounded p-0.5 hover:bg-slate-100 dark:hover:bg-white/10"><ArrowUp className="h-4 w-4" /></button>
            <button aria-label={`Move ${p.name} down`} onClick={() => move(p, 1)} className="rounded p-0.5 hover:bg-slate-100 dark:hover:bg-white/10"><ArrowDown className="h-4 w-4" /></button></div>
          <div className="flex-1"><p className="font-medium">{p.name} <span className="text-slate-400">(#{p.id})</span></p><p className="text-xs text-slate-500">{p.router_name || (p.locations || []).map((l: any) => l.router).join(", ")} {kes(p.price)}</p><p className="text-xs text-slate-500">{p.plan_type}</p></div>
        </li>))}</ul>
      <div className="mt-4 flex gap-2"><Button onClick={async () => { try { await post("/catalog/plans/bulk/reorder/", { kind: "hotspot", ids: order.map((p) => p.id) }); toast("Order saved", "success"); onDone(true); } catch (e) { toast(err(e), "error"); } }} data-testid="reorder-save">Save Order</Button>
        <Button variant="ghost" onClick={() => onDone(false)}>Cancel</Button></div>
    </Box>
  );
}

function PlanForm({ kind, plan, meta, routers, onDone }: { kind: Kind; plan?: any; meta: any; routers: any; onDone: (saved: boolean) => void }) {
  const toast = useToast();
  const [vNum, vUnit] = split(plan?.minutes || 0, VALIDITY_UNITS);
  const [tNum, tUnit] = split(plan?.time_limit_minutes || 0, [["Mins", 1], ["Hrs", 60]]);
  const dataMb = plan?.data_cap_mb || 0;
  // Hotspot plans are sold at a router's Wi-Fi venue: only routers that have one can be picked.
  const locs = useApi<any>(kind === "hotspot" ? "/hotspot/locations/?page_size=200" : null, [kind]);
  const hsRouterIds = new Set<string>((locs.data?.results || []).map((l: any) => String(l.router)).filter((x: string) => x && x !== "null"));
  const [f, setF] = useState<any>(() => ({
    is_active: plan ? plan.is_active : true, self_purchase: plan ? plan.self_purchase : true, is_featured: plan?.is_featured ?? false,
    popular_label: plan?.popular_label || "", tv_combo: plan?.tv_combo ?? false, radius_plan: plan ? plan.radius_plan : true, name: plan?.name || "",
    plan_type: plan?.plan_type || "Unlimited", limit_type: plan?.limit_type || "time", time_num: tNum, time_unit: plan?.time_limit_minutes ? tUnit : 60,
    data_num: dataMb ? (dataMb % 1024 === 0 ? dataMb / 1024 : dataMb) : "", data_unit: dataMb && dataMb % 1024 === 0 ? "GBs" : "MBs",
    bandwidth_profile: plan?.bandwidth_profile ? String(plan.bandwidth_profile) : "", download_mbps: plan?.download_mbps ?? "", upload_mbps: plan?.upload_mbps ?? "",
    adv: !!plan?.shared_pool, shared_pool: plan?.shared_pool ? String(plan.shared_pool) : "", priority: plan?.priority && plan.priority !== 8 ? String(plan.priority) : "",
    price: plan?.price ?? "", devices: plan?.devices ?? 1, v_num: vNum, v_unit: vUnit, router: plan?.router ? String(plan.router) : "",
    active_pool: plan?.active_pool || "", expired_pool: plan?.expired_pool || "", static_ip_range: plan?.static_ip_range || "",
    happy_on: !!plan?.happy_price, happy_price: plan?.happy_price ?? "", happy_from: plan?.happy_from?.slice(0, 5) || "14:00",
    happy_until: plan?.happy_until?.slice(0, 5) || "17:00", happy_days: plan?.happy_days || "",
  }));
  const [preview, setPreview] = useState(false);
  const set = (k: string, v: any) => setF((o: any) => ({ ...o, [k]: v }));
  const pools = useApi<any>(kind !== "hotspot" && f.router ? `/catalog/plans/router-pools/?router=${f.router}` : null, [f.router]);
  const [busy, setBusy] = useState(false);
  const poolOpts = (cur: string) => { const names: string[] = pools.data?.pools || []; return Array.from(new Set([...(cur ? [cur] : []), ...names])).map((n) => ({ value: n, label: n })); };
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!f.bandwidth_profile && !(f.download_mbps && f.upload_mbps)) return toast("Select Bandwidth (or type a custom speed).", "error");
    // Speed check: only a warning, nothing is blocked or changed.
    const speed = f.bandwidth_profile ? (meta.bandwidth_profiles || []).find((b: any) => String(b.id) === String(f.bandwidth_profile))?.download_mbps : f.download_mbps;
    try {
      const c = await api<any>(`/catalog/plans/capacity/?speed=${encodeURIComponent(speed || 0)}`);
      if (c.warning && !(await confirmAction(`${c.warning} Save the plan anyway?`, { okLabel: "Save anyway" }))) return;
    } catch { /* the check never stops a save */ }
    setBusy(true);
    const limited = kind === "hotspot" && f.plan_type === "Limited";
    const body: any = { kind, name: f.name, price: f.price, minutes: Number(f.v_num) * f.v_unit, is_active: f.is_active, self_purchase: f.self_purchase,
      bandwidth_profile: f.bandwidth_profile || null, router: f.router || null, priority: f.priority || 8, shared_pool: f.adv && f.shared_pool ? f.shared_pool : null };
    if (!f.bandwidth_profile) Object.assign(body, { download_mbps: f.download_mbps, upload_mbps: f.upload_mbps });
    if (kind !== "static") body.radius_plan = f.radius_plan;
    if (kind === "hotspot") Object.assign(body, f.happy_on
      ? { happy_price: f.happy_price, happy_from: f.happy_from, happy_until: f.happy_until, happy_days: f.happy_days }
      : { happy_price: "", happy_from: "", happy_until: "", happy_days: "" });
    if (kind === "hotspot") Object.assign(body, {
      is_featured: f.is_featured, popular_label: f.popular_label, tv_combo: f.tv_combo, devices: f.devices,
      limit_type: limited ? f.limit_type : "",
      time_limit_minutes: limited && f.limit_type !== "data" ? Number(f.time_num) * f.time_unit : null,
      data_cap_mb: limited && f.limit_type !== "time" ? Number(f.data_num) * (f.data_unit === "GBs" ? 1024 : 1) : "" });
    if (kind === "pppoe") Object.assign(body, { active_pool: f.active_pool, expired_pool: f.expired_pool });
    if (kind === "static") body.static_ip_range = f.static_ip_range;
    try {
      const r = plan ? await api<any>(`/catalog/plans/${plan.id}/`, { method: "PATCH", json: body }) : await post("/catalog/plans/", body);
      const fail = r.pushed?.routers_failed?.length;
      toast(fail ? `Saved; couldn't reach ${r.pushed.routers_failed.join(", ")} yet — use Sync later` : "Saved", fail ? "error" : "success"); onDone(true);
    } catch (x) { toast(err(x), "error"); }
    setBusy(false);
  };
  const bwOpts = (meta.bandwidth_profiles || []).map((b: any) => ({ value: String(b.id), label: b.name }));
  return (
    <Box title={`${plan ? "Edit" : "Add"} ${FORM_TITLE[kind]}`} right={<Button size="sm" variant="secondary" onClick={() => onDone(false)}>Back</Button>}>
      <form onSubmit={save} data-no-edit-pause data-testid="plan-form" className="max-w-4xl">
        <Row label="Status"><Radios name="Status" value={f.is_active} options={[[true, "Enable"], [false, "Disable"]]} onChange={(v) => set("is_active", v)} /></Row>
        <Row label="Client Can Purchase"><Radios name="Client Can Purchase" value={f.self_purchase} options={[[true, "Yes"], [false, "No"]]} onChange={(v) => set("self_purchase", v)} /></Row>
        {kind === "hotspot" && <>
          <Row label="Popular Package" help="Draws a ribbon on this package in the captive portal so customers see which one you recommend."><Radios name="Popular Package" value={f.is_featured} options={[[true, "Yes"], [false, "No"]]} onChange={(v) => set("is_featured", v)} /></Row>
          {f.is_featured && <Row label="Ribbon Text" help={'Leave blank to use "Most Popular".'}><Input aria-label="Ribbon Text" maxLength={30} placeholder="Most Popular" value={f.popular_label} onChange={(e) => set("popular_label", e.target.value)} /></Row>}
          <Row label="TV + Phone Combo" help="Lets the buyer add their TV to this package on the login page. One payment connects the phone and the TV, and both expire at the same time. The TV is optional, so a buyer without one simply skips it."><Radios name="TV + Phone Combo" value={f.tv_combo} options={[[true, "Yes"], [false, "No"]]} onChange={(v) => set("tv_combo", v)} /></Row>
        </>}
        {kind !== "static" && <Row label="Radius" help="On: logins are checked by the RADIUS server on routers set up for RADIUS. Off: the router's own users (needs the router's API login)."><label className="flex items-center gap-2 pt-2 text-sm"><input type="checkbox" checked={f.radius_plan} onChange={(e) => set("radius_plan", e.target.checked)} />Radius Plan</label></Row>}
        <Row label="Plan Name"><Input aria-label="Plan Name" required value={f.name} onChange={(e) => set("name", e.target.value)} /></Row>
        {kind === "hotspot" && <>
          <Row label="Plan Type"><Radios name="Plan Type" value={f.plan_type} options={[["Unlimited", "Unlimited"], ["Limited", "Limited"]]} onChange={(v) => set("plan_type", v)} /></Row>
          {f.plan_type === "Limited" && <>
            <Row label="Limit Type"><Radios name="Limit Type" value={f.limit_type} options={[["time", "Time Limit"], ["data", "Data Limit"], ["both", "Both Limit"]]} onChange={(v) => set("limit_type", v)} /></Row>
            {f.limit_type !== "data" && <Row label="Time Limit"><div className="flex gap-2"><Input aria-label="Time Limit" required type="number" min={1} value={f.time_num} onChange={(e) => set("time_num", e.target.value)} />
              <Select aria-label="Time unit" className="!w-28" value={String(f.time_unit)} onChange={(e) => set("time_unit", Number(e.target.value))} options={[{ value: "60", label: "Hrs" }, { value: "1", label: "Mins" }]} /></div></Row>}
            {f.limit_type !== "time" && <Row label="Data Limit"><div className="flex gap-2"><Input aria-label="Data Limit" required type="number" min={1} value={f.data_num} onChange={(e) => set("data_num", e.target.value)} />
              <Select aria-label="Data unit" className="!w-28" value={f.data_unit} onChange={(e) => set("data_unit", e.target.value)} options={["MBs", "GBs"]} /></div></Row>}
          </>}
        </>}
        <Row label="Bandwidth Name" help={!bwOpts.length ? "No bandwidth plans yet: create one in Bandwidth Plans, or type a custom speed below." : undefined}>
          <Select aria-label="Bandwidth Name" value={f.bandwidth_profile} onChange={(e) => set("bandwidth_profile", e.target.value)} placeholder="Select Bandwidth..." options={bwOpts} />
          {!f.bandwidth_profile && <div className="mt-2 flex items-center gap-2 text-sm"><span className="text-slate-500">or custom</span>
            <Input aria-label="Custom download Mbps" className="!w-28" type="number" min={0.1} step="any" placeholder="Down" value={f.download_mbps} onChange={(e) => set("download_mbps", e.target.value)} />/
            <Input aria-label="Custom upload Mbps" className="!w-28" type="number" min={0.1} step="any" placeholder="Up" value={f.upload_mbps} onChange={(e) => set("upload_mbps", e.target.value)} /> Mbps</div>}
        </Row>
        {kind !== "static" && <>
          <Row label="Advanced Bandwidth" help="Makes this plan share a pool equally (PCQ). Customers still keep the Bandwidth above as their speed ceiling. Recommended only for routers with many simultaneous users.">
            <label className="flex items-center gap-2 pt-2 text-sm"><input type="checkbox" checked={f.adv} onChange={(e) => set("adv", e.target.checked)} />Enable Advanced Bandwidth (PCQ fair sharing)</label>
            {f.adv && <Select aria-label="Advanced Bandwidth pool" className="mt-2" value={f.shared_pool} onChange={(e) => set("shared_pool", e.target.value)} placeholder="None (normal bandwidth only)" options={(meta.shared_pools || []).map((s: any) => ({ value: String(s.id), label: s.name }))} />}
          </Row>
          <Row label="Priority" help={meta.settings?.priority_tiers ? "Lower number = higher priority. Higher-priority packages are served first when the router is congested." : "Priority tiers are disabled in Quality of Service."}>
            <Select aria-label="Priority" value={f.priority} onChange={(e) => set("priority", e.target.value)} placeholder="Default (no priority)" options={[1, 2, 3, 4, 5, 6, 7, 8].map((n) => ({ value: String(n), label: n === 1 ? "1 (highest)" : n === 8 ? "8 (lowest)" : String(n) }))} />
          </Row>
        </>}
        <Row label="Plan Price"><div className="flex items-center"><span className="rounded-l-xl border border-r-0 border-slate-300 bg-slate-50 px-3 py-2.5 text-sm dark:border-white/15 dark:bg-white/5">KES</span>
          <Input aria-label="Plan Price" className="!rounded-l-none" required type="number" min={1} step="any" value={f.price} onChange={(e) => set("price", e.target.value)} /></div></Row>
        {kind === "hotspot" && <Row label="Shared Users" help="Set to 1 If you want 1 device per purchase."><Input aria-label="Shared Users" type="number" min={1} max={50} value={f.devices} onChange={(e) => set("devices", e.target.value)} /></Row>}
        <Row label="Plan Validity"><div className="flex gap-2"><Input aria-label="Plan Validity" required type="number" min={1} value={f.v_num} onChange={(e) => set("v_num", e.target.value)} />
          <Select aria-label="Validity unit" className="!w-32" value={String(f.v_unit)} onChange={(e) => set("v_unit", Number(e.target.value))} options={VALIDITY_UNITS.map(([l, m]) => ({ value: String(m), label: l }))} /></div></Row>
        <Row label="Router Name" help={kind === "hotspot" ? "The plan is sold at this router's hotspot venue." : "The router this plan is on. Leave empty for every router."}>
          <Select aria-label="Router Name" value={f.router} onChange={(e) => set("router", e.target.value)} placeholder="Select Routers"
            options={kind === "hotspot" ? routerOptions(routers).filter((o: any) => hsRouterIds.has(o.value) || o.value === String(f.router || "")) : routerOptions(routers)} />
          {kind === "hotspot" && locs.data && !hsRouterIds.size && <p className="mt-1 text-xs text-amber-600">No router has a Wi-Fi venue yet. Add one in Hotspot → Locations first.</p>}</Row>
        {kind === "pppoe" && <>
          <Row label="Active IP Pool" help={pools.data?.note ? `Couldn't read the router's pools (${pools.data.note}); type the pool name.` : undefined}>
            {pools.data?.pools?.length ? <Select aria-label="Active IP Pool" value={f.active_pool} onChange={(e) => set("active_pool", e.target.value)} placeholder="Select Pool" options={poolOpts(f.active_pool)} />
              : <Input aria-label="Active IP Pool" placeholder={f.router ? "Select Pool" : "Choose the router first"} value={f.active_pool} onChange={(e) => set("active_pool", e.target.value)} />}</Row>
          <Row label="Expired IP Pool" help="Optional. A pool for customers whose plan has expired, so they can be shown an expiry / payment page. NetPilot still disconnects expired customers; the pool is used by the router's expiry-page rules if you set them up.">
            {pools.data?.pools?.length ? <Select aria-label="Expired IP Pool" value={f.expired_pool} onChange={(e) => set("expired_pool", e.target.value)} placeholder="Select Expired Pool" options={poolOpts(f.expired_pool)} />
              : <Input aria-label="Expired IP Pool" placeholder="Select Expired Pool" value={f.expired_pool} onChange={(e) => set("expired_pool", e.target.value)} />}</Row>
        </>}
        {kind === "static" && <Row label="Static IP Range" help="Choose an IP pool for your static users. Create the pool on the router (IP → Pool) using the range you already use for your static customers.">
          {pools.data?.pools?.length ? <Select aria-label="Static IP Range" required value={f.static_ip_range} onChange={(e) => set("static_ip_range", e.target.value)} placeholder="Select Ip Range" options={poolOpts(f.static_ip_range)} />
            : <Input aria-label="Static IP Range" required placeholder={f.router ? "Select Ip Range" : "Choose the router first"} value={f.static_ip_range} onChange={(e) => set("static_ip_range", e.target.value)} />}</Row>}
        {kind === "hotspot" && <Row label="Happy Hour" help="A lower price at quiet times. Only people who buy inside these hours pay it; plans already running are never changed. Off until you tick it.">
          <label className="flex items-center gap-2 pt-2 text-sm"><input type="checkbox" checked={f.happy_on} onChange={(e) => set("happy_on", e.target.checked)} data-testid="happy-on" />Offer a happy-hour price</label>
          {f.happy_on && <div className="mt-2 space-y-2">
            <div className="flex flex-wrap items-center gap-2 text-sm"><span>KES</span><Input aria-label="Happy hour price" type="number" min={1} className="!w-28" value={f.happy_price} onChange={(e) => set("happy_price", e.target.value)} />
              <span>from</span><Input aria-label="Happy hour from" type="time" className="!w-32" value={f.happy_from} onChange={(e) => set("happy_from", e.target.value)} />
              <span>to</span><Input aria-label="Happy hour until" type="time" className="!w-32" value={f.happy_until} onChange={(e) => set("happy_until", e.target.value)} /></div>
            <div className="flex gap-0.5">{DAYS.map(([k, l]) => { const on = f.happy_days.includes(k); return <button key={k} type="button" aria-pressed={on} onClick={() => set("happy_days", on ? f.happy_days.replace(k, "") : f.happy_days + k)}
              className={clsx("w-8 rounded py-1 text-center text-xs", on ? "bg-electric-500 text-white" : "bg-slate-100 dark:bg-white/10")}>{l}</button>; })}<span className="ml-2 self-center text-xs text-slate-500">{f.happy_days ? "" : "Every day"}</span></div>
          </div>}</Row>}
        <div className="mt-4 flex items-center gap-2 text-sm"><Button type="submit" loading={busy} data-testid="plan-save">Save Changes</Button>
          {kind === "hotspot" && <Button type="button" variant="outline" onClick={() => setPreview(true)} data-testid="plan-preview">See it as a customer</Button>}
          <span>Or</span><button type="button" className="link" onClick={() => onDone(false)}>Cancel</button></div>
        {preview && <Modal open onClose={() => setPreview(false)} title="What customers see on the Wi-Fi page"><CustomerCard f={f} minutes={Number(f.v_num) * f.v_unit} /></Modal>}
      </form>
    </Box>
  );
}

/* ========================================================================================= Bandwidth Plans */
export function BandwidthPlans() {
  const toast = useToast();
  const { can } = useAuth();
  const manage = can("catalog.manage");
  const { data, error, reload } = useApi<any>("/catalog/plans/bandwidth/");
  const [edit, setEdit] = useState<any>(null);
  const rows: any[] = data?.results || [];
  const t = useTable(rows, (b) => b.name);
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  if (edit) return <BandwidthForm b={edit} onDone={(s) => { setEdit(null); if (s) reload(); }} />;
  const remove = async (b: any) => { if (!(await confirmAction(`Delete the bandwidth "${b.name}"?`, { danger: true }))) return; try { await del(`/catalog/plans/bandwidth/${b.id}/`); reload(); } catch (e) { toast(err(e), "error"); } };
  const v = (x: any) => (x ? `${x} Mbps` : "Mbps");
  return (
    <Box title="Bandwidth Plans">
      <div className="mb-3 flex justify-end">{manage && <Button onClick={() => setEdit({ burst: false })} data-testid="bandwidth-new">New Bandwidth</Button>}</div>
      {t.controls([10, 20, 50, 100])}
      <div className="overflow-x-auto" data-testid="bandwidth-plans"><table className="w-full"><thead><tr><Th>Bandwidth Name</Th><Th>Rate</Th><Th>Burst</Th><Th>Manage</Th></tr></thead>
        <tbody>{t.slice.map((b: any) => <tr key={b.id}><Td className="font-medium">{b.name}</Td><Td>{b.download_mbps} Mbps / {b.upload_mbps} Mbps</Td>
          <Td className="text-xs leading-5">Limit Up: {b.burst ? v(b.burst_upload_mbps) : "Mbps"}<br />Limit Down: {b.burst ? v(b.burst_download_mbps) : "Mbps"}<br />Threshold Up: {b.burst ? v(b.threshold_upload_mbps) : "Mbps"}<br />Threshold Down: {b.burst ? v(b.threshold_download_mbps) : "Mbps"}<br />Burst Time: {b.burst_seconds ? `${b.burst_seconds}s` : ""}<br />Priority: {b.priority || ""}</Td>
          <Td>{manage && <div className="flex gap-1"><Button size="sm" onClick={() => setEdit(b)}>Edit</Button><Button size="sm" variant="danger" aria-label={`Delete ${b.name}`} onClick={() => remove(b)}><Trash2 className="h-3.5 w-3.5" /></Button></div>}</Td></tr>)}
          {!t.slice.length && <tr><Td className="py-6 text-center text-slate-500">No data available in table</Td></tr>}</tbody></table></div>
      {t.pager}
    </Box>
  );
}

function BandwidthForm({ b, onDone }: { b: any; onDone: (saved: boolean) => void }) {
  const toast = useToast();
  const [f, setF] = useState<any>({ ...b });
  const set = (k: string, v: any) => setF((o: any) => ({ ...o, [k]: v }));
  const num = (k: string, label: string) => <Row label={label}><div className="flex items-center gap-2"><Input aria-label={label} type="number" min={0.1} step="any" value={f[k] ?? ""} onChange={(e) => set(k, e.target.value)} /><span className="text-sm text-slate-500">Mbps</span></div></Row>;
  return (
    <Box title={b.id ? "Edit Bandwidth" : "Add New Bandwidth"} right={<Button size="sm" variant="secondary" onClick={() => onDone(false)}>Back</Button>}>
      <form className="max-w-3xl" data-no-edit-pause data-testid="bandwidth-form" onSubmit={async (e) => { e.preventDefault(); try { const r = await post(b.id ? `/catalog/plans/bandwidth/${b.id}/` : "/catalog/plans/bandwidth/", f); toast(r.pushed?.plans ? `Saved; ${r.pushed.plans} plan(s) updated` : "Saved", "success"); onDone(true); } catch (x) { toast(err(x), "error"); } }}>
        <Row label="Bandwidth Name"><Input aria-label="Bandwidth Name" required value={f.name || ""} onChange={(e) => set("name", e.target.value)} /></Row>
        {num("download_mbps", "Rate Download")}{num("upload_mbps", "Rate Upload")}
        <Row label="Enable Burst? (At Your Own Risk)"><label className="flex items-center gap-2 pt-2 text-sm"><input type="checkbox" aria-label="Enable Burst" checked={!!f.burst} onChange={(e) => set("burst", e.target.checked)} /></label>
          <p className="mt-2 text-xs text-slate-500"><b>Disclaimer:</b> Misconfiguring burst settings can cause performance issues, customers getting unlimited internet or even hotspot/pppoe users not getting connected. If you are unsure, please consult an administrator before proceeding.</p></Row>
        {f.burst && <>{num("burst_upload_mbps", "Burst Limit Upload")}{num("burst_download_mbps", "Burst Limit Download")}
          {num("threshold_upload_mbps", "Burst Threshold Upload")}{num("threshold_download_mbps", "Burst Threshold Download")}
          <Row label="Burst Time"><Input aria-label="Burst Time" type="number" min={1} max={3600} value={f.burst_seconds ?? ""} onChange={(e) => set("burst_seconds", e.target.value)} /></Row>
          <Row label="Priority"><Input aria-label="Burst Priority" type="number" min={1} max={8} value={f.priority ?? ""} onChange={(e) => set("priority", e.target.value)} /></Row></>}
        <Done label="Submit" onClick={() => onDone(false)} />
      </form>
    </Box>
  );
}

/* ====================================================================================== Advanced Bandwidth */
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
  const rate = (k: number) => (k >= 1000 ? `${k / 1000}M` : `${k}k`);
  if (edit) return (
    <Box title={edit.id ? "Edit Advanced Bandwidth" : "Add Advanced Bandwidth"} right={<Button size="sm" variant="secondary" onClick={() => setEdit(null)}>Back</Button>}>
      <form className="max-w-3xl" data-no-edit-pause data-testid="pool-form" onSubmit={async (e) => { e.preventDefault(); try { await post(edit.id ? `/catalog/plans/pools/${edit.id}/` : "/catalog/plans/pools/", edit); setEdit(null); reload(); toast("Saved", "success"); } catch (x) { toast(err(x), "error"); } }}>
        <Alert tone="info" className="mb-3">The Shared Pool is the total pipe that the whole plan splits equally among active users. Each customer still keeps their normal plan speed (the Bandwidth) as their ceiling, so a user never goes above their plan speed; the pool only shares the total fairly when the plan is busy.</Alert>
        <Row label="Name"><Input aria-label="Name" required value={edit.name || ""} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></Row>
        <Row label="Shared Pool Download"><div className="flex gap-2"><Input aria-label="Shared Pool Download" required type="number" min={1} step="any" value={edit.download ?? ""} onChange={(e) => setEdit({ ...edit, download: e.target.value })} />
          <Select aria-label="Unit" className="!w-28" value={edit.unit} onChange={(e) => setEdit({ ...edit, unit: e.target.value })} options={["Mbps", "Kbps"]} /></div></Row>
        <Row label="Shared Pool Upload"><div className="flex gap-2"><Input aria-label="Shared Pool Upload" required type="number" min={1} step="any" value={edit.upload ?? ""} onChange={(e) => setEdit({ ...edit, upload: e.target.value })} /><span className="pt-2.5 text-sm text-slate-500">{edit.unit}</span></div></Row>
        <Done label="Submit" onClick={() => setEdit(null)} />
      </form>
    </Box>);
  return (
    <div className="space-y-4" data-testid="advanced-bandwidth">
      <Alert tone="warning"><b>Before you use this:</b> Advanced Bandwidth (PCQ) only helps on busy routers with many users online at the same time. If you are using a small router such as a hAP lite, RB951 or RB2011, leave this feature alone. Those routers serve few users, RouterOS already distributes their speeds well on its own, and turning PCQ on will only add CPU load for no real benefit. Use it only on routers that carry a large number of simultaneous users.</Alert>
      <Box title="How Advanced Bandwidth works">
        <div className="space-y-3 text-sm text-slate-600 dark:text-slate-300">
          <h3 className="font-semibold text-slate-800 dark:text-white">The problem with normal queues</h3>
          <p>With a normal Bandwidth, every customer who logs in gets their own simple queue on the router carrying their plan speed (for example 5 Mbps). That speed is a ceiling: the customer never goes above it.</p>
          <p>But MikroTik processes simple queues as an ordered list, from top to bottom. When your link is busy (you have sold more total speed than the uplink can carry, which every ISP does), the router satisfies the queues at the TOP of the list first, and the queues lower down only get whatever bandwidth is left over.</p>
          <p>The result is degradation by position: customers who connected first keep full speed, while a customer near the bottom (say the 200th to connect) can be left with almost nothing at peak hours, even though they pay for the same plan.</p>
          <h3 className="font-semibold text-slate-800 dark:text-white">How the shared pool (PCQ) fixes it</h3>
          <p>An Advanced Bandwidth pool groups all online users of a plan into ONE shared pipe and treats them as equal streams. The pool is divided equally among whoever is online right now, so position no longer matters: the 200th user gets exactly the same slice as the 1st. Each user still keeps their plan speed as a ceiling: at any moment a user gets whichever is smaller, their own ceiling or their fair slice of the pool.</p>
          <h3 className="font-semibold text-slate-800 dark:text-white">Example</h3>
          <p>plan speed (normal Bandwidth) = 5 Mbps per user, shared pool (Advanced Bandwidth) = 100 Mbps.</p>
          <table className="w-full"><thead><tr><Th>Users online on the plan</Th><Th>Fair share from pool (100 / N)</Th><Th>Per-user ceiling</Th><Th>What each user actually gets</Th></tr></thead>
            <tbody>{[[5, "20 Mbps", "5 Mbps (ceiling wins, pool has room)"], [15, "6.6 Mbps", "5 Mbps (ceiling still wins)"], [20, "5 Mbps", "5 Mbps (pool exactly full)"], [40, "2.5 Mbps", "2.5 Mbps (pool is the limit, split equally)"], [100, "1 Mbps", "1 Mbps (everyone drops equally)"]].map(([n, s, g]) => <tr key={String(n)}><Td>{n}</Td><Td>{s}</Td><Td>5 Mbps</Td><Td>{g}</Td></tr>)}</tbody></table>
          <h3 className="font-semibold text-slate-800 dark:text-white">When does this actually help?</h3>
          <p>Most of the time it does nothing visible, and that is fine: if users are not all pulling data at the same moment the pool is never full. It only kicks in when many users pull at once and the link is congested — roughly 100 or more actively pulling.</p>
          <p><b>Sizing tip:</b> set the pool to your real uplink or the aggregate you want the plan to share. Keep it larger than one user's speed; a pool smaller than the plan speed would cap even a single user.</p>
        </div>
      </Box>
      <Box title="Advanced Bandwidth (PCQ)" right={manage && <Button size="sm" variant="secondary" onClick={() => setEdit({ unit: "Mbps" })} data-testid="pool-add">Add</Button>}>
        <p className="mb-3 text-sm text-slate-500">Create a shared pool here, then pick it as the Advanced Bandwidth when you add or edit a plan. It is additive and opt-in: only plans you attach a pool to are affected; your existing queues and profiles are left untouched.</p>
        <table className="w-full"><thead><tr><Th>Name</Th><Th>Shared Pool (D/U)</Th><Th>Status</Th><Th>Used By Plans</Th><Th>Actions</Th></tr></thead>
          <tbody>{data.results.map((s: any) => <tr key={s.id}><Td className="font-medium">{s.name}</Td><Td>{rate(s.download_kbps)} / {rate(s.upload_kbps)}</Td><Td>{s.is_active ? "Enabled" : "Disabled"}</Td><Td>{s.used_by.length}</Td>
            <Td>{manage && <div className="flex gap-1"><Button size="sm" onClick={() => setEdit({ ...s, download: s.download_kbps / 1000, upload: s.upload_kbps / 1000, unit: "Mbps" })}>Edit</Button>
              <Button size="sm" variant="outline" onClick={async () => { try { await post(`/catalog/plans/pools/${s.id}/`, { is_active: !s.is_active }); reload(); } catch (e) { toast(err(e), "error"); } }}>{s.is_active ? "Disable" : "Enable"}</Button>
              <Button size="sm" variant="danger" onClick={async () => { if (!(await confirmAction(`Delete ${s.name}?`, { danger: true }))) return; try { await del(`/catalog/plans/pools/${s.id}/`); reload(); } catch (e) { toast(err(e), "error"); } }}>Delete</Button></div>}</Td></tr>)}
            {!data.results.length && <tr><Td className="py-6 text-center text-slate-500">No pools yet.</Td></tr>}</tbody></table>
      </Box>
      <Box title="Router commands" right={<><Select value={rid} onChange={(e) => setRid(e.target.value)} placeholder="Any router" options={routerOptions(routers.data)} />
        <Button size="sm" variant="secondary" onClick={() => { navigator.clipboard.writeText(script.data?.script || ""); toast("Copied"); }}><Copy className="h-3.5 w-3.5" />Copy</Button></>}>
        <p className="mb-2 text-sm text-slate-500">Paste on each router that serves these plans (Winbox → New Terminal).</p>
        <pre className="max-h-72 overflow-auto rounded-xl bg-slate-900 p-3 text-xs text-slate-100">{script.data?.script || "Loading…"}</pre>
      </Box>
    </div>
  );
}

/* ====================================================================================== Quality of Service */
export function QualityOfService() {
  const toast = useToast();
  const { can } = useAuth();
  const { data, error, reload } = useApi<any>("/catalog/plans/settings/");
  const routers = useApi<any>("/network/router-choices/");
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  const list = routers.data?.results || [];
  const online = list.filter((r: any) => r.status === "online").length;
  const set = async (v: boolean) => { try { await post("/catalog/plans/settings/", { priority_tiers: v }); reload(); toast(v ? "Enabled" : "Disabled", "success"); } catch (e) { toast(err(e), "error"); } };
  const soon = (title: string, text: string) => <div key={title} className="rounded-2xl border border-slate-200 p-4 dark:border-white/10"><Badge tone="slate"><span>Coming soon</span></Badge><p className="mt-2 font-semibold">{title}</p><p className="mt-1 text-sm text-slate-500">{text}</p></div>;
  return (
    <div className="space-y-4" data-testid="qos">
      <Alert tone="info"><b>Before you use this:</b> Quality of Service helps most on busy routers with many users online at once. On small routers such as a hAP lite, RB951 or RB2011, RouterOS already handles the traffic well and you may not need it. Turn on only what you actually want.</Alert>
      <div className="grid gap-3 sm:grid-cols-3">
        <div className="card p-4"><p className="text-xs font-semibold uppercase text-slate-500">QoS engine</p><p className="text-2xl font-bold">{online} / {list.length}</p><p className={clsx("text-xs", online ? "text-emerald-600" : "text-slate-500")}>{online ? "Online" : "No router online"}</p></div>
        <div className="card p-4"><p className="text-xs font-semibold uppercase text-slate-500">Capabilities active</p><p className="text-2xl font-bold">{data.priority_tiers ? 1 : 0}</p></div>
        <div className="card p-4"><p className="text-xs font-semibold uppercase text-slate-500">Priority levels</p><p className="text-2xl font-bold">8</p></div>
      </div>
      <Box title="Capabilities">
        <p className="mb-4 text-sm text-slate-500">Turn a capability on here first. Once enabled, its option appears when you create or edit a package, where you set the actual value per plan.</p>
        <div className="grid gap-4 md:grid-cols-2">
          <div className="rounded-2xl border border-slate-200 p-4 dark:border-white/10"><Badge tone="green"><span>Available</span></Badge><p className="mt-2 font-semibold">Priority tiers</p>
            <p className="mt-1 text-sm text-slate-500">Give each package a priority from 1 (highest) to 8 (lowest). When a router is congested, higher-priority packages are served first, so Premium feels faster than Basic even at the same speed.</p>
            <div className="mt-3 grid grid-cols-5 gap-1 text-center text-xs">{[["1", "Highest"], ["2-3", "High"], ["4-5", "Normal"], ["6-7", "Low"], ["8", "Lowest"]].map(([n, l]) => <div key={n} className="rounded-lg bg-slate-100 py-1.5 dark:bg-white/5"><b className="block">{n}</b>{l}</div>)}</div>
            <p className="mt-3 text-xs text-slate-500">Rides inside the speed limit the router already applies, so it is additive: no new queues, no change to your setup.</p>
            <div className="mt-3 flex items-center gap-2"><Badge tone={data.priority_tiers ? "green" : "slate"}>{data.priority_tiers ? "Enabled" : "Disabled"}</Badge>
              {can("catalog.manage") && <Button size="sm" variant={data.priority_tiers ? "outline" : "primary"} onClick={() => set(!data.priority_tiers)} data-testid="qos-priority">{data.priority_tiers ? "Disable" : "Enable"}</Button>}</div></div>
          {soon("Low latency (Smart Queue)", "Bufferbloat control with fq_codel / CAKE so heavy downloads stop adding lag to calls, browsing and gaming. Applied per router at the bottleneck.")}
          {soon("Traffic prioritization", "Put VoIP, DNS and gaming first and push torrents and bulk downloads to idle capacity, using marks and a priority queue tree. (Until then: Router tools → Fair sharing (QoS) gives you router commands.)")}
          {soon("Application awareness", "Detect heavy connections automatically and shape them so a few power users cannot crowd out everyone else, no manual rules needed.")}
        </div>
      </Box>
    </div>
  );
}

/* ========================================================================================= Hotspot Trials */
export function HotspotTrials() {
  const toast = useToast();
  const { data, error, reload } = useApi<any>("/catalog/plans/trial-profiles/");
  const plans = useApi<any>("/catalog/plans/?kind=hotspot");
  const [edit, setEdit] = useState<any>(null);
  const [onoff, setOnoff] = useState("");
  const [usersRouter, setUsersRouter] = useState("");
  const [users, setUsers] = useState<any[] | null>(null);
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  const rOpts = data.routers.map((r: any) => ({ value: String(r.id), label: r.name }));
  const st = data.routers.find((r: any) => String(r.id) === onoff);
  const sw = async (on: boolean) => {
    if (on && !(await confirmAction("Turn the free trial on for this router? Guests get the trial minutes without paying, once per phone and device per reset period."))) return;
    try { await post("/catalog/plans/trial-profiles/switch/", { router: onoff, enabled: on }); reload(); toast(on ? "Trial enabled" : "Trial disabled", "success"); } catch (e) { toast(err(e), "error"); }
  };
  if (edit) return (
    <Box title={edit.id ? "Edit Hotspot Trial" : "Add Hotspot Trial"} right={<Button size="sm" variant="secondary" onClick={() => setEdit(null)}>Back</Button>}>
      <form className="max-w-3xl" data-no-edit-pause data-testid="trial-form" onSubmit={async (e) => { e.preventDefault(); try { await post(edit.id ? `/catalog/plans/trial-profiles/${edit.id}/` : "/catalog/plans/trial-profiles/", edit); setEdit(null); reload(); toast("Saved", "success"); } catch (x) { toast(err(x), "error"); } }}>
        <Row label="Trial Name"><Input aria-label="Trial Name" required value={edit.name || ""} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></Row>
        <Row label="Select Router"><Select aria-label="Select Router" required value={String(edit.router || "")} onChange={(e) => setEdit({ ...edit, router: e.target.value })} placeholder="Select Router" options={rOpts} /></Row>
        <Row label="Select Plan" help="The trial runs at this plan's speed."><Select aria-label="Select Plan" required value={String(edit.plan || "")} onChange={(e) => setEdit({ ...edit, plan: e.target.value })} placeholder="Select Plan" options={(plans.data?.results || []).map((p: any) => ({ value: String(p.id), label: p.name }))} /></Row>
        <Row label="Trial Uptime Limit (Minutes)"><Input aria-label="Trial Uptime Limit (Minutes)" required type="number" min={1} max={240} value={edit.uptime_limit_minutes ?? ""} onChange={(e) => setEdit({ ...edit, uptime_limit_minutes: e.target.value })} /></Row>
        <Row label="Trial Uptime Reset (Days)"><Input aria-label="Trial Uptime Reset (Days)" required type="number" min={1} max={365} value={edit.reset_days ?? ""} onChange={(e) => setEdit({ ...edit, reset_days: e.target.value })} /></Row>
        <div className="mt-4"><Button type="submit">{edit.id ? "Save Changes" : "Create Trial"}</Button></div>
      </form>
    </Box>);
  return (
    <div className="space-y-4" data-testid="trials">
      <Box title="Hotspot Trial Profiles" right={data.can_change && <Button size="sm" variant="secondary" onClick={() => setEdit({ uptime_limit_minutes: 10, reset_days: 1 })} data-testid="trial-add">Add New Trial</Button>}>
        <table className="w-full"><thead><tr><Th>Trial Name</Th><Th>Router</Th><Th>Assigned Plan</Th><Th>Trial Uptime Limit (Minutes)</Th><Th>Trial Uptime Reset (Days)</Th><Th>Status</Th><Th>Manage</Th><Th>ID</Th></tr></thead>
          <tbody>{data.results.map((t: any) => <tr key={t.id}><Td className="font-medium">{t.name}</Td><Td>{t.router_name}</Td><Td>{t.plan_name}</Td><Td>{t.uptime_limit_minutes}</Td><Td>{t.reset_days}</Td><Td>{t.is_enabled ? "On" : "Off"}</Td>
            <Td>{data.can_change && <div className="flex gap-1"><Button size="sm" onClick={() => setEdit(t)}>Edit</Button><Button size="sm" variant="danger" onClick={async () => { if (!(await confirmAction(`Delete ${t.name}?`, { danger: true }))) return; try { await del(`/catalog/plans/trial-profiles/${t.id}/`); reload(); } catch (e) { toast(err(e), "error"); } }}>Delete</Button></div>}</Td><Td className="text-slate-500">{t.id}</Td></tr>)}
            {!data.results.length && <tr><Td className="py-6 text-center text-slate-500">No trial profiles. Trials are off.</Td></tr>}</tbody></table>
        {!data.can_change && <p className="mt-3 text-xs text-slate-500">Only the owner or a super admin can add trials or switch them on.</p>}
      </Box>
      <Box title="Trial On/Off">
        <div className="flex flex-wrap items-center gap-2"><Select aria-label="Trial router" value={onoff} onChange={(e) => setOnoff(e.target.value)} placeholder="Select Router" options={rOpts} />
          {data.can_change && <><Button variant="danger" disabled={!onoff} onClick={() => sw(false)} data-testid="trial-disable">Disable Trial</Button><Button disabled={!onoff} onClick={() => sw(true)} data-testid="trial-enable">Enable Trial</Button></>}</div>
        <p className="mt-2 text-sm text-slate-500" data-testid="trial-state">{st ? (st.has_trial ? `The free trial on ${st.name} is ${st.trial_on ? "ON" : "OFF"}.` : `${st.name} has no trial profile.`) : "Select a router to see whether the free trial is currently on or off."}</p>
        <p className="mt-2 text-xs text-slate-500">Disable Trial switches the trial off for that router right away; your trial profile stays saved and Enable Trial turns it back on. Every change is recorded.</p>
      </Box>
      <Box title="Trial Users">
        <div className="flex flex-wrap items-center gap-2"><Select aria-label="Trial users router" value={usersRouter} onChange={(e) => setUsersRouter(e.target.value)} placeholder="Select Router" options={rOpts} />
          <Button variant="outline" disabled={!usersRouter} onClick={async () => { try { setUsers((await api<any>(`/catalog/plans/trial-profiles/?router=${usersRouter}`)).users || []); } catch (e) { toast(err(e), "error"); } }}>Load Trial Users</Button></div>
        <p className="mt-2 text-xs text-slate-500">Every device that used the free trial on this router within the trial reset period, including devices that are offline now, with the trial time they used.</p>
        {users === null ? <p className="mt-3 text-sm text-slate-500">No data loaded yet. Choose a router above to begin.</p> :
          <table className="mt-3 w-full"><thead><tr><Th>When</Th><Th>Phone</Th><Th>Device</Th><Th>Venue</Th><Th>Minutes used</Th><Th>Status</Th></tr></thead>
            <tbody>{users.map((u) => <tr key={u.id}><Td>{dt(u.started_at)}</Td><Td>{u.phone}</Td><Td className="font-mono text-xs">{u.mac || "—"}</Td><Td>{u.location}</Td><Td>{u.minutes_used}</Td><Td>{u.status}</Td></tr>)}
              {!users.length && <tr><Td className="py-4 text-center text-slate-500">No trial users on this router.</Td></tr>}</tbody></table>}
      </Box>
      <Box title="Usage Instructions">
        <div className="space-y-2 text-sm text-slate-600 dark:text-slate-300">
          <p>Hotspot Trials let potential customers try the service before paying, while controlling access and preventing abuse.</p>
          <ul className="list-disc space-y-1 pl-5"><li>Create a hotspot plan for the trial speed, named clearly (e.g. "Trial for Router1").</li><li>Add one trial per router: choose the router, the plan, the trial minutes and how many days before the same phone or device can try again.</li>
            <li>Keep trials short enough to encourage buying, long enough for guests to see the value.</li><li>The trial button appears on that router's sign-in page while the trial is on.</li></ul>
        </div>
      </Box>
    </div>
  );
}

/* ================================================================================================== FUP */
export function FupPage() {
  const toast = useToast();
  const { can } = useAuth();
  const manage = can("customers.manage") && can("catalog.manage");
  const profiles = useApi<any>("/ops/fup-profiles/?page_size=200");
  const fupPlans = useApi<any>("/catalog/plans/fup/");
  const routers = useApi<any>("/network/router-choices/");
  const [edit, setEdit] = useState<any>(null);
  const [help, setHelp] = useState(false);
  const rows: any[] = profiles.data?.results || profiles.data || [];
  const t = useTable(rows, (f) => f.name);
  if (profiles.error) return <ErrorState error={profiles.error} retry={profiles.reload} />;
  if (!profiles.data || !fupPlans.data) return <Loading />;
  const plansOf = (id: number) => (fupPlans.data.profiles.find((p: any) => p.id === id)?.plans || []);
  const allPlans: any[] = fupPlans.data.plans;
  const label = (p: any) => `${p.name} (${p.kind === "hotspot" ? "Hotspot" : p.kind === "static" ? "Static" : "PPPOE"})`;
  const routerName = (id: any) => (routers.data?.results || []).find((r: any) => r.id === id)?.name || "Unknown";
  if (edit) return (
    <Box title={edit.id ? "Edit FUP Profile" : "Add New FUP Profile"} right={<Button size="sm" variant="secondary" onClick={() => setEdit(null)}>Back</Button>}>
      <form className="max-w-3xl" data-no-edit-pause data-testid="fup-form" onSubmit={async (e) => {
        e.preventDefault();
        try {
          const body = { name: edit.name, limit_value: edit.limit_value, unit: edit.unit, period: edit.period, router: edit.router || null, service_type: edit.service_type, switch_plan: edit.switch_plan, is_active: !!edit.is_active };
          const f = edit.id ? await api<any>(`/ops/fup-profiles/${edit.id}/`, { method: "PATCH", json: body }) : await post("/ops/fup-profiles/", body);
          try { await post("/catalog/plans/fup/", { profile: f.id, plans: edit.plan_under ? [edit.plan_under] : [] }); }
          catch (x) { if (!edit.id) await del(`/ops/fup-profiles/${f.id}/`).catch(() => null); throw x; }
          setEdit(null); profiles.reload(); fupPlans.reload(); toast("Saved", "success");
        } catch (x) { toast(err(x), "error"); }
      }}>
        <Row label="Name" required><Input aria-label="Name" required value={edit.name || ""} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></Row>
        <Row label="Data Limit" required><Input aria-label="Data Limit" required type="number" min={1} step="any" value={edit.limit_value ?? ""} onChange={(e) => setEdit({ ...edit, limit_value: e.target.value })} /></Row>
        <Row label="Data Limit Unit" required><Select aria-label="Data Limit Unit" value={edit.unit} onChange={(e) => setEdit({ ...edit, unit: e.target.value })} options={["MB", "GB", "TB"]} /></Row>
        <Row label="Limit Period" required help="How long the data limit covers. A daily limit resets at midnight. The 7 and 30 day limits count from the customer's recharge date and start afresh at the end of each period.">
          <Select aria-label="Limit Period" value={edit.period} onChange={(e) => setEdit({ ...edit, period: e.target.value })} options={[{ value: "day", label: "Per day" }, { value: "7d", label: "Per 7 days" }, { value: "30d", label: "Per 30 days" }]} /></Row>
        <Row label="Router" required><Select aria-label="Router" required value={String(edit.router || "")} onChange={(e) => setEdit({ ...edit, router: e.target.value })} placeholder="Select Router" options={routerOptions(routers.data)} /></Row>
        <Row label="Service Type" required><Select aria-label="Service Type" required value={edit.service_type || ""} onChange={(e) => setEdit({ ...edit, service_type: e.target.value })} placeholder="Select Service Type" options={[{ value: "hotspot", label: "Hotspot" }, { value: "pppoe", label: "PPPOE" }, { value: "static", label: "Static" }]} /></Row>
        <Row label="Plan to Switch To" required><Select aria-label="Plan to Switch To" required value={String(edit.switch_plan || "")} onChange={(e) => setEdit({ ...edit, switch_plan: e.target.value })} placeholder="Select Plan" options={allPlans.map((p) => ({ value: String(p.id), label: label(p) }))} /></Row>
        <Row label="Select Plan Under FUP" required help="Select the plan that will be under this FUP profile."><Select aria-label="Select Plan Under FUP" required value={String(edit.plan_under || "")} onChange={(e) => setEdit({ ...edit, plan_under: e.target.value })} placeholder="Select Plan"
          options={allPlans.filter((p) => !edit.service_type || p.kind === edit.service_type).map((p) => ({ value: String(p.id), label: label(p) }))} /></Row>
        <Row label="Active"><label className="flex items-center gap-2 pt-2 text-sm"><input type="checkbox" checked={!!edit.is_active} onChange={(e) => setEdit({ ...edit, is_active: e.target.checked })} />Active</label></Row>
        <div className="mt-4"><Button type="submit">{edit.id ? "Save Changes" : "Add FUP Profile"}</Button></div>
      </form>
    </Box>);
  return (
    <Box title="FUP Profiles" right={<>{manage && <Button size="sm" variant="secondary" onClick={() => setEdit({ unit: "GB", period: "day", is_active: true })} data-testid="fup-new">Add New FUP Profile</Button>}<Button size="sm" variant="secondary" onClick={() => setHelp(true)}>View Instructions</Button></>}>
      {t.controls()}
      <div className="overflow-x-auto"><table className="w-full" data-testid="fup-table"><thead><tr><Th>FUP Name</Th><Th>Plans Under FUP</Th><Th>Switch To Plan</Th><Th>Data Limit</Th><Th>Service Type</Th><Th>Router</Th><Th>Status</Th><Th>Manage</Th></tr></thead>
        <tbody>{t.slice.map((f: any) => { const under = plansOf(f.id); return <tr key={f.id}><Td className="font-medium">{f.name}</Td><Td>{under.map((p: any) => p.name).join(", ") || "Unknown"}</Td><Td>{f.switch_plan_name}</Td>
          <Td>{Number(f.limit_value)} {f.unit} {f.period === "day" ? "per day" : f.period === "7d" ? "per 7 days" : "per 30 days"}</Td><Td>{f.service_type === "pppoe" ? "PPPOE" : f.service_type === "hotspot" ? "Hotspot" : f.service_type === "static" ? "Static" : "—"}</Td>
          <Td>{f.router ? routerName(f.router) : "Unknown"}</Td><Td>{f.is_active === false ? "Inactive" : "Active"}</Td>
          <Td>{manage && <div className="flex gap-1"><Button size="sm" onClick={() => setEdit({ ...f, plan_under: under[0]?.id || "" })}>Edit</Button>
            <Button size="sm" variant="danger" onClick={async () => { if (!(await confirmAction(`Delete ${f.name}?`, { danger: true }))) return; try { await del(`/ops/fup-profiles/${f.id}/`); profiles.reload(); fupPlans.reload(); } catch (e) { toast(err(e), "error"); } }}>Delete</Button></div>}</Td></tr>; })}
          {!t.slice.length && <tr><Td className="py-6 text-center text-slate-500">No data available in table</Td></tr>}</tbody></table></div>
      {t.pager}
      {help && <Modal open onClose={() => setHelp(false)} title="FUP instructions"><ul className="list-disc space-y-2 pl-5 text-sm">
        <li>A FUP profile slows a plan down after a data limit: daily (resets at midnight), per 7 days or per 30 days (from the recharge date).</li>
        <li>Choose the plan that is under the FUP and the slower plan to switch to. The speed comes back by itself when the period starts afresh.</li>
        <li>A customer's own FUP setting (Customers → FUP) still wins over the plan's profile.</li></ul></Modal>}
    </Box>
  );
}

/* ===================================== Schedule Plans / TV Plans / App Only Packages (Save … / Clear All tables) */
const DAYS: [string, string][] = [["6", "Su"], ["0", "Mo"], ["1", "Tu"], ["2", "We"], ["3", "Th"], ["4", "Fr"], ["5", "Sa"]];
const DAY_NAME: Record<string, string> = { "6": "Sun", "0": "Mon", "1": "Tue", "2": "Wed", "3": "Thu", "4": "Fri", "5": "Sat" };

function useOptions() {
  const res = useApi<any>("/catalog/plans/options/");
  const [rows, setRows] = useState<any[] | null>(null);
  const [dirty, setDirty] = useState(false);
  useUnsavedEdits(dirty);
  // A background refresh must never undo what the user just ticked: only take the server's rows when nothing is unsaved.
  useEffect(() => { if (res.data && !dirty) setRows(res.data.results.map((r: any) => ({ ...r }))); }, [res.data]); // eslint-disable-line react-hooks/exhaustive-deps
  const set = (id: number, k: string, v: any) => { setDirty(true); setRows((rs) => (rs || []).map((r) => (r.id === id ? { ...r, [k]: v } : r))); };
  const saved = (data?: any) => { setDirty(false); if (data?.results) setRows(data.results.map((r: any) => ({ ...r }))); else res.reload(); };
  return { ...res, rows: rows || [], set, dirty, saved };
}

export function SchedulePlans() {
  const toast = useToast();
  const { can } = useAuth();
  const o = useOptions();
  const t = useTable(o.rows, (r) => `${r.name} ${r.router}`, 20);
  const edit = can("hotspot.manage");  // others see the schedules but can't change them
  if (o.error) return <ErrorState error={o.error} retry={o.reload} />;
  if (!o.data) return <Loading />;
  const save = async (rows: any[]) => { try { o.saved(await post("/catalog/plans/options/", { what: "schedule", rows: rows.map((r) => ({ id: r.id, visible_from: r.visible_from || null, visible_until: r.visible_until || null, visible_days: r.visible_days || "" })) })); toast("Schedules saved", "success"); } catch (e) { toast(err(e), "error"); } };
  const status = (r: any) => {
    const days = r.visible_days || "";
    const every = days.length === 0 || days.length === 7;
    if (!r.visible_from && !r.visible_until && every) return "Always Visible";
    const time = r.visible_from || r.visible_until ? `${r.visible_from ? r.visible_from.slice(0, 5) : "00:00"} - ${r.visible_until ? r.visible_until.slice(0, 5) : "24:00"}` : "All day";
    return `${time} · ${every ? "Every day" : DAYS.filter(([k]) => days.includes(k)).map(([k]) => DAY_NAME[k]).join(" ")}`;
  };
  return (
    <Box title="Schedule Plans">
      <p className="text-sm text-slate-600 dark:text-slate-300">Set when each hotspot plan is visible on the login page. Plans with no schedule are always visible. Supports overnight schedules (e.g. 20:00 to 06:00). You can also restrict plans to specific days of the week.</p>
      <p className="mb-4 mt-1 text-xs text-slate-500">Changes show on NetPilot's sign-in page straight away.</p>
      {t.controls([20, 50, 100])}
      <div className="overflow-x-auto"><table className="w-full" data-testid="schedule-table"><thead><tr><Th>Plan Name</Th><Th>Router</Th><Th>Price</Th><Th>Validity</Th><Th>Visible From</Th><Th>Visible Until</Th><Th>Days</Th><Th>Status</Th></tr></thead>
        <tbody>{t.slice.map((r: any) => <tr key={r.id}><Td className="font-medium">{r.name}</Td><Td>{r.router}</Td><Td>{Number(r.price)}</Td><Td>{validity(r.minutes)}</Td>
          <Td><Input aria-label={`Visible from ${r.name}`} type="time" className="!py-1" disabled={!edit} value={r.visible_from?.slice(0, 5) || ""} onChange={(e) => o.set(r.id, "visible_from", e.target.value)} /></Td>
          <Td><Input aria-label={`Visible until ${r.name}`} type="time" className="!py-1" disabled={!edit} value={r.visible_until?.slice(0, 5) || ""} onChange={(e) => o.set(r.id, "visible_until", e.target.value)} /></Td>
          <Td><div className="flex w-max gap-0.5">{DAYS.map(([k, l]) => { const on = (r.visible_days || "").includes(k); return <button key={k} type="button" disabled={!edit} aria-pressed={on} aria-label={`${DAY_NAME[k]} ${r.name}`}
            onClick={(e) => { e.preventDefault(); o.set(r.id, "visible_days", on ? (r.visible_days || "").replace(k, "") : (r.visible_days || "") + k); }}
            className={clsx("w-7 rounded py-0.5 text-center text-[11px]", on ? "bg-electric-500 text-white" : "bg-slate-100 dark:bg-white/10")}>{l}</button>; })}</div></Td>
          <Td className="w-44 min-w-[11rem] text-xs leading-5">{status(r)}</Td></tr>)}</tbody></table></div>
      {t.pager}
      {o.dirty && <p className="mt-3 text-sm font-medium text-amber-600" data-testid="unsaved">You have unsaved changes — click Save Schedules to keep them.</p>}
      {can("hotspot.manage") && <div className="mt-4 flex gap-2"><Button onClick={() => save(o.rows)} data-testid="schedule-save">Save Schedules</Button>
        <Button variant="outline" onClick={async () => { if (await confirmAction("Clear every schedule? All plans become always visible.")) save(o.rows.map((r) => ({ ...r, visible_from: null, visible_until: null, visible_days: "" }))); }}>Clear All</Button></div>}
    </Box>
  );
}

export function TvPlans() {
  const toast = useToast();
  const { can } = useAuth();
  const o = useOptions();
  const [hide, setHide] = useState<boolean | null>(null);
  const t = useTable(o.rows, (r) => `${r.name} ${r.router}`, 20);
  useUnsavedEdits(hide !== null);
  if (o.error) return <ErrorState error={o.error} retry={o.reload} />;
  if (!o.data) return <Loading />;
  const hidden = hide ?? o.data.settings.tv_hide_main;
  const save = async (rows: any[], h: boolean) => { try { o.saved(await post("/catalog/plans/options/", { what: "tv", rows: rows.map((r) => ({ id: r.id, device_pass: r.device_pass })), tv_hide_main: h })); setHide(null); toast("TV plans saved", "success"); } catch (e) { toast(err(e), "error"); } };
  return (
    <Box title="TV Plans">
      <p className="text-sm text-slate-600 dark:text-slate-300">Select which plans appear in the "Connect a smart TV or decoder" list on the hotspot login page. If no plans are selected, all plans will be shown.</p>
      <p className="mb-4 mt-1 text-xs text-slate-500">Changes show on NetPilot's sign-in page straight away (venues must allow TV / device passes).</p>
      {t.controls([20, 50, 100])}
      <label className="mb-3 flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" disabled={!can("hotspot.manage")} checked={hidden} onChange={(e) => setHide(e.target.checked)} data-testid="tv-hide-main" />
        <span><b>Hide the selected TV plans from the main pricing cards</b><span className="block text-xs text-slate-500">By default TV plans show on BOTH the main pricing cards and the "Connect a TV" section. Tick this to show them ONLY under TV.</span></span></label>
      <div className="overflow-x-auto"><table className="w-full" data-testid="tv-table"><thead><tr><Th></Th><Th>Plan Name</Th><Th>Router</Th><Th>Price</Th><Th>Validity</Th><Th>Status</Th></tr></thead>
        <tbody>{t.slice.map((r: any) => <tr key={r.id}><Td><input type="checkbox" disabled={!can("hotspot.manage")} aria-label={`TV plan ${r.name}`} checked={r.device_pass} onChange={(e) => o.set(r.id, "device_pass", e.target.checked)} /></Td><Td className="font-medium">{r.name}</Td><Td>{r.router}</Td><Td>{Number(r.price)}</Td><Td>{validity(r.minutes)}</Td>
          <Td>{r.device_pass ? <b>Selected</b> : <span className="text-slate-500">Not Selected</span>}</Td></tr>)}</tbody></table></div>
      {t.pager}
      {can("hotspot.manage") && <div className="mt-4 flex gap-2"><Button onClick={() => save(o.rows, hidden)} data-testid="tv-save">Save TV Plans</Button>
        <Button variant="outline" onClick={() => save(o.rows.map((r) => ({ ...r, device_pass: false })), false)}>Clear All</Button></div>}
    </Box>
  );
}

export function AppOnlyPackages() {
  const toast = useToast();
  const { can } = useAuth();
  const o = useOptions();
  const t = useTable(o.rows, (r) => `${r.name} ${r.router}`, 20);
  const count = useMemo(() => o.rows.filter((r) => r.allowed_apps?.length).length, [o.rows]);
  if (o.error) return <ErrorState error={o.error} retry={o.reload} />;
  if (!o.data) return <Loading />;
  const save = async (apply: boolean) => {
    try { const r = await post("/catalog/plans/options/", { what: "apps", rows: o.rows.map((x) => ({ id: x.id, allowed_apps: x.allowed_apps })), apply }); o.saved(r);
      toast(apply ? `Saved and sent to ${r.applied.routers_updated} router(s)${r.applied.routers_failed.length ? `; couldn't reach ${r.applied.routers_failed.join(", ")}` : ""}` : "Saved", apply && r.applied.routers_failed.length ? "error" : "success"); } catch (e) { toast(err(e), "error"); }
  };
  return (
    <Box title={<span>App Only Packages <span className="ml-1 rounded bg-amber-400 px-1.5 py-0.5 text-xs text-navy-900">In Testing</span></span>}>
      <div className="space-y-2 text-sm text-slate-600 dark:text-slate-300">
        <p>Sell a package that opens one app only. Tick TikTok on a package and the customer who buys it can use TikTok and nothing else until the package ends. Tick WhatsApp on another package to sell WhatsApp only, and so on. You can tick more than one app on the same package, for example WhatsApp and Facebook together.</p>
        <p>Price, speed, time and data stay as you set them on the package. This page only decides which apps the package can open. A package with no app ticked stays a normal package with full internet. Your customer can always open your payment page to buy again.</p>
        <Alert tone="warning">This feature is in testing. Start with one router and one cheap package: create it under Hotspot Plans with a clear name such as "TikTok Only 1 Hour", tick its app here, apply, then buy it yourself and try the app and a few other sites.</Alert>
        <p className="text-xs text-slate-500">Good to know: apps owned by the same company share servers, so a YouTube only package may also open some Google pages, and the first time an app opens it can take a few seconds to load.</p>
      </div>
      <h3 className="mb-1 mt-5 font-semibold">Tick the apps each package is allowed to open</h3>
      <p className="mb-3 text-xs text-slate-500">Leave a package with no app ticked to keep it a normal package. Changes reach your routers when you press Save and Apply to Routers. Customers who are already online get the change the next time they log in.</p>
      <p className="mb-3 text-sm font-semibold" data-testid="app-count">{count} packages are app only</p>
      {t.controls([20, 50, 100])}
      <div className="overflow-x-auto"><table className="w-full"><thead><tr><Th>Package Name</Th><Th>Router</Th><Th>Price</Th><Th>Validity</Th><Th>Apps This Package Can Open</Th><Th>Status</Th></tr></thead>
        <tbody>{t.slice.map((r: any) => <tr key={r.id}><Td className="font-medium">{r.name}</Td><Td>{r.router}</Td><Td>{Number(r.price)}</Td><Td>{validity(r.minutes)}</Td>
          <Td><div className="flex flex-wrap gap-1.5">{ALL_APPS.map(([k, l]) => { const on = (r.allowed_apps || []).includes(k); return <label key={k} className={clsx("flex items-center gap-1 rounded-lg border px-2 py-0.5 text-xs", on ? "border-electric-500 bg-electric-500/10" : "border-slate-200 dark:border-white/10")}>
            <input type="checkbox" disabled={!can("hotspot.manage")} aria-label={`${l} on ${r.name}`} checked={on} onChange={(e) => o.set(r.id, "allowed_apps", e.target.checked ? [...(r.allowed_apps || []), k] : (r.allowed_apps || []).filter((x: string) => x !== k))} />{l}</label>; })}</div></Td>
          <Td>{r.allowed_apps?.length ? <span><b>App only</b><span className="block text-xs text-slate-500">{r.allowed_apps.map((a: string) => ALL_APPS.find(([k]) => k === a)?.[1]).join(", ")}</span></span> : "Full internet"}</Td></tr>)}</tbody></table></div>
      {t.pager}
      {can("hotspot.manage") && <div className="mt-4 flex gap-2"><Button onClick={() => save(true)} data-testid="apps-apply">Save and Apply to Routers</Button><Button variant="outline" onClick={() => save(false)}>Save Only</Button></div>}
    </Box>
  );
}

/* ==================================================================================== Social Media Bundles */
export function SocialBundles() {
  const toast = useToast();
  const { can } = useAuth();
  const manage = can("hotspot.manage");
  const { data, error, reload } = useApi<any>("/catalog/plans/social/");
  const [apps, setApps] = useState<string[] | null>(null);
  const [pk, setPk] = useState<number[] | null>(null);
  const t = useTable<any>(data?.packages || [], (p) => p.name, 20);
  useUnsavedEdits(apps !== null || pk !== null);
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  const chosen = apps ?? data.chosen;
  const picked = pk ?? data.packages.filter((p: any) => p.social_apps?.length).map((p: any) => p.id);
  const save = async (apply: boolean) => {
    try { const r = await post("/catalog/plans/social/", { apps: chosen, packages: picked, apply }); setApps(null); setPk(null); reload();
      toast(apply ? `Saved and sent to ${r.applied.routers_updated} router(s)${r.applied.routers_failed.length ? `; couldn't reach ${r.applied.routers_failed.join(", ")}` : ""}` : "Saved", apply && r.applied.routers_failed.length ? "error" : "success"); } catch (e) { toast(err(e), "error"); }
  };
  const routerOf = (p: any) => p.router_name || (p.locations || []).map((l: any) => l.router).filter(Boolean).join(", ") || "—";
  return (
    <Box title={<span>Social Media Bundles <span className="ml-1 rounded bg-amber-400 px-1.5 py-0.5 text-xs text-navy-900">In Testing</span></span>}>
      <div className="space-y-2 text-sm text-slate-600 dark:text-slate-300" data-testid="social-bundles">
        <p>Turn a data package into a social media bundle. When a customer finishes the package data they are not cut off. The apps you tick below keep working until the package time runs out. For example on a 3GB package, once the 3GB is finished the customer can still open WhatsApp, Facebook, TikTok or Instagram.</p>
        <p>The package time is not changed. When the time ends, the customer is disconnected completely as normal. A 1 hour package still ends after 1 hour. The only thing that changes is the data cut off: when the data finishes before the time does, the customer keeps the social apps you accepted for the time that remains.</p>
        <Alert tone="warning">This feature is in testing. Start with one router and a cheap package, buy it yourself, finish the data and see how the apps behave.</Alert>
      </div>
      <h3 className="mb-2 mt-5 font-semibold">Step 1. Tick the apps that stay open after the data is finished</h3>
      <p className="mb-2 text-xs text-slate-500">The same app list applies to every package you tick below.</p>
      <div className="flex flex-wrap gap-2">{SOCIAL_APPS.map(([a, l]) => (
        <label key={a} className={clsx("flex items-center gap-2 rounded-xl border px-3 py-2 text-sm", chosen.includes(a) ? "border-electric-500 bg-electric-500/5" : "border-slate-200 dark:border-white/10")}>
          <input type="checkbox" disabled={!manage} checked={chosen.includes(a)} onChange={(e) => setApps(e.target.checked ? [...chosen, a] : chosen.filter((x: string) => x !== a))} />{l}</label>))}</div>
      <h3 className="mb-1 mt-5 font-semibold">Step 2. Tick the data packages that become social media bundles</h3>
      <p className="mb-3 text-xs text-slate-500">Only hotspot packages with a data limit are listed. The fallback starts working for purchases and renewals made after you apply.</p>
      {t.controls([20, 50, 100])}
      <div className="overflow-x-auto"><table className="w-full"><thead><tr><Th></Th><Th>Package Name</Th><Th>Router</Th><Th>Price</Th><Th>Validity</Th><Th>Data</Th><Th>Status</Th></tr></thead>
        <tbody>{t.slice.map((p: any) => <tr key={p.id}><Td><input type="checkbox" disabled={!manage} aria-label={`Social bundle ${p.name}`} checked={picked.includes(p.id)} onChange={(e) => setPk(e.target.checked ? [...picked, p.id] : picked.filter((x: number) => x !== p.id))} /></Td>
          <Td className="font-medium">{p.name}</Td><Td>{routerOf(p)}</Td><Td>{Number(p.price)}</Td><Td>{validity(p.minutes)}</Td><Td>{p.data_cap_mb} MB</Td><Td>{p.social_apps?.length ? "Social bundle" : "Normal"}</Td></tr>)}
          {!data.packages.length && <tr><Td className="py-6 text-center text-slate-500">No hotspot packages with a data limit found. Give a package a data limit first under Hotspot Plans.</Td></tr>}</tbody></table></div>
      {t.pager}
      {manage && <div className="mt-4 flex gap-2"><Button onClick={() => save(true)} data-testid="social-apply">Save and Apply to Routers</Button><Button variant="outline" onClick={() => save(false)} data-testid="social-save">Save Only</Button></div>}
    </Box>
  );
}


/* ------------------------------------------------------------------ customer preview, capacity */
const fmtLen = (min: number) => { if (!min) return ""; const u: [number, string][] = [[43200, "Month"], [1440, "Day"], [60, "Hour"], [1, "Minute"]];
  for (const [m, l] of u) if (min % m === 0) { const n = min / m; return `${n} ${l}${n === 1 ? "" : "s"}`; } return `${min} Minutes`; };
function CustomerCard({ f, minutes }: { f: any; minutes: number }) {
  const happy = f.happy_on && Number(f.happy_price) > 0;
  const Card = ({ title, price, was, note }: { title: string; price: any; was?: any; note?: string }) => (
    <div className="relative overflow-hidden rounded-2xl bg-white p-5 text-center shadow ring-1 ring-slate-900/10">
      {f.is_featured && <span className="absolute right-0 top-3 rounded-l-full bg-amber-400 px-3 py-0.5 text-[11px] font-bold text-amber-950">{f.popular_label || "Popular"}</span>}
      <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">{note}</p>
      <p className="mt-1 text-lg font-extrabold uppercase text-slate-900">{f.name || "Plan name"}</p>
      <p className="text-sm text-slate-500">{fmtLen(minutes)}{Number(f.devices) > 1 ? ` · ${f.devices} devices` : ""}</p>
      <p className="mt-2 text-2xl font-extrabold text-sky-600">KES {Number(price || 0).toLocaleString()}{was && <span className="ml-2 text-sm font-semibold text-slate-400 line-through">KES {Number(was).toLocaleString()}</span>}</p>
      <span className="mt-3 inline-block rounded-full bg-sky-500 px-5 py-1.5 text-sm font-bold text-white">Buy Now</span>
    </div>);
  return <div className="space-y-3" data-testid="customer-card">
    <div className={clsx("grid gap-3", happy && "sm:grid-cols-2")}>
      <Card title="" price={f.price} note={happy ? "Normal hours" : "Wi-Fi page"} />
      {happy && <Card title="" price={f.happy_price} was={f.price} note={`Happy hour ${f.happy_from}–${f.happy_until}`} />}
    </div>
    <p className="text-xs text-slate-500">Speeds are never shown to customers on the Wi-Fi page. {!f.self_purchase && "This plan isn't on sale (Client Can Purchase is No)."} {!f.is_active && "This plan is disabled."}</p>
  </div>;
}

export function CapacityStrip() {
  const { can } = useAuth();
  const toast = useToast();
  const { data, reload } = useApi<any>("/catalog/plans/capacity/");
  const [edit, setEdit] = useState<any>(null);
  if (!data) return null;
  const tone = { ok: "border-emerald-200 bg-emerald-50 text-emerald-900", busy: "border-amber-200 bg-amber-50 text-amber-900", oversold: "border-red-200 bg-red-50 text-red-900", unknown: "border-slate-200 bg-slate-50 text-slate-700" }[data.state as string];
  const manage = can("catalog.manage") || can("network.manage");
  return <div className={clsx("rounded-xl border px-4 py-3 text-sm", tone)} data-testid="capacity">
    {edit ? <form className="flex flex-wrap items-center gap-2" onSubmit={async (e) => { e.preventDefault(); try { await post("/catalog/plans/capacity/", edit); setEdit(null); reload(); toast("Saved", "success"); } catch (x) { toast(err(x), "error"); } }}>
      <span>Internet capacity at busy times</span><Input aria-label="Capacity Mbps" type="number" min={1} className="!w-28" value={edit.capacity_mbps} onChange={(e) => setEdit({ ...edit, capacity_mbps: e.target.value })} /><span>Mbps · sell at most</span>
      <Input aria-label="Contention" type="number" min={1} max={100} className="!w-20" value={edit.contention} onChange={(e) => setEdit({ ...edit, contention: e.target.value })} /><span>to 1</span>
      <Button size="sm" type="submit">Save</Button><button type="button" className="link" onClick={() => setEdit(null)}>Cancel</button></form>
    : <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <b>Speed check:</b>
      {data.state === "unknown" ? <span>Tell NetPilot how much internet you have to see if you're overselling.</span>
        : <span>{data.sold_mbps.toLocaleString()} Mbps sold ({data.home_mbps.toLocaleString()} home + {data.wifi_now_mbps.toLocaleString()} Wi-Fi now) on {data.capacity_mbps.toLocaleString()} Mbps{data.estimated ? ` (estimated: ${data.terminals} Starlink kit${data.terminals === 1 ? "" : "s"})` : ""} — <b>{data.ratio} to 1</b>
          {data.state === "ok" ? " · fine" : data.state === "busy" ? ` · close to your ${data.contention} to 1 limit` : ` · over your ${data.contention} to 1 limit: busy hours will be slow`}</span>}
      {manage && <button className="link" onClick={() => setEdit({ capacity_mbps: data.estimated ? "" : data.capacity_mbps, contention: data.contention })}>Set capacity</button>}
      <span className="text-xs opacity-70">A warning only — nothing is ever changed or blocked.</span></div>}
  </div>;
}

/* ------------------------------------------------------------------ plan sales ranking */
export function PlanSales() {
  const [days, setDays] = useState("30");
  const { data, error, reload } = useApi<any>(`/catalog/plans/sales/?days=${days}`, [days]);
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  const rows: any[] = data.results || [];
  return <Box title="Plan sales" right={<Select aria-label="Period" className="!w-40 !py-1 text-slate-900" value={days} onChange={(e) => setDays(e.target.value)} options={[{ value: "7", label: "Last 7 days" }, { value: "30", label: "Last 30 days" }, { value: "90", label: "Last 90 days" }]} />}>
    <p className="mb-3 text-sm text-slate-600 dark:text-slate-300">{data.money_visible ? <>Which plans sell and bring in money. <b>KES {Number(data.total).toLocaleString()}</b> in the last {data.days} days from M-Pesa and recorded payments, less refunds.</> : <>Which plans sell, in the last {data.days} days.</>} Printed/agent codes first used are counted separately.</p>
    <div className="overflow-x-auto"><table className="w-full" data-testid="sales-table"><thead><tr><Th>#</Th><Th>Plan</Th><Th>Type</Th><Th>Price</Th><Th>Sold</Th><Th>Codes used</Th>{data.money_visible && <><Th>Money</Th><Th>Share</Th></>}</tr></thead>
      <tbody>{rows.map((r, n) => <tr key={r.id} className={clsx(!r.sold && !r.codes_used && "text-slate-400")}><Td>{n + 1}</Td><Td className="font-medium">{r.name}{!r.is_active && <span className="ml-1 text-xs text-slate-400">(disabled)</span>}</Td>
        <Td>{r.kind === "hotspot" ? "Wi-Fi" : r.kind === "static" ? "Static" : "PPPoE"}</Td><Td>{kes(r.price)}</Td><Td>{r.sold}</Td><Td>{r.codes_used || "—"}</Td>{data.money_visible && <><Td className="whitespace-nowrap font-semibold">{kes(r.money)}</Td>
        <Td><div className="flex items-center gap-2"><div className="h-2 w-24 rounded bg-slate-100 dark:bg-white/10"><div className="h-2 rounded bg-electric-500" style={{ width: `${Math.min(100, r.share)}%` }} /></div><span className="text-xs">{r.share}%</span></div></Td></>}</tr>)}
        {!rows.length && <tr><Td className="py-6 text-center text-slate-500">No plans yet.</Td></tr>}</tbody></table></div>
    <p className="mt-3 text-xs text-slate-500">Plans with no sales in this period are greyed out: candidates to promote, reprice or switch off.</p>
  </Box>;
}

/* ------------------------------------------------------------------ prices: bulk change + history */
export function PlanPrices() {
  const toast = useToast();
  const { can } = useAuth();
  const hist = useApi<any>("/catalog/plans/price-history/");
  const [b, setB] = useState<any>({ kind: "hotspot", mode: "amount", value: "", round_to: "1" });
  const [prev, setPrev] = useState<any[] | null>(null);
  const manage = can(b.kind === "hotspot" ? "hotspot.manage" : "catalog.manage");
  const run = async (confirm: boolean) => {
    try {
      const r = await post("/catalog/plans/bulk-price/", { ...b, round_to: Number(b.round_to), confirm });
      if (!confirm) setPrev(r.results);
      else { setPrev(null); hist.reload(); toast(`${r.results.filter((x: any) => x.changes).length} prices changed`, "success"); }
    } catch (x) { toast(err(x), "error"); }
  };
  const undo = async (c: any) => {
    if (!(await confirmAction(`Put ${c.plan}'s ${c.field === "price" ? "price" : "happy-hour price"} back to ${c.old ? `KES ${Number(c.old)}` : "none"}?`))) return;
    try { await post(`/catalog/plans/price-history/${c.id}/undo/`); toast("Price put back", "success"); hist.reload(); } catch (x) { toast(err(x), "error"); }
  };
  const changing = (prev || []).filter((r) => r.changes);
  return <div className="space-y-4">
    <Box title="Change many prices at once">
      <p className="mb-3 text-sm text-slate-600 dark:text-slate-300">Raise or lower every active plan of one type. You see every new price first and nothing changes until you press Apply. New prices are for new sales and renewals; plans customers already bought keep running as they are.</p>
      <div className="flex flex-wrap items-end gap-2">
        <Field label="Plans"><Select value={b.kind} onChange={(e) => { setB({ ...b, kind: e.target.value }); setPrev(null); }} options={[{ value: "hotspot", label: "Wi-Fi (hotspot)" }, { value: "pppoe", label: "PPPoE" }, { value: "static", label: "Static IP" }]} /></Field>
        <Field label="Change by"><div className="flex gap-1"><Input aria-label="Change value" type="number" className="!w-28" placeholder="e.g. 10 or -5" value={b.value} onChange={(e) => { setB({ ...b, value: e.target.value }); setPrev(null); }} />
          <Select aria-label="Change unit" className="!w-24" value={b.mode} onChange={(e) => { setB({ ...b, mode: e.target.value }); setPrev(null); }} options={[{ value: "amount", label: "KES" }, { value: "percent", label: "%" }]} /></div></Field>
        <Field label="Round to"><Select value={b.round_to} onChange={(e) => { setB({ ...b, round_to: e.target.value }); setPrev(null); }} options={["1", "5", "10", "50", "100"].map((v) => ({ value: v, label: `KES ${v}` }))} /></Field>
        <Button variant="outline" disabled={!manage || b.value === ""} onClick={() => run(false)} data-testid="bulk-preview">Preview</Button>
      </div>
      {!manage && <p className="mt-2 text-xs text-slate-500">Only staff who manage these plans can change prices.</p>}
      {prev && <div className="mt-4" data-testid="bulk-preview-table">
        <table className="w-full"><thead><tr><Th>Plan</Th><Th>Now</Th><Th>New</Th></tr></thead>
          <tbody>{prev.map((r) => <tr key={r.id} className={clsx(!r.changes && "text-slate-400")}><Td>{r.name}</Td><Td>{kes(r.old)}</Td><Td className={clsx(r.changes && "font-semibold")}>{kes(r.new)}</Td></tr>)}</tbody></table>
        <div className="mt-3 flex gap-2"><Button disabled={!changing.length} onClick={async () => { if (await confirmAction(`Change the price of ${changing.length} plan(s)?`)) run(true); }} data-testid="bulk-apply">Apply to {changing.length} plan{changing.length === 1 ? "" : "s"}</Button>
          <Button variant="outline" onClick={() => setPrev(null)}>Cancel</Button></div></div>}
    </Box>
    <Box title="Price change history">
      {!hist.data ? <Loading /> : <div className="overflow-x-auto"><table className="w-full" data-testid="price-history"><thead><tr><Th>When</Th><Th>Plan</Th><Th>What</Th><Th>Old</Th><Th>New</Th><Th>By</Th><Th>Why</Th><Th /></tr></thead>
        <tbody>{(hist.data.results || []).map((c: any) => <tr key={c.id}><Td className="whitespace-nowrap">{new Date(c.at).toLocaleString("en-KE", { dateStyle: "medium", timeStyle: "short", timeZone: "Africa/Nairobi" })}</Td><Td className="font-medium">{c.plan}</Td>
          <Td>{c.field === "price" ? "Price" : "Happy-hour price"}</Td><Td>{c.old ? kes(c.old) : "—"}</Td><Td>{c.new ? kes(c.new) : "—"}</Td><Td>{c.by}</Td><Td className="text-xs">{c.reason || "Edited"}</Td>
          <Td>{c.undone_at ? <span className="text-xs text-slate-400">undone</span> : can(c.kind === "hotspot" ? "hotspot.manage" : "catalog.manage") ? <Button size="sm" variant="outline" onClick={() => undo(c)}>Undo</Button> : null}</Td></tr>)}
          {!(hist.data.results || []).length && <tr><Td className="py-6 text-center text-slate-500">No price changes yet. Every change from now on is recorded here.</Td></tr>}</tbody></table></div>}
    </Box>
  </div>;
}
