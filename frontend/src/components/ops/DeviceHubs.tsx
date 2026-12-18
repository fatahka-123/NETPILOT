"use client";
/** OLTs (SNMP through the BNG router) and the Omada / Ruijie hubs (controller or cloud account, devices + import,
 *  hotspot portal setup, events). Everything they add shows up in Devices and is watched by NetPilot. */
import clsx from "clsx";
import Link from "next/link";
import { useState } from "react";
import { Check, Copy, Plus, RefreshCw } from "lucide-react";
import { Alert, Badge, Button, Card, ErrorState, Field, Input, Loading, Modal, PageHeader, Secret, Select, Stat, Table, Tabs, useToast } from "@/components/ui";
import { confirmAction } from "@/components/Dialogs";
import { api, get, patch, post, results } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const uptime = (s?: number | null) => { if (!s) return "—"; const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600); return d ? `${d}d ${h}h` : `${h}h ${Math.floor((s % 3600) / 60)}m`; };

function CopyBox({ text, label }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <div>
      {label && <p className="label">{label}</p>}
      <div className="flex items-start gap-2 rounded-lg bg-slate-900 p-3 font-mono text-xs text-slate-100">
        <pre className="flex-1 whitespace-pre-wrap break-all">{text}</pre>
        <button type="button" aria-label="Copy" onClick={() => { navigator.clipboard?.writeText(text); setDone(true); setTimeout(() => setDone(false), 1500); }}
          className="rounded p-1 text-slate-300 hover:bg-white/10">{done ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}</button>
      </div>
    </div>
  );
}

/* =================================================================== OLTs */
const BRANDS = [{ value: "vsol", label: "V-SOL" }, { value: "huawei", label: "Huawei" }, { value: "zte", label: "ZTE" }, { value: "tenda", label: "Tenda" }, { value: "hioso", label: "HiOSO" }, { value: "generic", label: "Generic" }];

export function OltsPage() {
  const { can } = useAuth();
  const manage = can("network.manage");
  const toast = useToast();
  const [f, setF] = useState({ name: "", router: "", lan: "" });
  const qs = new URLSearchParams({ ...(f.name && { search: f.name }), ...(f.router && { router: f.router }) }).toString();
  const list = useApi<any>(`/ops/olts/?page_size=200${qs ? `&${qs}` : ""}`, [qs]);
  const routers = useApi<any>("/network/routers/?page_size=200");
  const nodes = useApi<any>("/network/nodes/?page_size=200");
  const [open, setOpen] = useState(false);
  const empty = { name: "", brand: "vsol", router: "", target_host: "", internal_port: "161", external_port: "", snmp_version: "v2c", community: "", public_address: "", lan_ip: "", node: "",
    manage_via: "cli", cli_protocol: "telnet", cli_port: "23", cli_username: "", cli_password: "", enable_password: "", gpon_frame: "0", default_vlan: "100", line_profile: "", service_profile: "", gemport: "1", smartolt_olt_id: "" };
  const [editing, setEditing] = useState<any>(null);
  const [cmds, setCmds] = useState<any>(null);
  const [form, setForm] = useState<any>(empty);
  const [busy, setBusy] = useState(false);
  const [made, setMade] = useState<any>(null);
  const [info, setInfo] = useState<any>(null);
  const rows = results<any>(list.data).filter((o) => !f.lan || (o.lan_ip || "").includes(f.lan));
  const pickRouter = (id: string) => { const r = results<any>(routers.data).find((x) => String(x.id) === id); setForm({ ...form, router: id, target_host: form.target_host || "" , _routerHost: r?.host || "" }); };
  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true);
    const body: any = { ...form, internal_port: Number(form.internal_port) || 161, external_port: form.external_port ? Number(form.external_port) : null, node: form.node || null,
      cli_port: Number(form.cli_port) || 23, gpon_frame: Number(form.gpon_frame) || 0, default_vlan: Number(form.default_vlan) || 100, gemport: Number(form.gemport) || 1 };
    delete body._routerHost;
    for (const k of ["community", "cli_password", "enable_password"]) if (!body[k]) delete body[k];
    try {
      if (editing) { await patch(`/ops/olts/${editing.id}/`, body); toast("Saved", "success"); setOpen(false); setEditing(null); }
      else { const r = await post("/ops/olts/", body); setOpen(false); setForm(empty); setMade(r); }
      list.reload();
    }
    catch (err: any) { toast(err.message, "error"); }
    setBusy(false);
  };
  const act = async (o: any, what: "check" | "forward" | "new-community") => {
    try {
      const r = await post(`/ops/olts/${o.id}/${what}/`, {});
      if (what === "new-community") setMade({ ...o, community_once: r.community_once, olt_command: r.olt_command, forward_command: null });
      else if (what === "forward" && !r.done) setInfo({ title: `Forward SNMP on ${o.router_name}`, detail: r.detail, command: r.command });
      else toast(r.detail, "success");
      list.reload();
    } catch (e: any) { toast(e.message, "error"); list.reload(); }
  };
  const all = results<any>(list.data);
  return (
    <div className="space-y-6">
      <PageHeader title="OLTs" subtitle="Optical Line Terminals: watched over SNMP every 5 minutes, and used to authorise, restart and read your customers' fibre boxes."
        actions={<div className="flex gap-2"><Button variant="outline" href="/admin/devices/guide#olt">Install guide</Button><Button variant="outline" href="/admin/ops/olt">Fibre boxes (ONU)</Button>{manage && <Button onClick={() => { setForm(empty); setOpen(true); }} data-testid="add-olt"><Plus className="h-4 w-4" />Add OLT</Button>}</div>} />
      <div className="grid gap-4 sm:grid-cols-4">
        <Stat label="OLTs" value={all.length} tone="slate" /><Stat label="Answering" value={all.filter((o) => o.status === "online").length} tone="green" />
        <Stat label="Not answering" value={all.filter((o) => o.status === "offline").length} tone="red" />
        <Stat label="ONUs online" value={`${all.reduce((a, o) => a + (o.onus_online || 0), 0)} / ${all.reduce((a, o) => a + (o.onus_total || 0), 0)}`} tone="blue" />
      </div>
      <Card title="Filters">
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Name"><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="Filter name…" /></Field>
          <Field label="BNG (router)"><Select value={f.router} onChange={(e) => setF({ ...f, router: e.target.value })} placeholder="All routers" options={results<any>(routers.data).map((r) => ({ value: String(r.id), label: r.name }))} /></Field>
          <Field label="LAN IP"><Input value={f.lan} onChange={(e) => setF({ ...f, lan: e.target.value })} placeholder="Filter LAN IP…" /></Field>
        </div>
      </Card>
      <Card>
        {list.error ? <ErrorState error={list.error} retry={list.reload} /> : !list.data ? <Loading /> : (
          <Table rows={rows} noDetails empty="No OLTs yet. Add one to start watching it." columns={[
            { key: "name", label: "Name", render: (o: any) => <span><b>{o.name}</b>{o.sys_name && <span className="block text-xs text-slate-500">{o.sys_name}</span>}</span> },
            { key: "brand_label", label: "Brand" }, { key: "router_name", label: "BNG (router)" }, { key: "lan_ip", label: "LAN IP" },
            { key: "manage_label", label: "Configures boxes", render: (o: any) => o.manage_via === "none" ? <Badge>watch only</Badge> : o.manage_via === "smartolt" ? <Badge tone="blue">SmartOLT</Badge>
              : <span className="text-xs">{o.cli_protocol} :{o.cli_port}{!o.has_cli_password && <Badge tone="amber">no login</Badge>}</span> },
            { key: "onus", label: "ONUs", render: (o: any) => o.onus_total == null ? "—" : <Link className="link" href={`/admin/ops/olt?olt_name=${encodeURIComponent(o.name)}`}>{o.onus_online ?? "?"} / {o.onus_total} online</Link> },
            { key: "port", label: "SNMP port (internal → external)", render: (o: any) => <span className="font-mono text-xs">{o.internal_port} → {o.external_port ?? "—"}{o.forward_set_at && <Badge tone="green">forwarded</Badge>}</span> },
            { key: "status", label: "Status", render: (o: any) => <span title={o.last_error}><Badge tone={o.status === "online" ? "green" : o.status === "offline" ? "red" : "slate"}>{o.status === "online" ? "Answering" : o.status === "offline" ? "Not answering" : "Not checked"}</Badge></span> },
            { key: "uptime", label: "Uptime", render: (o: any) => uptime(o.uptime_seconds) },
            { key: "last_seen_at", label: "Last seen", render: (o: any) => dt(o.last_seen_at) },
            { key: "a", label: "", render: (o: any) => <div className="flex flex-wrap gap-1">
              <Button size="sm" variant="outline" onClick={() => act(o, "check")}>Check now</Button>
              {manage && <Button size="sm" variant="outline" onClick={() => act(o, "forward")}>Set port forward</Button>}
              {manage && <Button size="sm" variant="outline" onClick={async () => { if (await confirmAction(`Make a new SNMP community for ${o.name}? The OLT stops answering until you set the new one on it.`)) act(o, "new-community"); }}>New community</Button>}
              <Button size="sm" variant="outline" onClick={async () => { const r = await get(`/ops/olts/${o.id}/setup/`); setInfo({ title: `Set up ${o.name}`, command: r.forward_command, olt: r.olt_command }); }}>Setup help</Button>
              {manage && <Button size="sm" variant="outline" onClick={() => { setEditing(o); setForm({ ...empty, ...Object.fromEntries(Object.entries(o).filter(([k]) => k in empty).map(([k, v]) => [k, v == null ? "" : String(v)])), community: "", cli_password: "", enable_password: "" }); setOpen(true); }}>Edit</Button>}
              <Button size="sm" variant="outline" onClick={async () => { try { setCmds({ olt: o, ...(await get(`/ops/olts/${o.id}/commands/`)) }); } catch (e: any) { toast(e.message, "error"); } }}>Commands{!o.commands_checked && <Badge tone="amber">check</Badge>}</Button>
              <Button size="sm" variant="outline" href={`/admin/ops/olt?olt=${o.id}`}>Fibre boxes</Button>
            </div> },
          ]} />)}
        {rows.some((o: any) => o.last_error) && <p className="mt-3 text-xs text-slate-500">Hover a "Not answering" badge to see why.</p>}
      </Card>

      <Modal open={open} onClose={() => { setOpen(false); setEditing(null); }} title={editing ? `Edit ${editing.name}` : "Add OLT"} wide>
        <form className="grid gap-3 md:grid-cols-2" onSubmit={save} data-testid="olt-form">
          <p className="text-sm text-slate-500 md:col-span-2">Register an OLT so NetPilot can poll it over SNMP through its router (BNG). If you leave the community blank, a random one is made and shown once — set it on the OLT so polling can start.</p>
          <Field label="Name *" hint="A friendly label for this OLT"><Input required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
          <Field label="Brand" hint="Decides which SNMP readings are used"><Select value={form.brand} onChange={(e) => setForm({ ...form, brand: e.target.value })} options={BRANDS} /></Field>
          <Field label="BNG (parent router) *" hint="The MikroTik that reaches this OLT"><Select required value={form.router} onChange={(e) => pickRouter(e.target.value)} placeholder="Choose router" options={results<any>(routers.data).map((r) => ({ value: String(r.id), label: r.name }))} /></Field>
          <Field label="Router address NetPilot polls" hint={form._routerHost ? `Blank = the router's address (${form._routerHost})` : "Blank = the router's address"}><Input value={form.target_host} onChange={(e) => setForm({ ...form, target_host: e.target.value })} /></Field>
          <Field label="Internal port" hint="SNMP port on the OLT itself (usually 161)"><Input type="number" value={form.internal_port} onChange={(e) => setForm({ ...form, internal_port: e.target.value })} /></Field>
          <Field label="External port" hint="Port on the router forwarded to the OLT — blank to pick one automatically"><Input type="number" value={form.external_port} onChange={(e) => setForm({ ...form, external_port: e.target.value })} /></Field>
          <Field label="SNMP version"><Select value={form.snmp_version} onChange={(e) => setForm({ ...form, snmp_version: e.target.value })} options={[{ value: "v2c", label: "v2c (recommended)" }, { value: "v3", label: "v3 (not polled yet)" }]} /></Field>
          <Field label="SNMP community" hint="Blank = make a random one (recommended)"><Input type="password" autoComplete="new-password" value={form.community} onChange={(e) => setForm({ ...form, community: e.target.value })} /></Field>
          <Field label="Public IP (optional)" hint="If set, NetPilot polls this directly (add :port if forwarded, e.g. 41.72.203.6:8084)"><Input value={form.public_address} onChange={(e) => setForm({ ...form, public_address: e.target.value })} /></Field>
          <Field label="OLT LAN IP *" hint="The OLT's address on the router's LAN"><Input required value={form.lan_ip} onChange={(e) => setForm({ ...form, lan_ip: e.target.value })} placeholder="192.168.1.100" /></Field>
          <Field label="Branch" hint="Optional"><Select value={form.node} onChange={(e) => setForm({ ...form, node: e.target.value })} placeholder="No branch" options={results<any>(nodes.data).map((n) => ({ value: String(n.id), label: n.name }))} /></Field>
          <div className="md:col-span-2 mt-2 border-t pt-3 dark:border-white/10"><p className="font-semibold">Configuring fibre boxes</p>
            <p className="text-xs text-slate-500">How NetPilot authorises, restarts and reads the boxes on this OLT. Behind Starlink the site agent signs in to the OLT on its LAN IP.</p></div>
          <Field label="Configure through"><Select value={form.manage_via} onChange={(e) => setForm({ ...form, manage_via: e.target.value })} options={[{ value: "cli", label: "OLT command line (Telnet/SSH)" }, { value: "smartolt", label: "SmartOLT" }, { value: "none", label: "Watch only" }]} /></Field>
          {form.manage_via === "cli" && <>
            <Field label="Protocol"><Select value={form.cli_protocol} onChange={(e) => setForm({ ...form, cli_protocol: e.target.value, cli_port: e.target.value === "ssh" ? "22" : "23" })} options={[{ value: "telnet", label: "Telnet (port 23)" }, { value: "ssh", label: "SSH (port 22)" }]} /></Field>
            <Field label="Port"><Input type="number" value={form.cli_port} onChange={(e) => setForm({ ...form, cli_port: e.target.value })} /></Field>
            <Field label="OLT user name" hint="Make a separate OLT user for NetPilot"><Input value={form.cli_username} onChange={(e) => setForm({ ...form, cli_username: e.target.value })} autoComplete="off" /></Field>
            <Field label="OLT password" hint={editing?.has_cli_password ? "Saved — leave blank to keep it" : "Stored encrypted"}><Input type="password" autoComplete="new-password" value={form.cli_password} onChange={(e) => setForm({ ...form, cli_password: e.target.value })} /></Field>
            <Field label="Enable password (if the OLT asks)" hint="Blank if none"><Input type="password" autoComplete="new-password" value={form.enable_password} onChange={(e) => setForm({ ...form, enable_password: e.target.value })} /></Field>
          </>}
          {form.manage_via === "smartolt" && <Field label="SmartOLT OLT ID" hint="From SmartOLT → OLTs"><Input value={form.smartolt_olt_id} onChange={(e) => setForm({ ...form, smartolt_olt_id: e.target.value })} /></Field>}
          {form.manage_via !== "none" && <>
            <Field label="Internet VLAN (default)" hint="VLAN your MikroTik serves PPPoE on"><Input type="number" value={form.default_vlan} onChange={(e) => setForm({ ...form, default_vlan: e.target.value })} /></Field>
            <Field label="Frame / rack" hint="Huawei frame (0) · ZTE rack (1)"><Input type="number" value={form.gpon_frame} onChange={(e) => setForm({ ...form, gpon_frame: e.target.value })} /></Field>
            <Field label="Line profile / T-CONT profile" hint="Huawei ont-lineprofile-id · ZTE tcont profile name · V-SOL profile"><Input value={form.line_profile} onChange={(e) => setForm({ ...form, line_profile: e.target.value })} /></Field>
            <Field label="Service profile" hint="Huawei ont-srvprofile-id"><Input value={form.service_profile} onChange={(e) => setForm({ ...form, service_profile: e.target.value })} /></Field>
            <Field label="GEM port" hint="Usually 1"><Input type="number" value={form.gemport} onChange={(e) => setForm({ ...form, gemport: e.target.value })} /></Field>
          </>}
          <div className="flex items-end md:col-span-2"><Button type="submit" loading={busy}>{editing ? "Save" : "Create OLT"}</Button></div>
        </form>
      </Modal>

      <Modal open={!!made} onClose={() => setMade(null)} title={made ? `${made.name}: finish setup` : ""} wide>
        {made && <div className="space-y-4" data-testid="olt-created">
          {made.community_once && <Alert tone="warning">Copy this SNMP community now — it won't be shown again.</Alert>}
          {made.community_once && <CopyBox label="SNMP community (read-only)" text={made.community_once} />}
          {made.olt_command && <CopyBox label="1. On the OLT: enable SNMP v2c with that community" text={String(made.olt_command).replace("{community}", made.community_once || "<community>")} />}
          {made.forward_command && <CopyBox label={`2. On the router: forward port ${made.external_port} to the OLT (or press "Set port forward" in the list)`} text={made.forward_command} />}
          <p className="text-sm text-slate-500">3. Press <b>Check now</b>. NetPilot then checks it every 5 minutes and shows it in Devices.</p>
          <Button onClick={() => setMade(null)}>Done</Button>
        </div>}
      </Modal>
      <Modal open={!!cmds} onClose={() => setCmds(null)} title={cmds ? `Commands NetPilot sends to ${cmds.olt.name}` : ""} wide>
        {cmds && <OltCommands data={cmds} manage={manage} onSaved={() => { setCmds(null); list.reload(); }} />}
      </Modal>
      <Modal open={!!info} onClose={() => setInfo(null)} title={info?.title || ""} wide>
        {info && <div className="space-y-4">
          {info.detail && <p className="text-sm">{info.detail}</p>}
          {info.olt && <CopyBox label="On the OLT (community = the one you saved)" text={info.olt} />}
          {info.command && <CopyBox label="On the router (Winbox → New Terminal)" text={info.command} />}
        </div>}
      </Modal>
    </div>
  );
}

function OltCommands({ data, manage, onSaved }: { data: any; manage: boolean; onSaved: () => void }) {
  const toast = useToast();
  const [t, setT] = useState<Record<string, string>>(() => Object.fromEntries(Object.entries(data.templates).map(([k, v]: any) => [k, (v as string[]).join("\n")])));
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try { await api(`/ops/olts/${data.olt.id}/commands/`, { method: "PUT", json: t }); toast("Saved — NetPilot now uses these lines", "success"); onSaved(); }
    catch (e: any) { toast(e.message, "error"); }
    setBusy(false);
  };
  return (<div className="space-y-3">
    {data.built_in ? <Alert tone="info">{data.olt.brand_label} lines are built in and tested against the common models. Change them only if your firmware differs.</Alert>
      : <Alert tone={data.checked ? "success" : "warning"}>{data.checked ? "Your checked lines are saved." : `${data.olt.brand_label} OLTs differ between models and firmware. Check these starting lines against your OLT's manual (or the lines your installer types by hand), then save. Until then NetPilot won't authorise or remove boxes on it.`}</Alert>}
    <p className="text-xs text-slate-500">Values filled in for each box: {data.values.map((v: string) => `{${v}}`).join(" ")}. A line starting with <code>?bridge </code> is only sent in bridge mode.</p>
    {Object.keys(t).map((job) => <Field key={job} label={data.labels[job] || job}>
      <textarea className="input font-mono text-xs" rows={Math.min(12, Math.max(3, t[job].split("\n").length + 1))} value={t[job]} readOnly={!manage}
        onChange={(e) => setT({ ...t, [job]: e.target.value })} /></Field>)}
    {manage && <Button loading={busy} onClick={save}>Save these lines</Button>}
  </div>);
}

/* =================================================================== Omada & Ruijie hubs */
const HUB = {
  omada: {
    title: "TP-Link Omada", vendorName: "Omada",
    intro: "Connect your Omada Controller: NetPilot reads its access points and gateways, watches them every 2 minutes, restarts them through the controller, and runs your paid Wi-Fi portal on them — no MikroTik needed for the Wi-Fi.",
    add: "Add controller", accountWord: "Controller", tabs: ["Overview", "Controller", "Devices", "Hotspot & portal", "WAN & static", "Automatic setup", "Events"],
  },
  ruijie: {
    title: "Ruijie / Reyee Cloud", vendorName: "Ruijie",
    intro: "Connect your Ruijie / Reyee Cloud account: NetPilot reads your Ruijie access points and gateways, watches them, and runs your M-Pesa & voucher Wi-Fi portal on them — no MikroTik needed for the Wi-Fi.",
    add: "Add Ruijie Cloud account", accountWord: "Cloud account", tabs: ["Overview", "Cloud account", "Devices", "Hotspot & portal", "Automatic setup", "Events"],
  },
} as const;
const REGIONS = [{ value: "https://cloud-eu.ruijienetworks.com", label: "Europe / Africa (cloud-eu.ruijienetworks.com)" }, { value: "https://cloud-us.ruijienetworks.com", label: "Americas (cloud-us.ruijienetworks.com)" },
  { value: "https://cloud-as.ruijienetworks.com", label: "Asia-Pacific (cloud-as.ruijienetworks.com)" }, { value: "custom", label: "Custom Ruijie Cloud URL" }];

export function ControllerHub({ vendor }: { vendor: "omada" | "ruijie" }) {
  const H = HUB[vendor];
  const { can } = useAuth();
  const manage = can("network.manage");
  const toast = useToast();
  const ctrls = useApi<any>(`/network/ap-controllers/?vendor=${vendor}&page_size=100`);
  const list = results<any>(ctrls.data);
  const [sel, setSel] = useState<number | null>(null);
  const cur = list.find((c) => c.id === sel) || list[0];
  const [tab, setTab] = useState("Overview");
  const [form, setForm] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const devs = useApi<any>(cur && ["Devices", "Overview"].includes(tab) ? `/network/ap-controllers/${cur.id}/devices/` : null, [cur?.id, tab]);
  const hs = useApi<any>(cur && tab === "Hotspot & portal" ? `/network/ap-controllers/${cur.id}/hotspot/` : null, [cur?.id, tab]);
  const ev = useApi<any[]>(cur && tab === "Events" ? `/network/ap-controllers/${cur.id}/events/` : null, [cur?.id, tab]);
  const locs = useApi<any>("/hotspot/locations/?page_size=200");
  const [pick, setPick] = useState<string[]>([]);
  const [imp, setImp] = useState({ location: "", purpose: "hotspot" });

  const openForm = (c?: any) => setForm(c ? { ...c, password: "", region: vendor === "ruijie" ? (REGIONS.some((r) => r.value === c.url) ? c.url : "custom") : "", omadac_id: c.extra?.omadac_id || "", token_type: c.extra?.token_type || "app" }
    : { name: "", vendor, url: vendor === "ruijie" ? REGIONS[0].value : "", region: REGIONS[0].value, site: "default", username: "", password: "", omadac_id: "", token_type: "app", verify_tls: true });
  const saveForm = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true);
    const body: any = { name: form.name, vendor, url: vendor === "ruijie" && form.region !== "custom" ? form.region : form.url, site: form.site || "default", username: form.username, verify_tls: form.verify_tls !== false,
      extra: vendor === "omada" ? { omadac_id: form.omadac_id } : { token_type: form.token_type } };
    if (form.password) body.password = form.password;
    try {
      const r = form.id ? await patch(`/network/ap-controllers/${form.id}/`, body) : await post("/network/ap-controllers/", body);
      setForm(null); await ctrls.reload(); setSel(r.id); toast(`${H.accountWord} saved. Press "Test connection" to check it.`, "success");
    } catch (err: any) { toast(err.message, "error"); }
    setBusy(false);
  };
  const test = async () => { try { const r = await post(`/network/ap-controllers/${cur.id}/test/`, {}); toast(r.detail, "success"); } catch (e: any) { toast(e.message, "error"); } ctrls.reload(); devs.reload(); };
  const doImport = async () => {
    try { const r = await post(`/network/ap-controllers/${cur.id}/import/`, { macs: pick, location: imp.location || null, purpose: imp.purpose }); toast(r.detail, "success"); setPick([]); devs.reload(); ctrls.reload(); }
    catch (e: any) { toast(e.message, "error"); }
  };
  const rows = devs.data?.results || [];
  const online = list.filter((c) => c.last_ok_at && !c.last_error).length;

  return (
    <div className="space-y-6">
      <PageHeader title={H.title} subtitle={H.intro}
        actions={<div className="flex gap-2"><Button variant="outline" onClick={() => { ctrls.reload(); devs.reload(); }}><RefreshCw className="h-4 w-4" />Refresh</Button>
          {manage && <Button onClick={() => openForm()} data-testid="hub-add"><Plus className="h-4 w-4" />{H.add}</Button>}</div>} />
      <div className="grid gap-4 sm:grid-cols-4" data-testid="hub-stats">
        <Stat label={vendor === "omada" ? "Controllers" : "Ruijie accounts"} value={list.length} tone="slate" />
        <Stat label="Connected" value={online} tone="green" />
        <Stat label="Access points in NetPilot" value={list.reduce((a, c) => a + (c.access_points || 0), 0)} tone="blue" />
        <Stat label={`${H.vendorName} devices (online / seen)`} value={cur && devs.data ? `${rows.filter((d: any) => d.online).length} / ${rows.length}` : "—"} tone="amber" />
      </div>
      {ctrls.error ? <ErrorState error={ctrls.error} retry={ctrls.reload} /> : !ctrls.data ? <Loading /> : list.length === 0 ? (
        <Card><div className="py-10 text-center">
          <p className="text-lg font-semibold">No {H.vendorName} {vendor === "omada" ? "controller" : "Cloud account"} added yet</p>
          <p className="mx-auto mt-1 max-w-xl text-sm text-slate-500">{H.intro}</p>
          {manage && <Button className="mt-4" onClick={() => openForm()}><Plus className="h-4 w-4" />{H.add}</Button>}
        </div></Card>
      ) : <>
        {list.length > 1 && <div className="w-72"><Select aria-label={H.accountWord} value={String(cur.id)} onChange={(e) => setSel(Number(e.target.value))} options={list.map((c) => ({ value: String(c.id), label: c.name }))} /></div>}
        <Tabs value={tab} onChange={setTab} tabs={H.tabs.map((t) => ({ value: t, label: t === "Devices" ? `Devices (${rows.length})` : t }))} />

        {tab === "Overview" && <Card title="Setup checklist" subtitle={`For ${cur.name}`}>
          <ul className="space-y-2 text-sm" data-testid="hub-checklist">{[
            [`${H.accountWord} added`, true],
            ["Connection tested", !!cur.last_ok_at && !cur.last_error],
            [`${H.vendorName} access points added to NetPilot (Devices tab → Import)`, (cur.access_points || 0) > 0],
            ["Wi-Fi portal set on the SSID (Hotspot & portal tab)", null],
          ].map(([l, done]: any) => (
            <li key={l} className="flex items-center gap-2"><span className={clsx("flex h-5 w-5 items-center justify-center rounded-full text-white", done ? "bg-emerald-500" : done === null ? "bg-slate-300" : "bg-amber-400")}>{done ? <Check className="h-3 w-3" /> : ""}</span>{l}{done === null && <span className="text-xs text-slate-500">(done in {H.vendorName})</span>}</li>))}</ul>
          {cur.last_error && <Alert tone="error" className="mt-3">{cur.last_error}</Alert>}
          <div className="mt-4 flex gap-2"><Button onClick={test} data-testid="hub-test">Test connection</Button><Button variant="outline" onClick={() => setTab("Devices")}>See devices</Button></div>
        </Card>}

        {(tab === "Controller" || tab === "Cloud account") && <Card title={cur.name} action={manage && <Button size="sm" variant="outline" onClick={() => openForm(cur)}>Edit</Button>}>
          <dl className="grid gap-3 text-sm sm:grid-cols-3">
            {[["Address", cur.url], [vendor === "omada" ? "Site ID" : "Group ID", cur.site], [vendor === "omada" ? "Open API client ID" : "App ID", cur.username || (cur.extra?.token_type === "personal" ? "Personal token" : "—")],
              [vendor === "omada" ? "Client secret" : "Secret / token", cur.has_password ? "Saved (hidden)" : "Not set"], ...(vendor === "omada" ? [["Controller ID (omadacId)", cur.extra?.omadac_id || "—"]] : []),
              ["Last connected", dt(cur.last_ok_at)], ["Access points linked", cur.access_points]].map(([k, v]: any) => (
              <div key={k}><dt className="text-xs text-slate-500">{k}</dt><dd className="font-medium break-all">{v ?? "—"}</dd></div>))}
          </dl>
          <div className="mt-4"><Button onClick={test}>Test connection</Button></div>
        </Card>}

        {tab === "Devices" && <Card title={`What ${cur.name} sees`} subtitle="Add them to NetPilot to watch them every 2 minutes, restart them, and see them in Devices."
          action={manage && pick.length > 0 && <div className="flex flex-wrap items-center gap-2">
            <div className="w-44"><Select aria-label="Venue" value={imp.location} onChange={(e) => setImp({ ...imp, location: e.target.value })} placeholder="No Wi-Fi venue" options={results<any>(locs.data).map((l) => ({ value: String(l.id), label: l.name }))} /></div>
            <div className="w-36"><Select aria-label="Used for" value={imp.purpose} onChange={(e) => setImp({ ...imp, purpose: e.target.value })} options={[{ value: "hotspot", label: "Hotspot" }, { value: "home", label: "Home customers" }, { value: "both", label: "Both" }]} /></div>
            <Button size="sm" onClick={doImport} data-testid="hub-import">Add {pick.length} to NetPilot</Button></div>}>
          {devs.error ? <ErrorState error={devs.error} retry={devs.reload} /> : !devs.data ? <Loading /> : (
            <Table rows={rows.map((d: any) => ({ id: d.mac, ...d }))} noDetails empty="The controller doesn't list any devices." columns={[
              { key: "pick", label: "", render: (d: any) => d.access_point ? <Check className="h-4 w-4 text-emerald-500" /> : manage ? <input type="checkbox" aria-label={`Pick ${d.name}`} checked={pick.includes(d.mac)} onChange={(e) => setPick(e.target.checked ? [...pick, d.mac] : pick.filter((m) => m !== d.mac))} /> : null },
              { key: "name", label: "Name" }, { key: "model", label: "Model" }, { key: "mac", label: "MAC" }, { key: "ip", label: "IP" },
              { key: "online", label: "Status", render: (d: any) => <Badge tone={d.online ? "green" : "red"}>{d.online ? "Online" : "Offline"}</Badge> },
              { key: "clients", label: "Users" }, { key: "firmware", label: "Firmware" },
              { key: "access_point", label: "In NetPilot", render: (d: any) => d.access_point ? <Link className="link" href="/admin/devices/access-points">{d.access_point_name}</Link> : <span className="text-slate-400">Not yet</span> }]} />)}
        </Card>}

        {tab === "Hotspot & portal" && <Card title="Run your paid Wi-Fi on these access points" subtitle="Customers see your NetPilot Wi-Fi page (M-Pesa & vouchers). Only people who paid or used a valid code get online.">
          {hs.error ? <ErrorState error={hs.error} /> : !hs.data ? <Loading /> : <div className="space-y-5">
            <ol className="list-decimal space-y-1.5 pl-5 text-sm">{(vendor === "omada" ? [
              "In Omada: Settings → Authentication → Portal → Add portal, pick your SSID.",
              "Authentication type: RADIUS Server. Add NetPilot's RADIUS server (below), with the shared secret.",
              "Portal customisation: External Web Portal → paste the venue's NetPilot portal link (below).",
              "Add the venue address to the access-control pre-authentication list, so the payment page opens before sign-in.",
              "Save, then connect a phone to the SSID: your NetPilot page should open.",
            ] : [
              "In Ruijie Cloud: Configuration → Authentication → Captive portal → choose the network (group) and SSID.",
              "Portal type: External portal (RADIUS). Add NetPilot's RADIUS server (below) with the shared secret.",
              "Portal URL: paste the venue's NetPilot portal link (below).",
              "Allow the portal address before sign-in (walled garden / allowlist).",
              "Save, then connect a phone to the SSID: your NetPilot page should open.",
            ]).map((s) => <li key={s}>{s}</li>)}</ol>
            <div className="grid gap-3 sm:grid-cols-3 text-sm" data-testid="hub-radius">
              <div><p className="label">RADIUS server</p><p className="font-mono">{hs.data.radius.host || "Not set yet"}</p>{!hs.data.radius.host && <p className="text-xs text-amber-600">Connect your RADIUS server first: <Link className="link" href="/admin/devices/radius">Devices → RADIUS server</Link>.</p>}</div>
              <div><p className="label">Ports</p><p className="font-mono">{hs.data.radius.auth_port} (sign-in) · {hs.data.radius.acct_port} (accounting)</p></div>
              <div><p className="label">Shared secret</p>{hs.data.radius.secret ? <Secret value={hs.data.radius.secret} /> : <p className="text-slate-500">{hs.data.radius.secret_set ? "Only the owner can see it" : "Not set yet"}</p>}</div>
            </div>
            {!hs.data.radius.live && <Alert tone="info">RADIUS is in demo mode. Connect and test your RADIUS server, then switch it to live (<Link className="link" href="/admin/devices/radius">Devices → RADIUS server</Link>) before real customers use the Omada / Ruijie Wi-Fi.</Alert>}
            <Table rows={hs.data.venues} noDetails empty="No Wi-Fi venues yet — add one under Hotspot." columns={[
              { key: "name", label: "Venue" }, { key: "portal_url", label: "Portal link", render: (v: any) => <span className="font-mono text-xs">{v.portal_url}</span> },
              { key: "access_points", label: `${H.vendorName} APs at this venue` },
              { key: "c", label: "", render: (v: any) => <Button size="sm" variant="outline" onClick={() => { navigator.clipboard?.writeText(v.portal_url); toast("Portal link copied", "success"); }}><Copy className="h-3.5 w-3.5" />Copy</Button> }]} />
            {hs.data.unlinked_access_points > 0 && <p className="text-xs text-slate-500">{hs.data.unlinked_access_points} {H.vendorName} access point(s) aren't linked to a venue yet — set it in Devices → Access points.</p>}
          </div>}
        </Card>}

        {tab === "WAN & static" && vendor === "omada" && <div className="grid gap-6 lg:grid-cols-2">
          <Card title="WAN PPPoE (your uplink)" subtitle="When an Omada gateway connects to your upstream with PPPoE">
            <ol className="list-decimal space-y-1.5 pl-5 text-sm"><li>In Omada: Settings → Wired Networks → Internet → WAN port.</li><li>Connection type: PPPoE. Enter the username and password from your upstream provider.</li><li>Save. The gateway appears online here once the controller sees it.</li></ol>
            <p className="mt-3 text-xs text-slate-500">Customers' own PPPoE logins stay on MikroTik. On Omada, use the Wi-Fi portal (hotspot) or fixed IPs for end users.</p>
          </Card>
          <Card title="Static IPs (DHCP reservations)" subtitle="A fixed IP for a customer's device on the Omada gateway LAN">
            <ol className="list-decimal space-y-1.5 pl-5 text-sm"><li>In Omada: Settings → Services → DHCP Reservation → Add.</li><li>Enter the customer's device MAC and the IP from their NetPilot static plan.</li><li>Keep the plan in NetPilot so billing and reminders keep working.</li></ol>
            <Button className="mt-3" size="sm" variant="outline" href="/admin/ops/ip-addresses">Open IP addresses</Button>
          </Card>
        </div>}

        {tab === "Automatic setup" && <AutoSetup c={cur} vendor={vendor} reload={ctrls.reload} venues={results<any>(locs.data)} />}

        {tab === "Events" && <Card title="Events" subtitle="Who added, changed, tested or imported — newest first">
          {ev.error ? <ErrorState error={ev.error} /> : !ev.data ? <Loading /> : (
            <Table rows={ev.data} noDetails empty="Nothing yet." columns={[
              { key: "at", label: "When", render: (e: any) => dt(e.at) }, { key: "action", label: "What", render: (e: any) => e.action.replace("network.", "").replace(/_/g, " ") },
              { key: "by", label: "By" }, { key: "metadata", label: "Details", render: (e: any) => <span className="text-xs text-slate-500">{Object.entries({ ...e.metadata }).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(", ") : v}`).join(" · ")}</span> }]} />)}
        </Card>}
      </>}

      <Modal open={!!form} onClose={() => setForm(null)} title={form?.id ? `Edit ${form.name}` : vendor === "omada" ? "Add Omada controller" : "Add Ruijie Cloud account"}>
        {form && <form className="space-y-3" onSubmit={saveForm} data-testid="hub-form">
          <Field label={vendor === "omada" ? "Name" : "Account / site label"}><Input required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
          {vendor === "ruijie" && <Field label="Ruijie Cloud region"><Select value={form.region} onChange={(e) => setForm({ ...form, region: e.target.value })} options={REGIONS} /></Field>}
          {(vendor === "omada" || form.region === "custom") && <Field label={vendor === "omada" ? "Controller URL" : "Custom Ruijie Cloud URL"} hint={vendor === "omada" ? "e.g. https://192.168.0.10:8043 or your Omada Cloud address" : ""}><Input required value={form.url} onChange={(e) => setForm({ ...form, url: e.target.value })} /></Field>}
          {vendor === "omada" ? <>
            <Field label="Controller ID (omadacId)" hint="Settings → Platform Integration → Open API shows it"><Input required value={form.omadac_id} onChange={(e) => setForm({ ...form, omadac_id: e.target.value })} /></Field>
            <Field label="Site ID" hint="The Omada site to watch"><Input value={form.site} onChange={(e) => setForm({ ...form, site: e.target.value })} /></Field>
            <Field label="Open API client ID"><Input required value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} /></Field>
            <Field label="Open API client secret" hint={form.id ? "Leave blank to keep the saved one" : ""}><Input type="password" autoComplete="new-password" required={!form.id} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /></Field>
          </> : <>
            <Field label="Sign in with"><Select value={form.token_type} onChange={(e) => setForm({ ...form, token_type: e.target.value })} options={[{ value: "app", label: "Open API App ID + secret" }, { value: "personal", label: "Personal API access token" }]} /></Field>
            {form.token_type === "app" && <Field label="Open API App ID"><Input required value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} /></Field>}
            <Field label={form.token_type === "app" ? "Open API App secret" : "Personal API access token"} hint={form.id ? "Leave blank to keep the saved one" : ""}><Input type="password" autoComplete="new-password" required={!form.id} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /></Field>
            <Field label="Group ID (optional)" hint="Only watch one Ruijie network group"><Input value={form.site === "default" ? "" : form.site} onChange={(e) => setForm({ ...form, site: e.target.value || "default" })} /></Field>
          </>}
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.verify_tls !== false} onChange={(e) => setForm({ ...form, verify_tls: e.target.checked })} />Check its security certificate</label>
          <div className="flex gap-2"><Button type="submit" loading={busy}>{form.id ? "Save" : "Add"}</Button><Button type="button" variant="outline" onClick={() => setForm(null)}>Cancel</Button></div>
        </form>}
      </Modal>
    </div>
  );
}

/* =================================================================== Automatic setup (push to controller) */
const PUSH_ACTIONS = [
  { id: "hotspot", title: "Paid Wi-Fi portal (hotspot)", text: "Adds NetPilot's RADIUS server and creates the NetPilot portal on your SSID, then allows the portal before sign-in." },
  { id: "wan", title: "WAN PPPoE (your uplink)", text: "Sets the gateway's internet port to PPPoE with your upstream login." },
  { id: "static", title: "Static IPs (DHCP reservations)", text: "Reserves each paid static customer's IP for their device's MAC on the LAN." },
];

function StepList({ steps }: { steps: any[] }) {
  return (
    <ol className="space-y-2" data-testid="push-steps">{steps.map((s, i) => (
      <li key={i} className={clsx("rounded-lg border p-3 text-sm", s.skipped ? "border-slate-200 opacity-60 dark:border-white/10" : s.ok ? "border-emerald-200 dark:border-emerald-500/30" : "border-red-300 dark:border-red-500/40")}>
        <div className="flex items-center justify-between gap-2"><span className="font-medium">{i + 1}. {s.name}</span>
          <Badge tone={s.skipped ? "slate" : s.ok ? "green" : "red"}>{s.skipped ? "skipped" : s.ok ? (s.status_code ? `OK ${s.status_code}` : "OK") : "failed"}</Badge></div>
        {s.method && <p className="mt-1 font-mono text-xs text-slate-500">{s.method} {s.path}</p>}
        {(s.body || s.answer) && <details className="mt-1 text-xs"><summary className="cursor-pointer text-slate-500">Details</summary>
          {s.body && <pre className="mt-1 overflow-x-auto rounded bg-slate-50 p-2 dark:bg-white/5">{JSON.stringify(s.body, null, 2)}</pre>}
          {s.answer && <pre className="mt-1 overflow-x-auto rounded bg-slate-50 p-2 dark:bg-white/5">{typeof s.answer === "string" ? s.answer : JSON.stringify(s.answer, null, 2)}</pre>}
        </details>}
      </li>))}</ol>
  );
}

function AutoSetup({ c, vendor, reload, venues }: { c: any; vendor: "omada" | "ruijie"; reload: () => void; venues: any[] }) {
  const { can, user } = useAuth();
  const owner = can("permissions.manage") || ["isp_owner", "super_admin"].includes(user?.role || "");
  const manage = can("network.manage");
  const toast = useToast();
  const ps = c.push_settings || {};
  const [f, setF] = useState<any>({ admin_username: c.admin_username || "", admin_password: "", ssid: ps.ssid || "", venue: ps.venue || "", lan_network: ps.lan_network || "LAN", wan_username: ps.wan_username || "", wan_password: "" });
  const [busy, setBusy] = useState("");
  const [result, setResult] = useState<any>(null);
  const runs = useApi<any[]>(`/network/ap-controllers/${c.id}/push-runs/`, [c.id]);
  const defs = useApi<any>(`/network/ap-controllers/${c.id}/push-defaults/`, [c.id]);
  const [adv, setAdv] = useState(false);
  const [json, setJson] = useState("");
  const save = async (e?: React.FormEvent) => {
    e?.preventDefault(); setBusy("save");
    const body: any = { admin_username: f.admin_username, push_settings: { ssid: f.ssid, venue: f.venue, lan_network: f.lan_network, wan_username: f.wan_username } };
    if (f.admin_password) body.admin_password = f.admin_password;
    if (f.wan_password) body.wan_password = f.wan_password;
    try { await patch(`/network/ap-controllers/${c.id}/`, body); toast("Saved", "success"); setF({ ...f, admin_password: "", wan_password: "" }); reload(); } catch (err: any) { toast(err.message, "error"); }
    setBusy("");
  };
  const toggle = async () => {
    const on = !c.push_enabled;
    if (on && !(await confirmAction(`Switch on automatic setup for ${c.name}? NetPilot will be allowed to change this ${vendor === "omada" ? "controller's" : "Ruijie account's"} settings when someone presses Push.`))) return;
    try { await patch(`/network/ap-controllers/${c.id}/`, { push_enabled: on }); toast(on ? "Automatic setup is on" : "Automatic setup is off", "success"); reload(); } catch (e: any) { toast(e.message, "error"); }
  };
  const go = async (action: string, dry: boolean) => {
    if (!dry && !(await confirmAction(`Push "${PUSH_ACTIONS.find((a) => a.id === action)?.title}" to ${c.name} now? This changes the controller's settings.`))) return;
    setBusy(action + dry); setResult(null);
    try { const r = await post(`/network/ap-controllers/${c.id}/push/`, { action, dry_run: dry }); setResult({ action, dry, ...r }); toast(dry ? "Preview ready — nothing was sent" : r.status === "ok" ? "Pushed to the controller" : "The controller refused a step — see below", dry || r.status === "ok" ? "success" : "error"); }
    catch (e: any) { toast(e.message, "error"); }
    setBusy(""); runs.reload();
  };
  const saveSteps = async (reset = false) => {
    let steps: any = {};
    if (!reset) { try { steps = JSON.parse(json || "{}"); } catch { return toast("That isn't valid JSON", "error"); } }
    try { await patch(`/network/ap-controllers/${c.id}/`, { push_steps: steps }); toast(reset ? "Back to the built-in steps" : "Steps saved", "success"); reload(); defs.reload(); } catch (e: any) { toast(e.message, "error"); }
  };
  const actions = PUSH_ACTIONS;
  return (
    <div className="space-y-6" data-testid="auto-setup">
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div><p className="font-semibold">Automatic setup is {c.push_enabled ? <span className="text-emerald-600">ON</span> : <span className="text-slate-500">OFF</span>}</p>
            <p className="text-sm text-slate-500">When on, NetPilot fills in the hotspot portal, WAN PPPoE and static IPs on {c.name} for you. Preview always works and never changes anything.</p></div>
          {owner ? <Button variant={c.push_enabled ? "outline" : "primary"} onClick={toggle} data-testid="push-toggle">{c.push_enabled ? "Switch off" : "Switch on"}</Button> : <span className="text-xs text-slate-500">Only the owner can switch it on.</span>}
        </div>
        {vendor === "ruijie" && <Alert tone="info" className="mt-3">Ruijie Cloud's settings API differs between accounts and regions, so NetPilot can't fill in Ruijie's setup steps for you. Ask Ruijie for their Open API documentation, then add the steps under Advanced, using the placeholders listed there. Until you do, Preview and Push will say no steps are set.</Alert>}
        {vendor === "omada" && <p className="mt-3 text-xs text-slate-500">These steps follow Omada's documented controller API, but haven't been tried on a real controller yet. Press <b>Preview</b> first, then <b>Push</b> one action at a time. If your controller version answers differently, change the steps under Advanced.</p>}
      </Card>

      <Card title="What to set" subtitle="Passwords are stored encrypted and never shown again.">
        <form className="grid gap-3 md:grid-cols-2" onSubmit={save} data-testid="push-settings">
          {vendor === "omada" && <>
            <Field label="Controller admin username" hint="A separate admin user for NetPilot is best"><Input value={f.admin_username} onChange={(e) => setF({ ...f, admin_username: e.target.value })} autoComplete="off" /></Field>
            <Field label="Controller admin password" hint={c.has_admin_password ? "Saved — leave blank to keep it" : "Needed to change settings"}><Input type="password" autoComplete="new-password" value={f.admin_password} onChange={(e) => setF({ ...f, admin_password: e.target.value })} /></Field>
          </>}
          <Field label="SSID (Wi-Fi name) for the paid portal"><Input value={f.ssid} onChange={(e) => setF({ ...f, ssid: e.target.value })} placeholder="e.g. NetPilot WiFi" /></Field>
          <Field label="Wi-Fi venue" hint="Decides which NetPilot portal page customers see"><Select value={String(f.venue || "")} onChange={(e) => setF({ ...f, venue: e.target.value })} placeholder="Choose venue" options={venues.map((v) => ({ value: String(v.id), label: v.name }))} /></Field>
          <Field label="LAN network name (for static IPs)"><Input value={f.lan_network} onChange={(e) => setF({ ...f, lan_network: e.target.value })} /></Field>
          <div />
          <Field label="WAN PPPoE username (from your upstream)"><Input value={f.wan_username} onChange={(e) => setF({ ...f, wan_username: e.target.value })} autoComplete="off" /></Field>
          <Field label="WAN PPPoE password" hint={c.has_wan_password ? "Saved — leave blank to keep it" : ""}><Input type="password" autoComplete="new-password" value={f.wan_password} onChange={(e) => setF({ ...f, wan_password: e.target.value })} /></Field>
          {manage && <div className="md:col-span-2"><Button type="submit" loading={busy === "save"}>Save settings</Button></div>}
        </form>
      </Card>

      <div className="grid gap-4 lg:grid-cols-3">{actions.map((a) => (
        <Card key={a.id} title={a.title} subtitle={a.text}>
          {a.id === "static" && <p className="mb-2 text-xs text-slate-500">{defs.data?.static_customers ?? "…"} paid static customer(s) have an IP and a device MAC.</p>}
          <div className="flex gap-2">
            <Button size="sm" variant="outline" onClick={() => go(a.id, true)} loading={busy === a.id + "true"} data-testid={`preview-${a.id}`}>Preview</Button>
            {manage && <Button size="sm" onClick={() => go(a.id, false)} loading={busy === a.id + "false"} disabled={!c.push_enabled} title={c.push_enabled ? "" : "Switched off"} data-testid={`push-${a.id}`}>Push now</Button>}
          </div>
        </Card>))}</div>

      {result && <Card title={`${result.dry ? "Preview" : "Push"}: ${PUSH_ACTIONS.find((a) => a.id === result.action)?.title}`}
        action={<Badge tone={result.status === "failed" ? "red" : result.status === "ok" ? "green" : "slate"}>{result.status}</Badge>}>
        {result.missing?.length > 0 && <Alert tone="warning" className="mb-3">Before pushing, fill in: {result.missing.join(", ")}.</Alert>}
        <StepList steps={result.steps} />
      </Card>}

      <Card title="History" subtitle="Last 30 previews and pushes">
        {!runs.data ? <Loading /> : <Table rows={runs.data} detailTitle={(r: any) => `${r.dry_run ? "Preview" : "Push"} · ${r.action}`} empty="Nothing yet." columns={[
          { key: "at", label: "When", render: (r: any) => dt(r.at) }, { key: "action", label: "What", render: (r: any) => PUSH_ACTIONS.find((a) => a.id === r.action)?.title || r.action },
          { key: "dry_run", label: "Type", render: (r: any) => r.dry_run ? "Preview" : "Push" },
          { key: "status", label: "Result", render: (r: any) => <Badge tone={r.status === "failed" ? "red" : r.status === "ok" ? "green" : "slate"}>{r.status}</Badge> },
          { key: "by", label: "By" }, { key: "s", label: "", render: (r: any) => <Button size="sm" variant="outline" onClick={() => setResult({ action: r.action, dry: r.dry_run, status: r.status, steps: r.steps })}>Show steps</Button> }]} />}
      </Card>

      {owner && <Card title="Advanced: API steps" subtitle="For your developer: the exact calls each push makes. Placeholders like {site_id}, {portal_url}, {radius_host}, {radius_secret}, {ssid}, {wan_username}, {mac}, {ip} are filled in when it runs."
        action={<Button size="sm" variant="outline" onClick={() => { setAdv(!adv); setJson(JSON.stringify(Object.keys(c.push_steps || {}).length ? c.push_steps : defs.data?.defaults || {}, null, 2)); }}>{adv ? "Hide" : "Show / edit"}</Button>}>
        {adv && <div className="space-y-2">
          <textarea aria-label="API steps (JSON)" className="input h-80 font-mono text-xs" value={json} onChange={(e) => setJson(e.target.value)} />
          <div className="flex gap-2"><Button size="sm" onClick={() => saveSteps(false)}>Save steps</Button><Button size="sm" variant="outline" onClick={() => saveSteps(true)}>Use built-in steps</Button></div>
          <p className="text-xs text-slate-500">{Object.keys(c.push_steps || {}).length ? "Using your own steps." : "Using the built-in steps."} Each step: name, method, path; optional body, save ({"{"}"var": "result.data[name=X].id"{"}"}), for_each ("reservations"), set_headers, skip_if.</p>
        </div>}
      </Card>}
    </div>
  );
}

/* =================================================================== RADIUS server (DigitalOcean etc.) */
export function RadiusServerPage() {
  const { can, user } = useAuth();
  const owner = can("permissions.manage") || ["isp_owner", "super_admin"].includes(user?.role || "");
  const manage = can("network.manage");
  const toast = useToast();
  const { data: s, error, reload } = useApi<any>("/network/radius-server/");
  const [cmd, setCmd] = useState<any>(null);
  const [busy, setBusy] = useState("");
  const [keys, setKeys] = useState<Record<number, string>>({});
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!s) return <Loading />;
  const act = async (a: string, body: any = {}) => {
    if (a === "live" && !(await confirmAction("Switch RADIUS to live? From now on every login is checked by your RADIUS server. NetPilot will also only let real (live M-Pesa) payments switch internet on — sandbox and demo payments stop working for customers. Make sure M-Pesa is live first."))) return;
    setBusy(a);
    try { const r = await post(`/network/radius-server/manage/${a}/`, body); if (a === "enrolment") setCmd(r); else toast(r.detail, "success"); reload(); }
    catch (e: any) { toast(e.message, "error"); }
    setBusy("");
  };
  const h = s.health || {};
  const steps: [string, boolean][] = [["Server registered", s.registered], ["Server reporting in (every minute)", s.online], ["Tested from NetPilot", !!s.tested_ok_at], ["RADIUS live", s.mode === "live"]];
  return (
    <div className="space-y-6">
      <PageHeader title="RADIUS server" subtitle="Your own FreeRADIUS server (e.g. a DigitalOcean droplet). It checks every hotspot and PPPoE login against what customers paid for — for MikroTik, Omada and Ruijie." />
      <div className="grid gap-4 sm:grid-cols-4" data-testid="radius-status">
        <Stat label="Mode" value={s.mode === "live" ? "Live" : s.mode === "demo" ? "Demo" : s.mode} tone={s.mode === "live" ? "green" : "slate"} />
        <Stat label="Server" value={s.registered ? (s.online ? "Online" : "Not reporting") : "Not connected"} tone={s.online ? "green" : s.registered ? "red" : "slate"} />
        <Stat label="Routers in the tunnel" value={`${h.peers_up ?? 0} / ${s.routers.filter((r: any) => r.key_ok).length}`} tone="blue" />
        <Stat label="Last test" value={s.tested_ok_at ? dt(s.tested_ok_at) : "Not yet"} tone={s.tested_ok_at ? "green" : "amber"} />
      </div>

      <Card title="Setup" subtitle="Four steps. Nothing secret is ever copied by hand: the server makes its own passwords and hands them to NetPilot over HTTPS.">
        <ul className="mb-4 space-y-1.5 text-sm" data-testid="radius-steps">{steps.map(([l, d]) => (
          <li key={l} className="flex items-center gap-2"><span className={clsx("flex h-5 w-5 items-center justify-center rounded-full text-white", d ? "bg-emerald-500" : "bg-slate-300")}>{d && <Check className="h-3 w-3" />}</span>{l}</li>))}</ul>
        {s.last_error && s.mode !== "live" && <Alert tone={s.registered ? "info" : "warning"} className="mb-3">{s.last_error}</Alert>}
        {!s.registered && <ol className="mb-4 list-decimal space-y-1.5 pl-5 text-sm">
          <li>In DigitalOcean: <b>Create → Droplets</b> → Ubuntu 24.04, Basic, the smallest plan (1 GB is enough), a region close to Kenya (e.g. Frankfurt or London). Pick a strong root password or an SSH key.</li>
          <li>Open the droplet → <b>Access → Launch Droplet Console</b>.</li>
          <li>Press <b>Make setup command</b> below, copy it, paste it into the console and press Enter. It takes about 3 minutes.</li>
          <li>Come back here and press <b>Test</b>, then <b>Go live</b>.</li>
        </ol>}
        {owner && <div className="flex flex-wrap gap-2">
          <Button variant={s.registered ? "outline" : "primary"} onClick={() => act("enrolment")} loading={busy === "enrolment"} data-testid="radius-enrol">{s.registered ? "Reinstall / move server" : "Make setup command"}</Button>
          <Button variant="outline" onClick={() => act("test")} loading={busy === "test"} disabled={!s.registered && !s.env_configured} data-testid="radius-test">Test</Button>
          {s.mode !== "live" ? <Button onClick={() => act("live")} loading={busy === "live"} disabled={!s.tested_ok_at} data-testid="radius-live">Go live</Button>
            : <Button variant="outline" onClick={() => act("demo")} loading={busy === "demo"}>Back to demo</Button>}
        </div>}
        {!owner && <p className="text-xs text-slate-500">Only the owner can set up or switch the RADIUS server.</p>}
        {cmd && <div className="mt-4 space-y-2" data-testid="radius-command">
          <Alert tone="warning">This command works once and expires in {cmd.expires_in_hours} hours. Paste it only into your new server's console.</Alert>
          <CopyBox label="Paste into the droplet console" text={cmd.command} />
          <p className="text-xs text-slate-500">For Omada / Ruijie sites without a NetPilot MikroTik, put <span className="font-mono">PUBLIC_RADIUS=yes </span>before <span className="font-mono">sudo</span> — the server then also answers from the internet (protected by the shared secret).</p>
        </div>}
      </Card>

      {s.registered && <Card title="Server details">
        <dl className="grid gap-3 text-sm sm:grid-cols-3">
          {[["Public address", s.public_ip], ["Tunnel endpoint", s.wg_endpoint], ["Server tunnel key", s.wg_public_key], ["RADIUS address for Wi-Fi (Omada/Ruijie)", s.radius_host_for_wifi],
            ["Answers from the internet", s.public_radius ? "Yes" : "No — tunnel only"], ["Last report", dt(s.heartbeat_at)],
            ["FreeRADIUS", h.freeradius ? "running" : "—"], ["Database", h.postgres ? "running" : "—"], ["Free disk", h.disk_free_mb ? `${Math.round(h.disk_free_mb / 1024 * 10) / 10} GB` : "—"]].map(([k, v]) => (
            <div key={k as string}><dt className="text-xs text-slate-500">{k}</dt><dd className="break-all font-medium">{v || "—"}</dd></div>))}
          {owner && <div><dt className="text-xs text-slate-500">Shared secret (for router / Wi-Fi settings)</dt><dd>{s.nas_secret ? <Secret value={s.nas_secret} /> : "—"}</dd></div>}
        </dl>
      </Card>}

      <Card title="Routers in the private tunnel" subtitle="Each MikroTik's router setup script creates its tunnel. Paste the router's public key here (Winbox → New Terminal → /interface wireguard print) — the server lets it in within a minute.">
        <Table rows={s.routers} noDetails empty="No routers yet." columns={[
          { key: "name", label: "Router" }, { key: "tunnel_ip", label: "Tunnel address", render: (r: any) => <span className="font-mono">{r.tunnel_ip}</span> },
          { key: "wg_public_key", label: "Router's public key", render: (r: any) => manage ? (
            <div className="flex gap-2"><Input aria-label={`Key for ${r.name}`} className="font-mono text-xs" value={keys[r.id] ?? r.wg_public_key} onChange={(e) => setKeys({ ...keys, [r.id]: e.target.value })} placeholder="44 characters ending in =" />
              <Button size="sm" variant="outline" onClick={async () => { try { const x = await post("/network/radius-server/manage/router-key/", { router: r.id, public_key: keys[r.id] ?? r.wg_public_key }); toast(x.detail, "success"); reload(); } catch (e: any) { toast(e.message, "error"); } }}>Save</Button></div>)
            : <span className="font-mono text-xs">{r.wg_public_key || "—"}</span> },
          { key: "key_ok", label: "", render: (r: any) => r.key_ok ? <Badge tone="green">in tunnel list</Badge> : <Badge tone="slate">no key</Badge> }]} />
      </Card>
    </div>
  );
}
