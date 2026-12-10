"use client";
/**
 * Every router installed at customers' homes: live status from their 1-minute check-ins, and the controls —
 * switch a router's internet off/on (overrides payments until switched back), restart, register and set up.
 */
import { Copy, Download, Plus, Power, PowerOff, RefreshCw, Router as RouterIcon, Search, ShieldCheck, Wifi, WifiOff } from "lucide-react";
import { useState } from "react";
import { post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { Alert, Badge, Button, Card, ErrorState, Field, Input, Loading, Modal, PageHeader, SecretScript, Select, Stat, Table, useToast } from "./ui";

function ago(v?: string | null) {
  if (!v) return "never";
  const s = Math.max(0, Math.round((Date.now() - new Date(v).getTime()) / 1000));
  if (s < 90) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
}
function uptime(sec?: number | null) {
  if (sec == null) return "—";
  const d = Math.floor(sec / 86400), h = Math.floor((sec % 86400) / 3600), m = Math.floor((sec % 3600) / 60);
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`;
}
function statusOf(r: any): { label: string; tone: string } {
  if (r.state === "retired") return { label: "Retired", tone: "slate" };
  if (!r.admin_enabled) return { label: "Switched off", tone: "red" };
  if (r.state === "in_stock") return { label: "In stock", tone: "slate" };
  if (r.state === "assigned") return { label: "Waiting for setup", tone: "amber" };
  return r.online ? { label: "Online", tone: "green" } : { label: "Offline", tone: "red" };
}

export default function CustomerRoutersBoard() {
  const toast = useToast();
  const { can } = useAuth();
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const params = new URLSearchParams({ page_size: "200" });
  if (["online", "offline", "off"].includes(status)) params.set("status", status);
  if (["in_stock", "assigned", "retired"].includes(status)) params.set("state", status);
  if (search) params.set("search", search);
  const list = useApi<any>(`/network/customer-routers/?${params}`);
  const sum = useApi<any>("/network/customer-routers/summary/");
  const reload = () => { list.reload(); sum.reload(); };

  const [reg, setReg] = useState(false);
  const [form, setForm] = useState({ serial_number: "", mac_address: "", model: "", label: "" });
  const [boot, setBoot] = useState<any>(null);
  const [offFor, setOffFor] = useState<any>(null);
  const [reason, setReason] = useState("");
  const [assignFor, setAssignFor] = useState<any>(null);
  const [acct, setAcct] = useState("");

  const act = async (fn: () => Promise<any>, ok: string) => {
    try { const r = await fn(); toast(r?.detail || ok, "success"); reload(); return r; } catch (x: any) { toast(x.message, "error"); }
  };
  const register = async (e: React.FormEvent) => {
    e.preventDefault();
    const r = await act(() => post("/network/customer-routers/register/", form), "Router registered");
    if (r) { setReg(false); setForm({ serial_number: "", mac_address: "", model: "", label: "" }); setBoot(r); }
  };
  const [keyFor, setKeyFor] = useState<any>(null);
  const newKey = async (r: any) => {
    setKeyFor(null);
    const res = await act(() => post(`/network/customer-routers/${r.id}/setup-key/`, {}), "New setup key issued");
    if (res) setBoot(res);
  };
  const switchOff = async (e: React.FormEvent) => {
    e.preventDefault();
    const r = await act(() => post(`/network/customer-routers/${offFor.id}/switch/`, { on: false, reason }), "Router switched off — the customer's internet is blocked");
    if (r) { setOffFor(null); setReason(""); }
  };
  const assign = async (e: React.FormEvent) => {
    e.preventDefault();
    const r = await act(() => post(`/network/customer-routers/${assignFor.id}/assign/`, { account_number: acct }), "Router assigned");
    if (r) { setAssignFor(null); setAcct(""); }
  };
  const copy = (t: string) => { navigator.clipboard?.writeText(t).then(() => toast("Copied", "success")).catch(() => toast("Copy failed — select the text instead", "error")); };
  const download = (t: string, name: string) => {
    const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([t], { type: "text/plain" })); a.download = name; a.click(); URL.revokeObjectURL(a.href);
  };

  const s = sum.data ?? {};
  const rows: any[] = list.data?.results ?? [];
  const canControl = can("network.provision");
  const canManage = can("network.manage");

  return (
    <div className="space-y-6">
      <PageHeader title="Customer routers" subtitle="Every router installed at customers' homes. They report in every minute; switch one off to block that customer's internet until you switch it back on."
        actions={canManage && <Button onClick={() => setReg(true)}><Plus className="h-4 w-4" />Register router</Button>} />

      <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5">
        <button className="text-left" onClick={() => setStatus("online")}><Stat label="Online" value={s.online ?? "—"} icon={Wifi} tone="green" /></button>
        <button className="text-left" onClick={() => setStatus("offline")}><Stat label="Offline" value={s.offline ?? "—"} icon={WifiOff} tone="red" hint="No check-in for 3+ min" /></button>
        <button className="text-left" onClick={() => setStatus("off")}><Stat label="Switched off" value={s.switched_off ?? "—"} icon={PowerOff} tone="slate" /></button>
        <button className="text-left" onClick={() => setStatus("assigned")}><Stat label="Waiting for setup" value={s.waiting_setup ?? "—"} icon={RefreshCw} tone="amber" /></button>
        <button className="text-left" onClick={() => setStatus("in_stock")}><Stat label="In stock" value={s.in_stock ?? "—"} icon={RouterIcon} tone="blue" /></button>
      </div>

      <Card title="Routers" action={
        <div className="flex flex-wrap gap-2">
          <form onSubmit={(e) => { e.preventDefault(); setSearch(q); }} className="flex gap-2" data-no-edit-pause>
            <Input aria-label="Search routers" placeholder="Customer, account or serial" value={q} onChange={(e) => setQ(e.target.value)} />
            <Button type="submit" variant="outline" aria-label="Search"><Search className="h-4 w-4" /></Button>
          </form>
          <Select aria-label="Show" value={status} onChange={(e) => setStatus(e.target.value)} options={[
            { value: "", label: "All routers" }, { value: "online", label: "Online" }, { value: "offline", label: "Offline" },
            { value: "off", label: "Switched off" }, { value: "assigned", label: "Waiting for setup" }, { value: "in_stock", label: "In stock" }, { value: "retired", label: "Retired" }]} />
        </div>}>
        {list.error ? <ErrorState error={list.error} retry={list.reload} /> : list.loading && !list.data ? <Loading /> : (
          <Table rows={rows} empty="No customer routers yet. Register one to get started." columns={[
            { key: "customer", label: "Customer", render: (r: any) => r.customer_name ? <div><div className="font-medium">{r.customer_name}</div><div className="font-mono text-xs text-slate-500">{r.account_number}{r.plan ? ` · ${r.plan}` : ""}{r.plan_status && r.plan_status !== "active" ? ` · ${r.plan_status.replace(/_/g, " ")}` : ""}</div></div> : <span className="text-slate-400">Not assigned</span> },
            { key: "router", label: "Router", render: (r: any) => <div><div>{r.model || r.board || "Router"}</div><div className="font-mono text-xs text-slate-500">{r.serial_number}</div></div> },
            { key: "status", label: "Status", render: (r: any) => { const st = statusOf(r); return <div><Badge tone={st.tone}>{st.label}</Badge>{!r.admin_enabled && r.switch_reason && <div className="mt-1 max-w-[180px] text-xs text-slate-500" title={`${r.switched_by_name ?? ""} ${dt(r.switched_at)}`}>{r.switch_reason}</div>}</div>; } },
            { key: "last_seen_at", label: "Last check-in", render: (r: any) => <span title={dt(r.last_seen_at)}>{r.state === "active" ? ago(r.last_seen_at) : "—"}</span> },
            { key: "health", label: "Internet · Wi-Fi", render: (r: any) => r.state === "active" && r.last_seen_at ? <span className="text-sm">{r.internet_up ? "Up" : <span className="text-red-600">Down</span>} · {r.wifi_clients ?? 0} device{r.wifi_clients === 1 ? "" : "s"}</span> : "—" },
            { key: "uptime", label: "Running for", render: (r: any) => r.state === "active" ? uptime(r.uptime_seconds) : "—" },
            { key: "load", label: "CPU · free memory", render: (r: any) => r.cpu_load != null ? `${Math.round(r.cpu_load)}% · ${r.free_memory_mb ?? "—"} MB` : "—" },
            { key: "firmware", label: "Firmware", render: (r: any) => r.firmware || "—" },
            { key: "actions", label: "", render: (r: any) => (
              <div className="flex flex-wrap justify-end gap-1.5">
                {canControl && r.state !== "retired" && r.state !== "in_stock" && (r.admin_enabled
                  ? <Button size="sm" variant="outline" onClick={() => setOffFor(r)} aria-label={`Switch off ${r.serial_number}`}><PowerOff className="h-4 w-4" />Turn off</Button>
                  : <Button size="sm" onClick={() => act(() => post(`/network/customer-routers/${r.id}/switch/`, { on: true }), "Router switched back on")} aria-label={`Switch on ${r.serial_number}`}><Power className="h-4 w-4" />Turn on</Button>)}
                {canControl && r.state === "active" && r.admin_enabled && <Button size="sm" variant="outline" disabled={r.pending_restart} onClick={() => act(() => post(`/network/customer-routers/${r.id}/restart/`, {}), "Restart requested")}><RefreshCw className="h-4 w-4" />{r.pending_restart ? "Restarting…" : "Restart"}</Button>}
                {canManage && r.state !== "retired" && !r.customer_name && <Button size="sm" variant="outline" onClick={() => setAssignFor(r)}>Assign</Button>}
                {canManage && r.state !== "retired" && <Button size="sm" variant="ghost" onClick={() => (r.state === "active" ? setKeyFor(r) : newKey(r))}>Setup key</Button>}
              </div>) },
          ]} />
        )}
      </Card>

      <Modal open={reg} onClose={() => setReg(false)} title="Register a customer router">
        <form onSubmit={register} className="space-y-3">
          <p className="text-sm text-slate-500">Do this in the store before the router goes out. Only registered routers can ever get internet settings.</p>
          <Field label="Serial number" hint="On the label under the router"><Input required value={form.serial_number} onChange={(e) => setForm({ ...form, serial_number: e.target.value })} /></Field>
          <Field label="ether1 MAC address" hint="Also on the label. Recommended: a router with another MAC is refused."><Input value={form.mac_address} placeholder="48:8F:5A:12:34:56" onChange={(e) => setForm({ ...form, mac_address: e.target.value })} /></Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Model"><Input value={form.model} placeholder="hAP ax2" onChange={(e) => setForm({ ...form, model: e.target.value })} /></Field>
            <Field label="Label (optional)"><Input value={form.label} onChange={(e) => setForm({ ...form, label: e.target.value })} /></Field>
          </div>
          <Button type="submit">Register and get setup script</Button>
        </form>
      </Modal>

      <Modal open={!!boot} onClose={() => setBoot(null)} title={`Setup script for ${boot?.router?.serial_number ?? ""}`} wide>
        <Alert tone="warning" className="mb-3"><ShieldCheck className="mr-1 inline h-4 w-4" />Shown <b>once</b>. Paste it into this router (Winbox → New Terminal) in the store. It holds a one-time key: the router can only use it for the customer it's assigned to, after they've paid. If it's lost, issue a new setup key.</Alert>
        <div data-testid="bootstrap"><SecretScript text={boot?.bootstrap} className="max-h-72 overflow-auto rounded-xl bg-slate-950 p-3 text-xs text-emerald-200" /></div>
        <div className="mt-3 flex gap-2">
          <Button onClick={() => copy(boot?.bootstrap)}><Copy className="h-4 w-4" />Copy</Button>
          <Button variant="outline" onClick={() => download(boot?.bootstrap, `netpilot-setup-${boot?.router?.serial_number}.rsc`)}><Download className="h-4 w-4" />Download</Button>
        </div>
        <ol className="mt-4 list-decimal space-y-1 pl-5 text-sm text-slate-600 dark:text-slate-300">
          <li>Paste this into the router, then give it to the technician.</li>
          <li>The technician enters the serial and the customer's account number in their app (or you use <b>Assign</b> here).</li>
          <li>At the customer's home, plug port 1 (ether1) into the NetPilot line. Once the customer has paid, the router sets itself up and appears here as <b>Online</b>.</li>
        </ol>
      </Modal>

      <Modal open={!!offFor} onClose={() => setOffFor(null)} title={`Turn off ${offFor?.customer_name ?? offFor?.serial_number ?? ""}'s router`}>
        <form onSubmit={switchOff} className="space-y-3">
          <Alert tone="warning">This blocks the customer's internet at once and keeps it blocked — even if they pay or renew — until someone turns it back on. Their Wi-Fi switches off too.</Alert>
          <Field label="Reason (recorded)"><Input required value={reason} maxLength={200} placeholder="e.g. Equipment not returned, abuse report, customer request" onChange={(e) => setReason(e.target.value)} /></Field>
          <Button type="submit" variant="danger"><PowerOff className="h-4 w-4" />Turn off</Button>
        </form>
      </Modal>

      <Modal open={!!keyFor} onClose={() => setKeyFor(null)} title={`New setup key for ${keyFor?.serial_number ?? ""}?`}>
        <p className="text-sm text-slate-600 dark:text-slate-300">This router is set up and working. A new key stops its current setup until it sets itself up again — use it after a factory reset or if you suspect a copy.</p>
        <div className="mt-4 flex gap-2"><Button onClick={() => newKey(keyFor)}>Issue new key</Button><Button variant="outline" onClick={() => setKeyFor(null)}>Cancel</Button></div>
      </Modal>

      <Modal open={!!assignFor} onClose={() => setAssignFor(null)} title={`Assign ${assignFor?.serial_number ?? ""} to a customer`}>
        <form onSubmit={assign} className="space-y-3">
          <Field label="Customer account number"><Input required value={acct} placeholder="NP26…" onChange={(e) => setAcct(e.target.value)} /></Field>
          <p className="text-sm text-slate-500">The router only gets settings once this customer's plan is paid.</p>
          <Button type="submit">Assign</Button>
        </form>
      </Modal>
    </div>
  );
}
