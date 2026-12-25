"use client";
/** Bulk Actions — the same six pages as Fast Hotspot (same names, fields and order), each improved:
 *  every page shows WHO will be changed before anything happens, asks for a reason that is recorded, and changes
 *  the routers too (no manual sync). Mass Delete Users / Delete ALL Users keep a copy in the Recycle bin and never
 *  destroy payment records. */
import Link from "next/link";
import { useEffect, useState } from "react";
import { AlertTriangle, ArrowRight, ArrowRightLeft, Info, LogIn, LogOut, Trash2 } from "lucide-react";
import { dateCol } from "@/components/ResourcePage";
import { confirmAction } from "@/components/Dialogs";
import { Alert, Badge, Button, Card, Field, Input, Loading, PageHeader, Select, Table, useToast } from "@/components/ui";
import { api, post, results } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useApi } from "@/lib/hooks";

const err = (e: any) => e?.message || "Something went wrong";
const OWNER = ["super_admin", "isp_owner"];
const SERVICE = [{ value: "", label: "All" }, { value: "hotspot", label: "Hotspot" }, { value: "pppoe", label: "PPPOE" }, { value: "static", label: "Static" }];

function useRouters() {
  const r = useApi<any>("/network/router-choices/");
  return results<any>(r.data).map((x) => ({ value: String(x.id), label: x.sample ? `${x.name} (sample)` : x.name }));
}
function usePlans() {
  const p = useApi<any>("/catalog/products/?category=internet&page_size=300");
  const TYPE: Record<string, string> = { pppoe: "PPPoE", hotspot: "Hotspot", static: "Static", dhcp: "DHCP" };
  return results<any>(p.data).map((x) => ({ value: String(x.id), label: [x.name, TYPE[x.internet?.service_type] || "", x.price ? `KES ${Number(x.price).toLocaleString()}` : ""].filter(Boolean).join(" · ") }));
}

function Shell({ title, icon, children, note }: { title: string; icon?: React.ReactNode; children: React.ReactNode; note?: React.ReactNode }) {
  return (
    <div className="space-y-4">
      <PageHeader title="Bulk Actions" subtitle="Change many customers at once. You always see who is affected first, and every change is recorded with your reason." />
      <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm dark:border-white/10 dark:bg-slate-900">
        <div className="flex items-center gap-2 bg-electric-600 px-5 py-4 text-lg font-semibold text-white">{icon}{title}</div>
        <div className="space-y-4 p-5">{children}</div>
      </div>
      {note}
    </div>
  );
}

function History({ kind, stamp = 0 }: { kind?: string; stamp?: number }) {
  return <Card title="Recent bulk changes" subtitle="Who changed what, when and why."><BulkHistory key={stamp} kind={kind} /></Card>;
}
function BulkHistory({ kind }: { kind?: string }) {
  const h = useApi<any>(`/ops/bulk-changes/?page_size=10${kind ? `&kind=${kind}` : ""}`);
  if (h.error) return <p className="text-sm text-slate-500">History isn't available.</p>;
  if (!h.data) return <Loading />;
  return <Table rows={results<any>(h.data)} noDetails empty="Nothing yet." columns={[dateCol("created_at", "When"), { key: "kind", label: "Change", render: (r: any) => r.kind_label || r.kind },
    { key: "affected", label: "Customers" }, { key: "reason", label: "Reason" }, { key: "by_name", label: "By" }]} />;
}

/* --------------------------------------------------------------------- Bulk Edit Plans / Routers / Expiry */
type EditKind = "plan" | "router" | "expiry";
const EDIT: Record<EditKind, { title: string; button: string; kind: string }> = {
  plan: { title: "Bulk Edit Plans", button: "Update Plans", kind: "plan" },
  router: { title: "Bulk Edit Routers", button: "Update Routers", kind: "router" },
  expiry: { title: "Bulk Edit Expiry Period", button: "Update Expiry Dates", kind: "expiry" },
};

function BulkEdit({ kind }: { kind: EditKind }) {
  const toast = useToast();
  const { user } = useAuth();
  const routers = useRouters();
  const plans = usePlans();
  const [f, setF] = useState<any>({ service_type: "", router: "", plan: "", new_plan: "", new_router: "", expires_at: "", reason: "" });
  const [prev, setPrev] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [checking, setChecking] = useState(false);
  const [stamp, setStamp] = useState(0);
  const cfg = EDIT[kind];
  const owner = OWNER.includes(user?.role || "");
  const blocked = kind === "expiry" && !owner;
  const body = () => ({ service_type: f.service_type, router: f.router, plan: f.plan, reason: f.reason,
    params: kind === "expiry" ? { expires_at: f.expires_at } : kind === "plan" ? { plan: f.new_plan } : { router: f.new_router } });
  const pastDate = kind === "expiry" && !!f.expires_at && new Date(f.expires_at).getTime() < Date.now() + 5 * 60000;
  const ready = (kind === "plan" ? f.new_plan : kind === "router" ? f.new_router && f.router : f.expires_at && !pastDate) && !blocked;
  const rows = (prev?.results || []) as any[];
  const changing = prev?.change || 0;
  const preview = async () => {
    setChecking(true);
    try { const r = await post(`/ops/bulk/${cfg.kind}/`, { ...body(), preview: true }); setPrev(r);
      if (!r.results.length) toast("No customers with a plan match these choices", "info");
      else if (!r.change) toast("Every matching customer would be skipped — see the reasons in the list", "info"); }
    catch (e) { toast(err(e), "error"); } finally { setChecking(false); }
  };
  const apply = async () => {
    if (!changing) return;
    const planNames = new Set(rows.filter((r) => !r.skip).map((r) => r.plan));
    const warn = kind === "plan" && !f.plan && planNames.size > 1 ? ` They are on ${planNames.size} different plans now — all of them will move to the new plan.` : "";
    const what = kind === "plan" ? `Move ${changing} customer(s) to ${plans.find((p) => p.value === f.new_plan)?.label}?`
      : kind === "router" ? `Move ${changing} customer(s) to ${routers.find((r) => r.value === f.new_router)?.label}? NetPilot sets their logins up there and removes them from the old router.`
      : `Set a new end date for ${changing} customer(s)?`;
    const money = kind === "plan" ? " Nothing is charged now — they pay the new plan's price from their next renewal." : " Nothing is charged and prices don't change.";
    if (!(await confirmAction(`${what}${warn}${prev.skipped ? ` ${prev.skipped} will be skipped.` : ""}${money}`, { okLabel: cfg.button }))) return;
    setBusy(true);
    try { const r = await post(`/ops/bulk/${cfg.kind}/`, body()); toast(`Changed ${r.affected} customer(s)${r.skipped ? `, ${r.skipped} skipped` : ""}`, "success"); setPrev(null); setStamp(stamp + 1); }
    catch (e) { toast(err(e), "error"); }
    setBusy(false);
  };
  const set = (k: string, v: string) => { setF({ ...f, [k]: v }); setPrev(null); };
  return (
    <Shell title={cfg.title} note={<History kind={cfg.kind} stamp={stamp} />}>
      {blocked && <Alert tone="warning">Only the owner can change expiry dates in bulk (a later date gives free internet time).</Alert>}
      {kind === "plan" && <>
        <Field label="Current Plan" hint="Leave on All only if you really mean every plan"><Select value={f.plan} onChange={(e) => set("plan", e.target.value)} options={[{ value: "", label: "All" }, ...plans]} /></Field>
        <Field label="New Plan"><Select value={f.new_plan} onChange={(e) => set("new_plan", e.target.value)} options={[{ value: "", label: "Select New Plan" }, ...plans]} /></Field>
      </>}
      {kind === "router" && <>
        <Field label="Current Router"><Select value={f.router} onChange={(e) => set("router", e.target.value)} options={[{ value: "", label: "Select Current Router" }, ...routers]} /></Field>
        <Field label="New Router"><Select value={f.new_router} onChange={(e) => set("new_router", e.target.value)} options={[{ value: "", label: "Select New Router" }, ...routers.filter((r) => r.value !== f.router)]} /></Field>
      </>}
      {kind === "expiry" && <Field label="New Expiry Date" hint="Running plans (active or in grace) get this end date. Must be in the future." error={pastDate ? "Pick a time in the future — a past date would cut everyone off at once." : undefined}><Input type="datetime-local" value={f.expires_at} onChange={(e) => set("expires_at", e.target.value)} /></Field>}
      <Field label="Service Type"><Select value={f.service_type} onChange={(e) => set("service_type", e.target.value)} options={SERVICE} /></Field>
      {kind !== "router" && <Field label="Router"><Select value={f.router} onChange={(e) => set("router", e.target.value)} options={[{ value: "", label: "All" }, ...routers]} /></Field>}
      <Field label="Reason (recorded)" hint="At least 5 characters, e.g. Moving Tower B customers to the new router"><Input value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} /></Field>
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" loading={checking} disabled={kind === "router" && !f.router} onClick={preview}>See who will change</Button>
        <Button disabled={!ready || !changing || (f.reason || "").trim().length < 5} loading={busy} onClick={apply}>{cfg.button}{changing ? ` (${changing})` : ""}</Button>
      </div>
      {prev && !prev.results.length && <p className="text-sm text-slate-500">No customers with a plan match these choices.</p>}
      {rows.length > 0 && <div><p className="mb-2 text-sm font-semibold">{changing} customer(s) will change{prev.skipped ? `, ${prev.skipped} skipped` : ""}{prev.capped ? " (first 2,000 shown — run it again for the rest)" : ""}</p>
        <Table rows={[...rows.filter((r) => !r.skip), ...rows.filter((r) => r.skip)]} noDetails columns={[{ key: "who", label: "Customer" }, { key: "plan", label: "Plan now" },
          { key: "status", label: "Status", render: (r: any) => <Badge>{r.status}</Badge> }, dateCol("expires_at", "Expires"),
          { key: "change", label: "What happens", render: (r: any) => r.skip ? <span className="text-slate-500">Skipped — {r.skip}</span> : (r.change || "—") }]} /></div>}
    </Shell>
  );
}
export const BulkEditPlans = () => <BulkEdit kind="plan" />;
export const BulkEditRouters = () => <BulkEdit kind="router" />;
export const BulkEditExpiry = () => <BulkEdit kind="expiry" />;

/* --------------------------------------------------------------------- Mass Delete Users */
export function MassDeleteUsers() {
  const toast = useToast();
  const { user } = useAuth();
  const routers = useRouters();
  const [f, setF] = useState<any>({ criteria: "expired", service_type: "", router: "", older_days: 30 });
  const [prev, setPrev] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const owner = OWNER.includes(user?.role || "");
  const [stamp, setStamp] = useState(0);
  const set = (k: string, v: any) => { setF({ ...f, [k]: v }); setPrev(null); };
  const go = async () => {
    if (!prev?.count) { try { const p = await post("/ops/cleanup/", f); setPrev(p); if (!p.count) toast("No users match these choices", "info"); } catch (e) { toast(err(e), "error"); } return; }
    if (!(await confirmAction(`Delete ${prev.count} user(s)? They go to the Recycle bin and can be put back.`, { danger: true }))) return;
    setBusy(true);
    try { const r = await post("/ops/cleanup/", { ...f, commit: true }); toast(`${r.removed} deleted${r.kept_because_of_history ? `, ${r.kept_because_of_history} kept (payment history)` : ""}`, "success"); setPrev(null); setStamp(stamp + 1); }
    catch (e) { toast(err(e), "error"); }
    setBusy(false);
  };
  return (
    <Shell title="Mass Delete Users" note={<><Card><p className="text-sm text-slate-500">Deleted accounts can be put back from the <Link className="link" href="/admin/ops/recycle-bin">Recycle bin</Link>.</p></Card><History kind="mass_delete" stamp={stamp} /></>}>
      {!owner && <Alert tone="warning">Only the owner can delete users in bulk.</Alert>}
      <Alert tone="info">Safe by design: customers with a running plan or money on their account are never deleted, and accounts with payment history are kept for your records.</Alert>
      <Field label="Delete Users Based On"><Select value={f.criteria} onChange={(e) => set("criteria", e.target.value)} options={[{ value: "expired", label: "Expired Accounts" }, { value: "inactive", label: "Inactive Accounts" }]} /></Field>
      <Field label="Service Type"><Select value={f.service_type} onChange={(e) => set("service_type", e.target.value)} options={SERVICE} /></Field>
      <Field label="Router"><Select value={f.router} onChange={(e) => set("router", e.target.value)} options={[{ value: "", label: "All" }, ...routers]} /></Field>
      <Field label="Expired / inactive for at least (days)" hint="30 days minimum, so nobody who just forgot to pay is removed"><Input type="number" min={30} value={f.older_days} onChange={(e) => set("older_days", e.target.value)} /></Field>
      <div className="flex gap-2"><Button variant="danger" disabled={!owner} loading={busy} onClick={go}><Trash2 className="h-4 w-4" />{prev?.count ? `Delete ${prev.count} Users` : "Delete Users"}</Button>
        {prev?.count > 0 && <Button variant="outline" onClick={() => setPrev(null)}>Cancel</Button>}</div>
      {prev?.count > 0 && <div><p className="mb-2 text-sm font-semibold">{prev.count} user(s) will be deleted{prev.total > prev.count ? ` (the first 500 of ${prev.total} — run it again for the rest)` : ""} — check the list, then press Delete again</p>
        <Table rows={prev.rows} noDetails columns={[{ key: "account", label: "Account" }, { key: "customer", label: "Customer" }, { key: "last_plan", label: "Last plan" },
          dateCol("last_expired", "Ended"), dateCol("created_at", "Joined"),
          { key: "has_payments", label: "", render: (r: any) => r.has_payments ? <Badge tone="amber">Kept (paid before)</Badge> : null }]} /></div>}
    </Shell>
  );
}

/* --------------------------------------------------------------------- Transfer Router */
export function TransferRouter() {
  const toast = useToast();
  const rs = useRouters();
  const [stamp, setStamp] = useState(0);
  const [f, setF] = useState<any>({ source_router_id: "", dest_router_id: "", service_type: "", reason: "" });
  const [map, setMap] = useState<any>(null);
  const [pick, setPick] = useState<Record<string, string>>({});
  const [noPlan, setNoPlan] = useState(true);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<any>(null);
  const next = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const m = await post("/ops/bulk/transfer-router/map/", f);
      setMap(m); setPick(Object.fromEntries(m.plans.map((p: any) => [String(p.plan_id), p.suggested ? String(p.suggested) : "skip"]))); setDone(null);
    } catch (x) { toast(err(x), "error"); }
  };
  const execute = async () => {
    if (!(await confirmAction("Are you sure you want to transfer these customers? NetPilot sets them up on the destination router and removes them from the source router."))) return;
    setBusy(true);
    try { setDone(await post("/ops/bulk/transfer-router/execute/", { ...f, mapping: pick, transfer_no_plan: noPlan })); setMap(null); setStamp(stamp + 1); }
    catch (x) { toast(err(x), "error"); }
    setBusy(false);
  };
  if (map) {
    const moving = map.plans.filter((p: any) => pick[String(p.plan_id)] !== "skip").reduce((a: number, p: any) => a + p.customers, 0);
    return (
      <Shell title="Transfer Router - Plan Mapping" icon={<ArrowRightLeft className="h-5 w-5" />}>
        <div className="grid items-center gap-4 md:grid-cols-[1fr_auto_1fr]">
          <Card title={<span className="flex items-center gap-2"><LogOut className="h-4 w-4" />From</span>}>
            <p>{map.source.name}</p><p className="text-sm text-slate-500">{map.source.host}</p>
            <p className="mt-2 text-sm"><Badge>{map.source.customers}</Badge> customers to transfer</p>
            <p className="text-sm"><Badge>{map.source.without_plans}</Badge> without plans</p></Card>
          <ArrowRight className="mx-auto h-8 w-8" />
          <Card title={<span className="flex items-center gap-2"><LogIn className="h-4 w-4" />To</span>}>
            <p>{map.dest.name}</p><p className="text-sm text-slate-500">{map.dest.host}</p>
            <p className="mt-2 text-sm"><Badge>{map.dest.plans}</Badge> plans available</p></Card>
        </div>
        <Alert tone="info">Map each source plan to a destination plan. Plans left as "Skip" will not be transferred — those customers will remain on the source router. NetPilot suggests the same plan where it works on both routers.</Alert>
        <Table rows={map.plans.map((p: any, i: number) => ({ ...p, id: p.plan_id, n: i + 1 }))} noDetails empty="No customers with a running plan on this router."
          columns={[{ key: "n", label: "#" }, { key: "plan", label: `Source plan (${map.source.name})` }, { key: "type", label: "Type" }, { key: "customers", label: "Customers" },
            { key: "d", label: `Destination plan (${map.dest.name})`, render: (p: any) => <Select aria-label={`Destination plan for ${p.plan}`} value={pick[String(p.plan_id)] || "skip"}
              onChange={(e) => setPick({ ...pick, [String(p.plan_id)]: e.target.value })} options={[{ value: "skip", label: "Skip (stay on source)" }, ...map.dest_plans.map((d: any) => ({ value: String(d.id), label: `${d.name} · ${d.type} · ${d.speed}` }))]} /> }]} />
        {map.source.without_plans > 0 && <Card title="Customers Without Plans">
          <p className="text-sm">There are {map.source.without_plans} customers on {map.source.name} that have no active plans.</p>
          <label className="mt-2 flex items-center gap-2 text-sm"><input type="checkbox" checked={noPlan} onChange={(e) => setNoPlan(e.target.checked)} />Also transfer these customers to the destination router</label>
        </Card>}
        <Field label="Reason (recorded)" hint="At least 5 characters"><Input value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} placeholder="e.g. Tower B now has its own router" /></Field>
        <div className="flex flex-wrap gap-2"><Button variant="outline" onClick={() => setMap(null)}>Go Back</Button>
          <Button loading={busy} disabled={(!moving && !(noPlan && map.source.without_plans)) || (f.reason || "").trim().length < 5} onClick={execute}>Execute Transfer{moving ? ` (${moving})` : ""}</Button></div>
      </Shell>
    );
  }
  return (
    <Shell title="Transfer Router" icon={<ArrowRightLeft className="h-5 w-5" />} note={<History kind="transfer" stamp={stamp} />}>
      {done && <Alert tone="success">{done.detail}</Alert>}
      <Card title={<span className="flex items-center gap-2"><Info className="h-4 w-4" />What does this do?</span>}>
        <p className="text-sm">This tool allows you to <b>move all customers from one router to another</b>. It handles:</p>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">
          <li><b>Customer records</b> - Updates the router assignment in customer profiles</li>
          <li><b>Active subscriptions</b> - Moves all running plans to the new router with the mapped plans</li>
          <li><b>Plan mapping</b> - You choose which plan on the new router corresponds to each plan on the old router</li>
          <li><b>The routers themselves</b> - Each customer's login is set up on the new router and removed from the old one</li>
        </ul>
        <p className="mt-2 text-sm"><b>When to use:</b> Network restructuring, migrating customers to a new location, or load balancing between routers.</p>
      </Card>
      <Alert tone="info"><span className="flex gap-2"><AlertTriangle className="h-4 w-4 shrink-0" /><span><b>No sync needed after the transfer.</b> Unlike database-only tools, NetPilot updates both routers for you. A router behind Starlink gets the changes through its site agent within a minute.</span></span></Alert>
      <form className="space-y-4" onSubmit={next}>
        <Field label="Source Router (Move FROM)" hint="The router you want to move customers away from"><Select required value={f.source_router_id} onChange={(e) => setF({ ...f, source_router_id: e.target.value })} options={[{ value: "", label: "Select Source Router" }, ...rs]} /></Field>
        <Field label="Destination Router (Move TO)" hint="The router you want to move customers to"><Select required value={f.dest_router_id} onChange={(e) => setF({ ...f, dest_router_id: e.target.value })} options={[{ value: "", label: "Select Destination Router" }, ...rs.filter((r) => r.value !== f.source_router_id)]} /></Field>
        <Field label="Service Type" hint="Optionally filter by service type"><Select value={f.service_type} onChange={(e) => setF({ ...f, service_type: e.target.value })} options={[{ value: "", label: "All Service Types" }, ...SERVICE.slice(1)]} /></Field>
        <Button type="submit">Next: Map Plans <ArrowRight className="h-4 w-4" /></Button>
      </form>
    </Shell>
  );
}

/* --------------------------------------------------------------------- Delete ALL Users */
export function DeleteAllUsers() {
  const toast = useToast();
  const { user } = useAuth();
  const counts = useApi<any>("/ops/bulk/delete-all/");
  const [phrase, setPhrase] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<any>(null);
  const owner = OWNER.includes(user?.role || "");
  useEffect(() => { if (done) counts.reload(); }, [done]); // eslint-disable-line react-hooks/exhaustive-deps
  const go = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!(await confirmAction(`Delete ALL ${counts.data?.customers ?? ""} users? Their internet stops now.`, { danger: true, okLabel: "Delete ALL Users" }))) return;
    setBusy(true);
    try { setDone(await post("/ops/bulk/delete-all/", { confirm_phrase: phrase, reason })); setPhrase(""); }
    catch (x) { toast(err(x), "error"); }
    setBusy(false);
  };
  return (
    <Shell title="Delete ALL Users" note={<History kind="delete_all" stamp={done ? 1 : 0} />}>
      {!owner && <Alert tone="warning">Only the owner can delete all users.</Alert>}
      {done && <Alert tone="success">{done.detail}</Alert>}
      <div className="rounded-xl bg-red-600 p-4 text-sm text-white"><b>Warning:</b> This will delete every customer and all of their plans. This includes active users. Everything is moved to the Recycle Bin first, so it can be restored. NetPilot removes their logins from your routers for you — no router reset needed. Customers with payment records are closed instead of deleted, so your money records stay complete.</div>
      {!counts.data ? <Loading /> : <div className="divide-y rounded-xl border dark:divide-white/10 dark:border-white/10">
        <div className="flex justify-between px-4 py-3"><span>Customers to delete</span><Badge>{counts.data.customers}</Badge></div>
        <div className="flex justify-between px-4 py-3"><span>Recharges to delete (running plans)</span><Badge>{counts.data.recharges}</Badge></div>
        <div className="flex justify-between px-4 py-3"><span>Kept as closed (have payment records)</span><Badge>{counts.data.keep_records}</Badge></div>
      </div>}
      <form className="space-y-3" onSubmit={go}>
        <Field label="Reason (recorded)" hint="At least 5 characters"><Input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Starting fresh after the test period" /></Field>
        <Field label="Type DELETE ALL to confirm"><Input value={phrase} onChange={(e) => setPhrase(e.target.value)} placeholder="DELETE ALL" autoComplete="off" /></Field>
        <div className="flex gap-2"><Button type="submit" variant="danger" loading={busy} disabled={!owner || phrase !== "DELETE ALL" || !counts.data?.customers || reason.trim().length < 5}><Trash2 className="h-4 w-4" />Delete ALL Users</Button>
          <Button variant="outline" href="/admin/ops/bulk-actions/mass-delete">Cancel</Button></div>
      </form>
    </Shell>
  );
}
