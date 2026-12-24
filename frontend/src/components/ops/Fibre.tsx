"use client";
/** Fibre boxes (ONU): find new boxes on the OLT, authorise them ON THE OLT (port, ONU number, VLAN, customer),
 *  restart, read signal, remove. Every job shows the exact lines sent and what the OLT answered. */
import { useEffect, useState } from "react";
import { RefreshCw, Search } from "lucide-react";
import ResourcePage, { dateCol } from "@/components/ResourcePage";
import { confirmAction } from "@/components/Dialogs";
import { Alert, Badge, Button, Card, Field, Input, Modal, Select, useToast } from "@/components/ui";
import { api, post, results } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useApi } from "@/lib/hooks";

const err = (e: any) => e?.message || "Something went wrong";
const STATUS: Record<string, { label: string; tone: string }> = {
  online: { label: "Online", tone: "green" }, offline: { label: "Offline", tone: "red" }, los: { label: "Fibre cut (LOS)", tone: "red" },
  waiting: { label: "Waiting to be authorised", tone: "amber" } };
const JOB: Record<string, { label: string; tone: string }> = { waiting: { label: "working…", tone: "blue" }, done: { label: "done", tone: "green" }, failed: { label: "failed", tone: "red" } };

function signal(v: any) {
  if (v == null) return "—";
  const tone = v < -27 ? "text-red-600" : v < -24 ? "text-amber-600" : "text-emerald-600";
  const word = v < -27 ? "weak" : v < -24 ? "fair" : "good";
  return <span className={tone}>{v} dBm <span className="text-xs">({word})</span></span>;
}

function CustomerSearch({ value, onChange }: { value: string; onChange: (id: string, label: string) => void }) {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<any[]>([]);
  useEffect(() => {
    if (q.trim().length < 2) { setRows([]); return; }
    const t = setTimeout(() => api(`/customers/customers/?search=${encodeURIComponent(q.trim())}&page_size=8`).then((d: any) => setRows(results(d))).catch(() => setRows([])), 250);
    return () => clearTimeout(t);
  }, [q]);
  return (<div className="relative">
    <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder={value ? "Customer chosen — type to change" : "Account number, name or phone"} />
    {rows.length > 0 && <ul className="absolute z-20 mt-1 max-h-56 w-full overflow-auto rounded-xl border border-slate-200 bg-white shadow-lg dark:border-white/10 dark:bg-slate-900">
      {rows.map((c) => <li key={c.id}><button type="button" className="w-full px-3 py-2 text-left text-sm hover:bg-slate-100 dark:hover:bg-white/5"
        onClick={() => { onChange(String(c.id), `${c.account_number} · ${c.name}`); setQ(`${c.account_number} · ${c.name}`); setRows([]); }}>{c.account_number} · {c.name}</button></li>)}
    </ul>}
  </div>);
}

export function OnuPage() {
  const toast = useToast();
  const { can } = useAuth();
  const provision = can("network.provision") || can("network.manage");
  const [k, setK] = useState(0);
  const olts = useApi<any>("/ops/olts/?page_size=200");
  const [auth, setAuth] = useState<any>(null);
  const [f, setF] = useState<any>({});
  const [lines, setLines] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [out, setOut] = useState<any>(null);
  const [add, setAdd] = useState(false);
  const [newSn, setNewSn] = useState({ serial: "", olt: "", port: "" });
  const [findOlt, setFindOlt] = useState("");
  const reload = () => setK(k + 1);
  useEffect(() => { const t = setInterval(() => setK((x) => x + 1), 20000); return () => clearInterval(t); }, []);

  const oltList = results<any>(olts.data);
  const onOlt = (o: any) => !!o.olt || oltList.some((x) => x.name === o.olt_name) || (o.is_demo && !o.olt);  // boxes with no OLT can't be reached
  const openAuth = (o: any) => {
    const olt = oltList.find((x) => x.id === o.olt) || oltList.find((x) => x.name === o.olt_name) || oltList[0];
    setF({ olt: olt?.id ? String(olt.id) : "", port: o.port || "", onu_id: o.onu_id ?? "", vlan: o.vlan ?? olt?.default_vlan ?? 100,
      mode: o.mode || "bridge", onu_type: o.onu_type || o.model || "", customer: o.customer ? String(o.customer) : "", customerLabel: o.customer_name || "" });
    setLines(null); setAuth(o);
  };
  const body = () => ({ job: "authorize", olt: f.olt, port: f.port, onu_id: f.onu_id, vlan: f.vlan, mode: f.mode, onu_type: f.onu_type, customer: f.customer || null });
  const previewLines = async () => { try { const r = await post(`/ops/onus/${auth.id}/job/`, { ...body(), preview: true }); setLines(r.lines); } catch (e) { toast(err(e), "error"); } };
  const runAuth = async () => {
    setBusy(true);
    try { const r = await post(`/ops/onus/${auth.id}/job/`, body()); setAuth(null); setOut({ title: `Authorise ${auth.serial}`, ...r }); reload(); }
    catch (e) { toast(err(e), "error"); }
    setBusy(false);
  };
  const job = async (o: any, j: string, ask?: string) => {
    if (ask && !(await confirmAction(ask))) return;
    try { const r = await post(`/ops/onus/${o.id}/job/`, { job: j }); setOut({ title: `${o.serial}`, ...r }); reload(); }
    catch (e) { toast(err(e), "error"); }
  };
  const findNew = async (olt: any) => {
    try { const r = await post(`/ops/olts/${olt.id}/find-new/`); setOut({ title: `New boxes on ${olt.name}`, ...r }); reload(); }
    catch (e) { toast(err(e), "error"); }
  };
  const addBox = async () => {
    try { await post("/ops/onus/", { serial: newSn.serial.trim().toUpperCase(), olt: newSn.olt || null, olt_name: oltList.find((x) => String(x.id) === newSn.olt)?.name || "", port: newSn.port, status: "waiting" });
      setAdd(false); setNewSn({ serial: "", olt: "", port: "" }); toast("Box added — now press Authorise", "success"); reload(); }
    catch (e) { toast(err(e), "error"); }
  };

  return (<div className="space-y-4">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <p className="max-w-2xl text-sm text-slate-500">Authorise, restart, read the signal of and remove customers' fibre boxes — directly on your OLT. Each job shows exactly what was sent and what the OLT answered.</p>
      <div className="flex flex-wrap gap-2">
        {provision && oltList.length > 1 && <Select aria-label="OLT to search" className="w-48" value={findOlt} onChange={(e) => setFindOlt(e.target.value)}
          options={oltList.map((o) => ({ value: String(o.id), label: o.name }))} placeholder="Choose OLT" />}
        {provision && oltList.length > 0 && <Button onClick={() => { const o = oltList.length === 1 ? oltList[0] : oltList.find((x) => String(x.id) === findOlt); if (o) findNew(o); else toast("Choose the OLT first", "error"); }}>
          <Search className="h-4 w-4" />Find new boxes</Button>}
        {provision && <Button variant="outline" onClick={() => setAdd(true)}>Add box by serial</Button>}
        {can("network.manage") && <Button variant="outline" onClick={async () => { try { const r = await post("/ops/onus/sync/"); toast(`${r.count} boxes (${r.mode})`, "success"); reload(); } catch (e) { toast(err(e), "error"); } }}><RefreshCw className="h-4 w-4" />Refresh from SmartOLT</Button>}
        <Button variant="outline" href="/admin/devices/guide#onu">How to install a fibre box</Button>
      </div>
    </div>
    {olts.data && oltList.length === 0 && <Alert tone="warning">Add your OLT first (Devices → OLTs) — NetPilot configures the boxes through it.</Alert>}
    <ResourcePage key={k} title="Fibre boxes" endpoint="/ops/onus/" filters={[{ name: "status", label: "Status", options: [{ value: "online", label: "Online" }, { value: "offline", label: "Offline" }, { value: "los", label: "Fibre cut (no light)" }, { value: "waiting", label: "Waiting to be authorised" }] },
      { name: "olt", label: "OLT", optionsFrom: { endpoint: "/ops/olts/", label: "name" } }]}
      columns={[{ key: "serial", label: "Serial", render: (o: any) => <span className="font-mono text-xs">{o.serial}</span> },
        { key: "olt_label", label: "OLT", render: (o: any) => o.olt_label || o.olt_name || "—" },
        { key: "port", label: "Port / ONU", render: (o: any) => o.port ? <span className="font-mono text-xs">{o.port}{o.onu_id != null && `:${o.onu_id}`}</span> : "—" },
        { key: "status", label: "Status", render: (o: any) => <Badge tone={STATUS[o.status]?.tone}>{STATUS[o.status]?.label || o.status}</Badge> },
        { key: "rx_power", label: "Signal", render: (o: any) => signal(o.rx_power) },
        { key: "vlan", label: "VLAN" }, { key: "customer_name", label: "Customer" },
        { key: "fiber_node_name", label: "Fed from", render: (o: any) => o.fiber_node_name || <span className="text-slate-400">—</span> },
        { key: "job_state", label: "Last job", render: (o: any) => o.job_state ? <span title={o.job_detail}><Badge tone={JOB[o.job_state]?.tone}>{JOB[o.job_state]?.label || o.job_state}</Badge></span> : "—" },
        dateCol("job_at", "When")]}
      actions={[
        // Authorise only boxes that aren't on the OLT yet (an offline or cut box that has its ONU number is already authorised).
        { label: "Authorise on OLT", onClick: openAuth, show: (o: any) => provision && o.status === "waiting" },
        { label: "Read signal", onClick: (o: any) => job(o, "signal"), show: (o: any) => o.status !== "waiting" && onOlt(o) },
        { label: "Restart", onClick: (o: any) => job(o, "reboot", `Restart ${o.serial}? The customer is offline for about 2 minutes.`), show: (o: any) => provision && ["online", "offline"].includes(o.status) && onOlt(o) },
        { label: "Remove from OLT", onClick: (o: any) => job(o, "remove", `Remove ${o.serial} from the OLT? The customer loses internet until it is authorised again.`), show: (o: any) => provision && o.onu_id != null },
        { label: "Show last answer", onClick: (o: any) => setOut({ title: o.serial, detail: o.job_detail || "No job yet." }), show: (o: any) => !!o.job_detail },
        { label: "Set fibre point it's fed from", method: "patch", endpoint: (o: any) => `/ops/onus/${o.id}/`, show: () => can("network.manage"),
          prompt: { field: "fiber_node", label: "Distribution box / splitter feeding this box (used by the fibre cut finder)", optionsFrom: { endpoint: "/ops/fiber-nodes/", label: "name" } } },
      ]} />

    <Modal open={!!auth} onClose={() => setAuth(null)} title={`Authorise ${auth?.serial || ""} on the OLT`} wide>
      {auth && <div className="space-y-3">
        <div className="grid gap-3 md:grid-cols-2">
          <Field label="OLT"><Select value={f.olt} onChange={(e) => setF({ ...f, olt: e.target.value })} options={oltList.map((o) => ({ value: String(o.id), label: `${o.name} (${o.brand_label})` }))} placeholder="Choose OLT" /></Field>
          <Field label="PON port" hint="frame/slot/port, e.g. 0/1/3 (shown by 'Find new boxes')"><Input value={f.port} onChange={(e) => setF({ ...f, port: e.target.value })} placeholder="0/1/3" /></Field>
          <Field label="ONU number on that port" hint="The next free number, 1–128"><Input type="number" value={f.onu_id} onChange={(e) => setF({ ...f, onu_id: e.target.value })} /></Field>
          <Field label="Internet VLAN" hint="The VLAN your MikroTik serves PPPoE on"><Input type="number" value={f.vlan} onChange={(e) => setF({ ...f, vlan: e.target.value })} /></Field>
          <Field label="Mode"><Select value={f.mode} onChange={(e) => setF({ ...f, mode: e.target.value })} options={[{ value: "bridge", label: "Bridge — customer's Wi-Fi router dials PPPoE (recommended)" }, { value: "router", label: "Router — the ONU itself dials PPPoE" }]} /></Field>
          <Field label="ONU type (ZTE / SmartOLT)" hint="e.g. F660, ZTE-F601, HG8546M — ignored by Huawei"><Input value={f.onu_type} onChange={(e) => setF({ ...f, onu_type: e.target.value })} /></Field>
          <Field label="Customer" className="md:col-span-2"><CustomerSearch value={f.customer} onChange={(id, label) => setF({ ...f, customer: id, customerLabel: label })} />
            {f.customerLabel && <p className="mt-1 text-xs text-slate-500">Linked to {f.customerLabel}</p>}</Field>
        </div>
        {lines && <div><p className="label">These lines go to the OLT</p><pre className="max-h-64 overflow-auto rounded-lg bg-slate-900 p-3 text-xs text-slate-100">{lines.join("\n")}</pre></div>}
        <div className="flex flex-wrap gap-2"><Button variant="outline" onClick={previewLines}>Preview the lines</Button><Button loading={busy} onClick={runAuth}>Authorise now</Button></div>
      </div>}
    </Modal>

    <Modal open={add} onClose={() => setAdd(false)} title="Add a fibre box by serial">
      <div className="space-y-3">
        <Field label="Serial (on the box's label)"><Input value={newSn.serial} onChange={(e) => setNewSn({ ...newSn, serial: e.target.value })} placeholder="HWTC1A2B3C4D" /></Field>
        <Field label="OLT"><Select value={newSn.olt} onChange={(e) => setNewSn({ ...newSn, olt: e.target.value })} options={oltList.map((o) => ({ value: String(o.id), label: o.name }))} placeholder="Choose OLT" /></Field>
        <Field label="PON port (optional)"><Input value={newSn.port} onChange={(e) => setNewSn({ ...newSn, port: e.target.value })} placeholder="0/1/3" /></Field>
        <Button onClick={addBox} disabled={!newSn.serial}>Add</Button>
      </div>
    </Modal>

    <Modal open={!!out} onClose={() => setOut(null)} title={out?.title || ""} wide>
      {out && <div className="space-y-3">
        <Alert tone={out.state === "failed" ? "error" : out.state === "waiting" ? "info" : "success"}>{out.detail}</Alert>
        {out.lines?.length > 0 && <div><p className="label">Sent to the OLT</p><pre className="max-h-48 overflow-auto rounded-lg bg-slate-900 p-3 text-xs text-slate-100">{out.lines.join("\n")}</pre></div>}
        {out.output && <div><p className="label">The OLT answered</p><pre className="max-h-64 overflow-auto rounded-lg bg-slate-100 p-3 text-xs dark:bg-white/5">{out.output}</pre></div>}
        <Card><p className="text-xs text-slate-500">Behind Starlink, the site agent runs the job within a minute; the "Last job" column updates by itself.</p></Card>
      </div>}
    </Modal>
  </div>);
}
