"use client";
/** Device care: automatic checks (site agent alerts, weekly fibre check), fibre signal check, uptime report and spare
 *  parts. These pages only read and record — nothing here restarts or changes a device. */
import { useEffect, useMemo, useState } from "react";
import TabbedPage from "@/components/TabbedPage";
import { Badge, Button, Card, ErrorState, Field, Input, Loading, Modal, PageHeader, Select, Stat, Table, useToast } from "@/components/ui";
import { post, patch } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt } from "@/lib/format";
import { useApi, useUnsavedEdits } from "@/lib/hooks";
import { Activity, AlertTriangle, CheckCircle2, Clock, Package, Signal } from "lucide-react";

const err = (e: any) => e?.message || "Something went wrong";
const span = (s: number) => {
  if (!s) return "0 min";
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  return h < 48 ? `${h} h ${m % 60} min` : `${Math.round(h / 24)} days`;
};

// ------------------------------------------------------------------------------------------------ automatic checks
export function AutomaticChecks() {
  const { can } = useAuth();
  const toast = useToast();
  const { data, error, reload } = useApi<any>("/ops/device-care/settings/");
  const [s, setS] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (data) setS(data); }, [data]);
  const dirty = !!(s && data && JSON.stringify(s) !== JSON.stringify(data));
  useUnsavedEdits(dirty);
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!s) return <Loading />;
  const edit = can("network.manage");
  const save = async () => {
    setBusy(true);
    try { setS(await post("/ops/device-care/settings/", s)); toast("Saved", "success"); reload(); } catch (e) { toast(err(e), "error"); }
    setBusy(false);
  };
  const tick = (k: string, label: string) => (
    <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-0.5" disabled={!edit} checked={!!s[k]} onChange={(e) => setS({ ...s, [k]: e.target.checked })} data-testid={`care-${k}`} />{label}</label>);
  return (
    <div className="space-y-4">
      <Card title="Site agents" subtitle="Each site agent reports every minute. If one that has worked before goes quiet, you get a phone alert (NetPilot alerts app) and a note in NetPilot — once, and again when it's back.">
        <div className="space-y-3">
          {tick("agent_alert", "Alert me when a site agent stops reporting")}
          {s.agent_alert && <Field label="After how many minutes of silence" hint="5 to 120"><Input type="number" min={5} max={120} disabled={!edit} value={s.agent_minutes} onChange={(e) => setS({ ...s, agent_minutes: e.target.value })} aria-label="Agent alert minutes" /></Field>}
        </div>
      </Card>
      <Card title="Fibre signal check" subtitle="Every online fibre box has its light level read once a week (20 boxes an hour, so the OLT isn't overloaded). Nothing on the box is changed.">
        <div className="space-y-3">
          {tick("fibre_check", "Read every fibre box's signal once a week")}
          {tick("fibre_report", "Monday morning: tell me which lines are weak or getting weaker")}
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Weak at or below (dBm)" hint="Usual: −27. Boxes lose service around −28 to −30"><Input type="number" step="0.5" disabled={!edit} value={s.weak_dbm} onChange={(e) => setS({ ...s, weak_dbm: e.target.value })} aria-label="Weak level" /></Field>
            <Field label="Getting weaker: dropped by (dB)" hint="Compared with its best level 2+ weeks ago"><Input type="number" step="0.5" disabled={!edit} value={s.drop_db} onChange={(e) => setS({ ...s, drop_db: e.target.value })} aria-label="Drop" /></Field>
          </div>
        </div>
      </Card>
      <Card title="Outage messages & weekly summary" subtitle="When NetPilot sees a router go down by itself, it waits before messaging the customers on it — a short blip sends nothing. You get a phone alert straight away with the number of customers and a Hold option (Network → Incidents).">
        <div className="space-y-3">
          <Field label="Wait before messaging customers (minutes)" hint="0 = message at once. Usual: 5"><Input type="number" min={0} max={60} disabled={!edit} value={s.outage_hold_minutes} onChange={(e) => setS({ ...s, outage_hold_minutes: e.target.value })} aria-label="Outage hold minutes" /></Field>
          {tick("planned_warn", "Warn customers the day before planned maintenance (WhatsApp + app)")}
          {tick("weekly_summary", "Monday morning: send me the weekly network summary (uptime, outages, busiest hour, weakest site)")}
        </div>
      </Card>
      {edit ? <Button onClick={save} loading={busy} disabled={!dirty}>Save</Button> : <p className="text-sm text-slate-500">Only network managers can change these.</p>}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ fibre signal check
const SIG: Record<string, [string, string]> = { weak: ["red", "Weak"], weakening: ["amber", "Getting weaker"], warning: ["amber", "Low"], good: ["green", "Good"], unknown: ["slate", "Not read yet"] };

export function FibreSignal() {
  const { can } = useAuth();
  const toast = useToast();
  const { data, error, reload } = useApi<any>("/ops/device-care/fibre/");
  const [show, setShow] = useState("problems");
  const [samples, setSamples] = useState(false);
  const [busy, setBusy] = useState(false);
  const rows = useMemo(() => (data?.rows ?? []).filter((r: any) => (samples || !r.sample) && (show === "all" || (show === "problems" ? ["weak", "weakening", "warning"].includes(r.state) : r.state === show))), [data, show, samples]);
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  const sampleCount = data.rows.filter((r: any) => r.sample).length;
  const checkNow = async () => {
    setBusy(true);
    try { const r = await post("/ops/device-care/fibre-check/"); toast(r.asked ? `Reading ${r.asked} box${r.asked === 1 ? "" : "es"} — results arrive over the next few minutes` : "Every online box was read this week", "success"); setTimeout(reload, 8000); }
    catch (e) { toast(err(e), "error"); }
    setBusy(false);
  };
  return (
    <div className="space-y-4" data-testid="fibre-signal">
      <div className="grid gap-4 sm:grid-cols-4">
        <Stat icon={AlertTriangle} label="Weak lines" value={data.weak} tone={data.weak ? "red" : "green"} hint={`At or below ${data.settings.weak_dbm} dBm`} />
        <Stat icon={Activity} label="Getting weaker" value={data.weakening} tone={data.weakening ? "amber" : "green"} hint={`Dropped ${data.settings.drop_db}+ dB`} />
        <Stat icon={Signal} label="Read this week" value={`${data.checked_this_week} / ${data.online}`} hint="Online boxes" />
        <Stat icon={CheckCircle2} label="Good" value={data.rows.filter((r: any) => !r.sample && r.state === "good").length} tone="green" />
      </div>
      <Card title="Signal of each fibre box" subtitle="Light level reaching the box (Rx). −8 to −25 dBm is healthy. A line that keeps dropping usually needs a dirty connector cleaned or a bend/splice fixed."
        action={can("network.manage") ? <Button size="sm" variant="outline" loading={busy} onClick={checkNow}>Read the next 20 now</Button> : null}>
        <div className="mb-3 flex flex-wrap items-center gap-3">
          <Select aria-label="Show" value={show} onChange={(e) => setShow(e.target.value)} options={[{ value: "problems", label: "Problems only" }, { value: "all", label: "Everything" }, { value: "weak", label: "Weak" }, { value: "weakening", label: "Getting weaker" }, { value: "unknown", label: "Not read yet" }]} />
          {sampleCount > 0 && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={samples} onChange={(e) => setSamples(e.target.checked)} />Show {sampleCount} sample box{sampleCount === 1 ? "" : "es"}</label>}
        </div>
        <Table noDetails rows={rows} empty={show === "problems" ? "No weak or weakening lines." : "Nothing here."}
          columns={[{ key: "serial", label: "Box", render: (r: any) => <span className="flex items-center gap-1.5 font-mono text-xs">{r.serial}{r.sample && <Badge tone="violet">Sample</Badge>}</span> },
            { key: "customer", label: "Customer", render: (r: any) => (r.account ? `${r.account} · ${r.customer}` : "—") }, { key: "olt", label: "OLT / port", render: (r: any) => [r.olt, r.port].filter(Boolean).join(" · ") || "—" },
            { key: "rx_power", label: "Signal", render: (r: any) => (r.rx_power == null ? "—" : <b>{r.rx_power} dBm</b>) },
            { key: "was", label: "2+ weeks ago", render: (r: any) => (r.was == null ? "—" : `${r.was} dBm${r.drop ? ` (${r.drop > 0 ? "−" : "+"}${Math.abs(r.drop)})` : ""}`) },
            { key: "trend", label: "Last readings", render: (r: any) => <span className="text-xs text-slate-500">{r.trend.join(" → ") || "—"}</span> },
            { key: "state", label: "State", render: (r: any) => <Badge tone={SIG[r.state][0]}>{SIG[r.state][1]}</Badge> },
            { key: "read_at", label: "Read", render: (r: any) => (r.read_at ? dt(r.read_at) : "—") }]} />
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ uptime report
export function UptimeReport() {
  const [days, setDays] = useState("7");
  const [samples, setSamples] = useState(false);
  const { data, error, reload } = useApi<any>(`/ops/device-care/uptime/?days=${days}`, [days]);
  if (error) return <ErrorState error={error} retry={reload} />;
  const rows = (data?.rows ?? []).filter((r: any) => samples || !r.sample).map((r: any) => ({ ...r, id: `${r.kind}-${r.id}` }));
  const sampleCount = (data?.rows ?? []).filter((r: any) => r.sample).length;
  const tone = (u: number | null) => (u == null ? "slate" : u >= 99.5 ? "green" : u >= 97 ? "amber" : "red");
  return (
    <div className="space-y-4" data-testid="uptime">
      <PageHeader title="Uptime report" subtitle="How much of the time each router and Starlink dish was working, from every status change NetPilot recorded. Worst first."
        actions={<Select aria-label="Period" value={days} onChange={(e) => setDays(e.target.value)} options={[{ value: "1", label: "Last 24 hours" }, { value: "7", label: "Last 7 days" }, { value: "30", label: "Last 30 days" }, { value: "90", label: "Last 90 days" }]} />} />
      {!data ? <Loading /> : <>
        <div className="grid gap-4 sm:grid-cols-3">
          <Stat icon={Activity} label="Average uptime" value={data.average == null ? "—" : `${data.average}%`} tone={tone(data.average)} hint="Real devices" />
          <Stat icon={AlertTriangle} label="Outages" value={rows.filter((r: any) => !r.sample).reduce((a: number, r: any) => a + r.outages, 0)} tone="amber" />
          <Stat icon={Clock} label="Tracking since" value={data.tracking_since ? new Date(data.tracking_since).toLocaleDateString("en-KE", { day: "numeric", month: "short" }) : "Today"} hint="Uptime builds up from here" />
        </div>
        <Card>
          {sampleCount > 0 && <label className="mb-3 flex items-center gap-2 text-sm"><input type="checkbox" checked={samples} onChange={(e) => setSamples(e.target.checked)} />Show {sampleCount} sample device{sampleCount === 1 ? "" : "s"}</label>}
          <Table noDetails rows={rows} empty="No routers or dishes yet."
            columns={[{ key: "name", label: "Device", render: (r: any) => <span className="flex items-center gap-1.5">{r.name}{r.sample && <Badge tone="violet">Sample</Badge>}</span> },
              { key: "kind", label: "Type", render: (r: any) => (r.kind === "starlink" ? "Starlink dish" : "MikroTik router") }, { key: "site", label: "Site", render: (r: any) => r.site || "—" },
              { key: "uptime", label: "Uptime", render: (r: any) => (r.uptime == null ? <span className="text-xs text-slate-500">Not enough data yet</span> : <Badge tone={tone(r.uptime)}>{r.uptime}%</Badge>) },
              { key: "down_seconds", label: "Down for", render: (r: any) => span(r.down_seconds) }, { key: "outages", label: "Outages" },
              { key: "longest_seconds", label: "Longest", render: (r: any) => (r.outages ? span(r.longest_seconds) : "—") },
              { key: "tracked_from", label: "Measured from", render: (r: any) => (r.full_period ? "Whole period" : dt(r.tracked_from)) }]} />
        </Card>
      </>}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ spare parts
function Spares() {
  const { can } = useAuth();
  const toast = useToast();
  const { data, error, reload } = useApi<any>("/ops/device-care/spares/");
  const stock = useApi<any>("/coverage/inventory/?page_size=200&status=in_stock");
  const [edit, setEdit] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  const save = async () => {
    setBusy(true);
    const body = { kind: edit.kind, model: edit.model, keep: Number(edit.keep) || 0, in_stock: Number(edit.in_stock) || 0, stock_item: edit.stock_item ? Number(edit.stock_item) : null, notes: edit.notes || "" };
    try { await (edit.plan_id ? patch(`/ops/spare-plans/${edit.plan_id}/`, body) : post("/ops/spare-plans/", body)); toast("Saved", "success"); setEdit(null); reload(); }
    catch (e) { toast(err(e), "error"); }
    setBusy(false);
  };
  const items = (stock.data?.results ?? stock.data ?? []) as any[];
  return (
    <div className="space-y-4" data-testid="spares">
      <div className="grid gap-4 sm:grid-cols-3">
        <Stat icon={AlertTriangle} label="Models short of spares" value={data.short_models} tone={data.short_models ? "red" : "green"} hint={data.short_units ? `${data.short_units} unit${data.short_units === 1 ? "" : "s"} to buy` : "All covered"} />
        <Stat icon={Package} label="Models in use" value={data.rows.filter((r: any) => r.in_use).length} />
        <Stat icon={AlertTriangle} label="Devices with no serial number" value={data.missing_serials} tone={data.missing_serials ? "amber" : "green"} hint="See the Equipment list tab" />
      </div>
      {data.missing_models > 0 && <p className="rounded-xl bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:bg-amber-500/10 dark:text-amber-200">{data.missing_models} device{data.missing_models === 1 ? " has" : "s have"} no model written down, so {data.missing_models === 1 ? "it isn't" : "they aren't"} counted here. Add the model on the device (see the Equipment list tab).</p>}
      <Card title="Spares to keep" subtitle="One spare per few devices in use is suggested (routers, dishes and OLTs: 1 per 5; access points: 1 per 10; customer boxes: 1 per 20). Set your own number and what's on the shelf — or link a Stock & assets item so the count updates itself.">
        <Table noDetails rows={data.rows.map((r: any) => ({ ...r, id: `${r.kind}:${r.model}` }))} empty="No real devices yet — spares appear once you add your equipment."
          columns={[{ key: "model", label: "Model", render: (r: any) => <b>{r.model}</b> }, { key: "type", label: "Type" }, { key: "in_use", label: "In use" },
            { key: "sites", label: "Where", render: (r: any) => <span className="text-xs text-slate-500">{r.sites.join(", ") || "—"}</span> },
            { key: "keep", label: "Keep", render: (r: any) => <>{r.keep}{!r.planned && <span className="block text-xs text-slate-400">suggested</span>}</> },
            { key: "in_stock", label: "On the shelf", render: (r: any) => <>{r.in_stock}{r.stock_item_name && <span className="block text-xs text-slate-400">from Stock: {r.stock_item_name}</span>}</> },
            { key: "short", label: "State", render: (r: any) => (r.short ? <Badge tone="red">Buy {r.short}</Badge> : <Badge tone="green">Covered</Badge>) },
            { key: "act", label: "", render: (r: any) => can("network.manage") ? <Button size="sm" variant="outline" onClick={() => setEdit({ ...r, stock_item: r.stock_item ?? "" })}>Set spares</Button> : null }]} />
      </Card>
      <Modal open={!!edit} onClose={() => setEdit(null)} title={`Spares for ${edit?.model}`}>
        {edit && <div className="space-y-3">
          <p className="text-sm text-slate-500">{edit.in_use} in use · suggested {edit.suggested}</p>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Keep on the shelf"><Input type="number" min={0} value={edit.keep} onChange={(e) => setEdit({ ...edit, keep: e.target.value })} aria-label="Keep" /></Field>
            <Field label="On the shelf now" hint={edit.stock_item ? "Read from the Stock item below" : undefined}><Input type="number" min={0} disabled={!!edit.stock_item} value={edit.in_stock} onChange={(e) => setEdit({ ...edit, in_stock: e.target.value })} aria-label="In stock" /></Field>
          </div>
          <Field label="Count it from Stock & assets (optional)"><Select aria-label="Stock item" value={String(edit.stock_item || "")} onChange={(e) => setEdit({ ...edit, stock_item: e.target.value })}
            options={[{ value: "", label: "No — I'll type the count" }, ...items.map((i: any) => ({ value: String(i.id), label: `${i.name}${i.sku ? ` (${i.sku})` : ""} · ${i.quantity} in stock` }))]} /></Field>
          <Field label="Notes"><Input value={edit.notes} onChange={(e) => setEdit({ ...edit, notes: e.target.value })} placeholder="e.g. order from supplier X, 2 weeks delivery" aria-label="Notes" /></Field>
          <div className="flex gap-2"><Button onClick={save} loading={busy}>Save</Button><Button variant="outline" onClick={() => setEdit(null)}>Cancel</Button></div>
        </div>}
      </Modal>
    </div>
  );
}

const EDITABLE = ["router", "starlink", "access_point", "olt", "customer_router"];

function Equipment() {
  const { can } = useAuth();
  const toast = useToast();
  const { data, error, reload } = useApi<any[]>("/ops/device-care/equipment/");
  const [kind, setKind] = useState("");
  const [q, setQ] = useState("");
  const [samples, setSamples] = useState(false);
  const [edit, setEdit] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  const types = Array.from(new Map(data.map((e) => [e.kind, e.type])).entries());
  const rows = data.filter((e) => (samples || !e.sample) && (!kind || e.kind === kind)
    && (!q || `${e.name} ${e.model} ${e.serial} ${e.site}`.toLowerCase().includes(q.toLowerCase()))).map((e) => ({ ...e, id: `${e.kind}-${e.id}`, pk: e.id }));
  const sampleCount = data.filter((e) => e.sample).length;
  const save = async () => {
    setBusy(true);
    try { await post("/ops/device-care/serial/", { kind: edit.kind, id: edit.pk, serial: edit.serial }); toast("Serial number saved", "success"); setEdit(null); reload(); }
    catch (e) { toast(err(e), "error"); }
    setBusy(false);
  };
  return (
    <Card title="Equipment list" subtitle="Every device with its model, serial number and site — handy for warranty claims, insurance and knowing what to stock.">
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <Input placeholder="Search name, model, serial, site" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search equipment" className="max-w-xs" />
        <Select aria-label="Type" value={kind} onChange={(e) => setKind(e.target.value)} options={[{ value: "", label: "Type: all" }, ...types.map(([k, l]) => ({ value: k, label: l }))]} />
        {sampleCount > 0 && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={samples} onChange={(e) => setSamples(e.target.checked)} />Show {sampleCount} sample device{sampleCount === 1 ? "" : "s"}</label>}
      </div>
      <Table noDetails rows={rows} empty="No devices."
        columns={[{ key: "name", label: "Device", render: (e: any) => <span className="flex items-center gap-1.5">{e.name}{e.sample && <Badge tone="violet">Sample</Badge>}</span> }, { key: "type", label: "Type" },
          { key: "model", label: "Model" }, { key: "serial", label: "Serial number", render: (e: any) => (e.serial ? <span className="font-mono text-xs">{e.serial}</span> : <Badge tone="amber">Missing</Badge>) },
          { key: "site", label: "Site", render: (e: any) => e.site || "—" }, { key: "added", label: "Added", render: (e: any) => dt(e.added) },
          { key: "act", label: "", render: (e: any) => (can("network.manage") && EDITABLE.includes(e.kind) ? <Button size="sm" variant="outline" onClick={() => setEdit({ ...e })}>{e.serial ? "Change serial" : "Add serial"}</Button> : null) }]} />
      <Modal open={!!edit} onClose={() => setEdit(null)} title={`Serial number of ${edit?.name}`}>
        {edit && <div className="space-y-3">
          <Field label="Serial number" hint="Printed on the sticker under or behind the device"><Input value={edit.serial} onChange={(e) => setEdit({ ...edit, serial: e.target.value })} aria-label="Serial number" /></Field>
          <div className="flex gap-2"><Button onClick={save} loading={busy}>Save</Button><Button variant="outline" onClick={() => setEdit(null)}>Cancel</Button></div>
        </div>}
      </Modal>
    </Card>
  );
}

export function SpareParts() {
  return <TabbedPage title="Spare parts" subtitle="What you have in the field, and the spares to keep so a broken device can be swapped the same day."
    tabs={[{ value: "spares", label: "Spares", render: () => <Spares /> }, { value: "equipment", label: "Equipment list", render: () => <Equipment /> }]} />;
}
