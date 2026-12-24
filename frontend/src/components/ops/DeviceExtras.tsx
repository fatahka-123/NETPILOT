"use client";
/** Wireless links, switches & UPS (SNMP), router upkeep (RouterOS updates, firmware, settings templates). */
import { useState } from "react";
import { Battery, Network, Plus, RadioTower, RefreshCw } from "lucide-react";
import { confirmAction } from "@/components/Dialogs";
import { Alert, Badge, Button, Card, ErrorState, Field, Input, Loading, Modal, PageHeader, Select, Stat, Table, Textarea, useToast } from "@/components/ui";
import { del, get, patch, post, results } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const err = (e: any) => e?.message || "Something went wrong";
const uptime = (s?: number | null) => { if (!s) return "—"; const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600); return d ? `${d}d ${h}h` : `${h}h ${Math.floor((s % 3600) / 60)}m`; };

/* ====================================================================== wireless links, switches, UPS */
const KINDS = [{ value: "wireless_link", label: "Wireless link (point-to-point / sector)" }, { value: "switch", label: "Switch" }, { value: "ups", label: "UPS / battery" }, { value: "other", label: "Other SNMP device" }];
const PROFILES: Record<string, { value: string; label: string }[]> = {
  wireless_link: [{ value: "ubiquiti_airmax", label: "Ubiquiti airMAX / airFiber (NanoBeam, LiteBeam, PowerBeam, Rocket)" }, { value: "mikrotik_wireless", label: "MikroTik wireless (LHG, SXT, wAP, NetMetal)" }, { value: "generic_wireless", label: "Other (Cambium, Mimosa, Tenda…) — add your own readings" }],
  switch: [{ value: "switch", label: "Managed switch (any brand with SNMP)" }],
  ups: [{ value: "ups_standard", label: "UPS with standard UPS-MIB (most network cards)" }, { value: "ups_apc", label: "APC UPS (AP9630/AP9631 card)" }],
  other: [{ value: "generic", label: "Any SNMP device" }],
};
const READ_LABEL: Record<string, string> = { signal_dbm: "Signal", noise_dbm: "Noise", snr_db: "SNR", ccq_percent: "CCQ", stations: "Linked radios", airmax_quality: "airMAX quality", airmax_capacity: "airMAX capacity",
  tx_rate_mbps: "TX rate", rx_rate_mbps: "RX rate", ports_up: "Ports up", ports_down: "Ports down", ports_total: "Ports", charge_percent: "Battery", runtime_min: "Runtime left",
  input_voltage: "Mains", load_percent: "Load", on_battery: "On battery", battery_low: "Battery low", uptime_seconds: "Uptime" };
const UNIT: Record<string, string> = { signal_dbm: " dBm", noise_dbm: " dBm", snr_db: " dB", ccq_percent: "%", tx_rate_mbps: " Mbps", rx_rate_mbps: " Mbps", charge_percent: "%", runtime_min: " min", input_voltage: " V", load_percent: "%", airmax_quality: "%", airmax_capacity: "%" };
const show = (k: string, v: any) => k === "uptime_seconds" ? uptime(v) : typeof v === "boolean" ? (v ? "Yes" : "No") : `${v}${UNIT[k] || ""}`;

export function SnmpDevicesPage() {
  const { can } = useAuth();
  const manage = can("network.manage");
  const toast = useToast();
  const [kind, setKind] = useState("");
  const list = useApi<any>(`/network/snmp-devices/?page_size=200${kind ? `&kind=${kind}` : ""}`, [kind]);
  const nodes = useApi<any>("/network/nodes/?page_size=200");
  const routers = useApi<any>("/network/routers/?page_size=200");
  const empty = { name: "", kind: "wireless_link", profile: "ubiquiti_airmax", node: "", router: "", reach: "agent", host: "", snmp_port: "161", community: "", link_peer: "", signal_alert_dbm: "-70", battery_alert_percent: "40", extra: "" };
  const [form, setForm] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const rows = results<any>(list.data);
  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true);
    let extra: any = {};
    if (form.extra.trim()) {
      for (const line of form.extra.split("\n")) { const [l, o] = line.split("="); if (l?.trim() && o?.trim()) extra[l.trim()] = o.trim(); }
    }
    const body: any = { name: form.name, kind: form.kind, profile: form.profile, node: form.node || null, router: form.router || null, reach: form.reach, host: form.host,
      snmp_port: Number(form.snmp_port) || 161, link_peer: form.link_peer, signal_alert_dbm: Number(form.signal_alert_dbm), battery_alert_percent: Number(form.battery_alert_percent), extra_oids: extra };
    if (form.community) body.community = form.community;
    try { form.id ? await patch(`/network/snmp-devices/${form.id}/`, body) : await post("/network/snmp-devices/", body); setForm(null); list.reload(); toast("Saved", "success"); }
    catch (x) { toast(err(x), "error"); }
    setBusy(false);
  };
  const check = async (d: any) => { try { const r = await post(`/network/snmp-devices/${d.id}/check/`); toast(r.detail, r.device?.status === "offline" ? "error" : "success"); list.reload(); } catch (x) { toast(err(x), "error"); } };
  const edit = (d: any) => setForm({ ...empty, ...d, node: d.node ? String(d.node) : "", router: d.router ? String(d.router) : "", snmp_port: String(d.snmp_port), community: "",
    signal_alert_dbm: String(d.signal_alert_dbm), battery_alert_percent: String(d.battery_alert_percent), extra: Object.entries(d.extra_oids || {}).map(([k, v]) => `${k}=${v}`).join("\n") });
  return (
    <div className="space-y-6">
      <PageHeader title="Wireless links, switches & UPS" subtitle="The radios that carry internet between towers, the switches in your cabinets and the batteries that keep sites up in a power cut — read every 5 minutes (read-only SNMP)."
        actions={<div className="flex gap-2"><Button variant="outline" href="/admin/devices/guide#links">Install guide</Button>{manage && <Button onClick={() => setForm({ ...empty })}><Plus className="h-4 w-4" />Add device</Button>}</div>} />
      <div className="grid gap-4 sm:grid-cols-4">
        <Stat label="Wireless links" value={rows.filter((d) => d.kind === "wireless_link").length} icon={RadioTower} tone="blue" />
        <Stat label="Switches" value={rows.filter((d) => d.kind === "switch").length} icon={Network} tone="slate" />
        <Stat label="UPS / batteries" value={rows.filter((d) => d.kind === "ups").length} icon={Battery} tone="green" />
        <Stat label="Need attention" value={rows.filter((d) => d.status !== "online").length} tone="red" />
      </div>
      <Card title="Devices" action={<Select aria-label="Type" value={kind} onChange={(e) => setKind(e.target.value)} placeholder="All types" options={KINDS} />}>
        {list.error ? <ErrorState error={list.error} retry={list.reload} /> : !list.data ? <Loading /> : (
          <Table rows={rows} noDetails empty="Nothing yet. Add your point-to-point radios, switches and UPS so NetPilot warns you before customers notice." columns={[
            { key: "name", label: "Name", render: (d: any) => <span><b>{d.name}</b><span className="block text-xs text-slate-500">{d.kind_label}{d.link_peer && ` → ${d.link_peer}`}</span></span> },
            { key: "host", label: "Address", render: (d: any) => <span className="font-mono text-xs">{d.host}</span> },
            { key: "node_name", label: "Site" },
            { key: "status", label: "Status", render: (d: any) => <span title={d.last_error}><Badge tone={d.status === "online" ? "green" : d.status === "degraded" ? "amber" : d.status === "offline" ? "red" : "slate"}>{d.status === "online" ? "OK" : d.status === "degraded" ? "Needs attention" : d.status === "offline" ? "Not answering" : "Not read yet"}</Badge></span> },
            { key: "readings", label: "Readings", render: (d: any) => <div className="flex max-w-md flex-wrap gap-x-3 gap-y-1 text-xs">{Object.entries(d.readings || {}).filter(([k]) => READ_LABEL[k] || !["at", "name", "model", "note"].includes(k)).slice(0, 8).map(([k, v]) => <span key={k}><span className="text-slate-500">{READ_LABEL[k] || k}:</span> <b>{show(k, v)}</b></span>)}</div> },
            { key: "problem", label: "Problem", render: (d: any) => d.problem ? <span className="text-xs text-amber-700 dark:text-amber-300">{d.problem}</span> : (d.readings?.note || "") },
            { key: "last_seen_at", label: "Last read", render: (d: any) => dt(d.last_seen_at) },
            { key: "a", label: "", render: (d: any) => <div className="flex gap-1"><Button size="sm" variant="outline" onClick={() => check(d)}><RefreshCw className="h-3.5 w-3.5" />Check</Button>
              {manage && <Button size="sm" variant="outline" onClick={() => edit(d)}>Edit</Button>}
              {manage && <Button size="sm" variant="outline" onClick={async () => { if (await confirmAction(`Stop watching ${d.name}?`)) { await del(`/network/snmp-devices/${d.id}/`); list.reload(); } }}>Remove</Button>}</div> },
          ]} />)}
      </Card>
      <Modal open={!!form} onClose={() => setForm(null)} title={form?.id ? `Edit ${form.name}` : "Add a device"} wide>
        {form && <form className="grid gap-3 md:grid-cols-2" onSubmit={save}>
          <Field label="Name *"><Input required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="e.g. Link Busia town → Tower B" /></Field>
          <Field label="What is it"><Select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value, profile: PROFILES[e.target.value][0].value })} options={KINDS} /></Field>
          <Field label="Brand / model" className="md:col-span-2"><Select value={form.profile} onChange={(e) => setForm({ ...form, profile: e.target.value })} options={PROFILES[form.kind]} /></Field>
          <Field label="Site *" hint="Its site agent reads the device"><Select value={form.node} onChange={(e) => setForm({ ...form, node: e.target.value })} placeholder="Choose site" options={results<any>(nodes.data).map((n) => ({ value: String(n.id), label: n.name }))} /></Field>
          <Field label="Connected to router (optional)"><Select value={form.router} onChange={(e) => setForm({ ...form, router: e.target.value })} placeholder="—" options={results<any>(routers.data).map((r) => ({ value: String(r.id), label: r.name }))} /></Field>
          <Field label="Device IP address *" hint="Its LAN address, e.g. 192.168.88.20"><Input required value={form.host} onChange={(e) => setForm({ ...form, host: e.target.value })} /></Field>
          <Field label="How NetPilot reaches it"><Select value={form.reach} onChange={(e) => setForm({ ...form, reach: e.target.value })} options={[{ value: "agent", label: "Through the site agent (behind Starlink — usual)" }, { value: "direct", label: "Directly (it has a public address)" }]} /></Field>
          <Field label="SNMP community" hint={form.id ? "Leave blank to keep the saved one" : "Read-only community set on the device (blank = public)"}><Input type="password" autoComplete="new-password" value={form.community} onChange={(e) => setForm({ ...form, community: e.target.value })} /></Field>
          <Field label="SNMP port"><Input type="number" value={form.snmp_port} onChange={(e) => setForm({ ...form, snmp_port: e.target.value })} /></Field>
          {form.kind === "wireless_link" && <>
            <Field label="Other end of the link" hint="e.g. Tower B"><Input value={form.link_peer} onChange={(e) => setForm({ ...form, link_peer: e.target.value })} /></Field>
            <Field label="Warn when signal is weaker than (dBm)" hint="-70 is a good limit for point-to-point"><Input type="number" value={form.signal_alert_dbm} onChange={(e) => setForm({ ...form, signal_alert_dbm: e.target.value })} /></Field>
          </>}
          {form.kind === "ups" && <Field label="Warn when battery falls below (%)"><Input type="number" value={form.battery_alert_percent} onChange={(e) => setForm({ ...form, battery_alert_percent: e.target.value })} /></Field>}
          <Field label="Extra readings (optional)" hint="One per line: Label=OID, e.g. Signal=1.3.6.1.4.1.17713.21.1.2.3.0" className="md:col-span-2"><Textarea rows={3} className="font-mono text-xs" value={form.extra} onChange={(e) => setForm({ ...form, extra: e.target.value })} /></Field>
          <div className="md:col-span-2"><Button type="submit" loading={busy}>Save</Button></div>
        </form>}
      </Modal>
    </div>
  );
}

/* ====================================================================== router upkeep */
export function RouterUpkeepPage() {
  const { can } = useAuth();
  const manage = can("network.manage");
  const toast = useToast();
  const routers = useApi<any>("/network/routers/?page_size=200");
  const tpls = useApi<any>("/network/config-templates/?page_size=200");
  const [sel, setSel] = useState<any>(null);
  const [state, setState] = useState<any>(null);
  const [tpl, setTpl] = useState<any>(null);
  const [apply, setApply] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const open = async (r: any) => { setSel(r); setState(null); try { setState(await get(`/network/routers/${r.id}/upkeep/`)); } catch (x) { toast(err(x), "error"); } };
  const act = async (action: string, ask?: string) => {
    if (ask && !(await confirmAction(ask))) return;
    try { const r = await post(`/network/routers/${sel.id}/upkeep/`, { action }); toast(r.detail, "success"); setState(await get(`/network/routers/${sel.id}/upkeep/`)); }
    catch (x) { toast(err(x), "error"); }
  };
  const saveTpl = async () => {
    setBusy(true);
    try { tpl.id ? await patch(`/network/config-templates/${tpl.id}/`, tpl) : await post("/network/config-templates/", tpl); setTpl(null); tpls.reload(); toast("Template saved", "success"); }
    catch (x) { toast(err(x), "error"); }
    setBusy(false);
  };
  const preview = async () => { try { const r = await post(`/network/config-templates/${apply.t.id}/apply/`, { routers: apply.ids }); setApply({ ...apply, preview: r }); } catch (x) { toast(err(x), "error"); } };
  const send = async () => {
    setBusy(true);
    try { const r = await post(`/network/config-templates/${apply.t.id}/apply/`, { routers: apply.ids, confirm: true }); setApply({ ...apply, done: r.results }); }
    catch (x) { toast(err(x), "error"); }
    setBusy(false);
  };
  const rs = results<any>(routers.data);
  const chk = state?.update_check?.data;
  return (
    <div className="space-y-6">
      <PageHeader title="Router upkeep" subtitle="Keep every MikroTik on current RouterOS and firmware, and send the same standard settings to many routers at once."
        actions={<Button variant="outline" href="/admin/devices/guide#mikrotik">MikroTik guide</Button>} />
      <Card title="RouterOS & firmware" subtitle="Check for updates first. Installing restarts the router (2–5 minutes offline) — do it at a quiet hour.">
        {!routers.data ? <Loading /> : <Table rows={rs} noDetails empty="No routers yet." columns={[
          { key: "name", label: "Router", render: (r: any) => <b>{r.name}</b> }, { key: "model", label: "Model" },
          { key: "routeros_version", label: "RouterOS", render: (r: any) => r.routeros_version || "—" },
          { key: "management", label: "Reached", render: (r: any) => r.management === "agent" ? "Site agent" : "Direct" },
          { key: "status", label: "Status", render: (r: any) => <Badge tone={r.status === "online" ? "green" : "red"}>{r.status}</Badge> },
          { key: "a", label: "", render: (r: any) => <Button size="sm" variant="outline" onClick={() => open(r)}>Updates</Button> }]} />}
      </Card>
      <Card title="Settings templates" subtitle="Write RouterOS lines once (DNS, time, SNMP, firewall, queues…) and send them to chosen routers. Each line runs on its own: one failing line doesn't stop the rest."
        action={manage && <Button size="sm" onClick={() => setTpl({ name: "", description: "", body: "" })}><Plus className="h-4 w-4" />New template</Button>}>
        {!tpls.data ? <Loading /> : <Table rows={results<any>(tpls.data)} noDetails empty="No templates yet. Example: DNS + time + SNMP for monitoring." columns={[
          { key: "name", label: "Template", render: (t: any) => <span><b>{t.name}</b><span className="block text-xs text-slate-500">{t.description}</span></span> },
          { key: "body", label: "Lines", render: (t: any) => t.body.split("\n").filter((l: string) => l.trim() && !l.trim().startsWith("#")).length },
          { key: "updated_at", label: "Changed", render: (t: any) => dt(t.updated_at) },
          { key: "a", label: "", render: (t: any) => <div className="flex gap-1">{manage && <><Button size="sm" variant="outline" onClick={() => setTpl(t)}>Edit</Button>
            <Button size="sm" onClick={() => setApply({ t, ids: [] })}>Send to routers</Button></>}</div> }]} />}
      </Card>

      <Modal open={!!sel} onClose={() => setSel(null)} title={sel ? `Updates — ${sel.name}` : ""} wide>
        {sel && <div className="space-y-3">
          {!state ? <Loading /> : <>
            {chk ? <div className="grid gap-2 sm:grid-cols-3">
              <Stat label="RouterOS installed" value={chk.installed || "?"} tone="slate" />
              <Stat label="Latest (stable)" value={chk.latest || "?"} tone={chk.latest && chk.installed && chk.latest !== chk.installed ? "amber" : "green"} />
              <Stat label="Firmware" value={`${chk.firmware || "?"}${chk.firmware_latest && chk.firmware_latest !== chk.firmware ? ` → ${chk.firmware_latest}` : ""}`} tone="slate" />
            </div> : <Alert tone="info">Not checked yet. Press "Check for updates".</Alert>}
            {chk?.status && <p className="text-sm text-slate-500">{chk.status} · checked {dt(state.update_check.at)}</p>}
            {manage && <div className="flex flex-wrap gap-2">
              <Button variant="outline" onClick={() => act("check")}>Check for updates</Button>
              <Button onClick={() => act("install", `Install the new RouterOS on ${sel.name}? It restarts and customers on it are offline for 2–5 minutes.`)}>Install RouterOS update</Button>
              <Button variant="outline" onClick={() => act("firmware", `Upgrade the RouterBOARD firmware on ${sel.name}? Do this after a RouterOS update; it restarts once more.`)}>Upgrade firmware</Button>
            </div>}
            {state.jobs?.length > 0 && <Table rows={state.jobs} noDetails columns={[{ key: "action", label: "Job" }, { key: "status", label: "Status", render: (j: any) => <Badge tone={j.status === "done" ? "green" : j.status === "failed" ? "red" : "blue"}>{j.status}</Badge> },
              { key: "detail", label: "Result", render: (j: any) => <span className="text-xs">{j.detail}</span> }, { key: "at", label: "When", render: (j: any) => dt(j.at) }]} />}
            <p className="text-xs text-slate-500">Behind Starlink the site agent does this within a minute. The router's NetPilot user needs the <b>test</b> and <b>reboot</b> rights for updates and templates (see the MikroTik guide).</p>
          </>}
        </div>}
      </Modal>

      <Modal open={!!tpl} onClose={() => setTpl(null)} title={tpl?.id ? `Edit ${tpl.name}` : "New template"} wide>
        {tpl && <div className="space-y-3">
          <Field label="Name"><Input value={tpl.name} onChange={(e) => setTpl({ ...tpl, name: e.target.value })} placeholder="DNS, time & SNMP" /></Field>
          <Field label="What it does"><Input value={tpl.description} onChange={(e) => setTpl({ ...tpl, description: e.target.value })} /></Field>
          <Field label="RouterOS lines" hint="As typed in Winbox → New Terminal. Lines starting with # are notes. Resetting the router, changing users or services and removing the RADIUS/tunnel settings are refused.">
            <textarea className="input font-mono text-xs" rows={12} value={tpl.body} onChange={(e) => setTpl({ ...tpl, body: e.target.value })}
              placeholder={"/ip dns set servers=1.1.1.1,8.8.8.8 allow-remote-requests=yes\n/system ntp client set enabled=yes servers=time.cloudflare.com\n/snmp set enabled=yes\n/snmp community set [find default=yes] name=<community> addresses=10.88.0.0/24"} /></Field>
          <Button loading={busy} onClick={saveTpl}>Save template</Button>
        </div>}
      </Modal>

      <Modal open={!!apply} onClose={() => setApply(null)} title={apply ? `Send "${apply.t.name}"` : ""} wide>
        {apply && <div className="space-y-3">
          {apply.done ? <>{apply.done.map((r: any) => <Alert key={r.router} tone={r.state === "failed" ? "error" : r.state === "waiting" ? "info" : "success"}>{r.router}: {r.detail}</Alert>)}<Button onClick={() => setApply(null)}>Done</Button></> : <>
            <p className="text-sm">Choose routers:</p>
            <div className="grid gap-1 sm:grid-cols-2">{rs.map((r) => <label key={r.id} className="flex items-center gap-2 text-sm"><input type="checkbox" checked={apply.ids.includes(r.id)}
              onChange={(e) => setApply({ ...apply, preview: null, ids: e.target.checked ? [...apply.ids, r.id] : apply.ids.filter((x: number) => x !== r.id) })} />{r.name}</label>)}</div>
            {apply.preview && <pre className="max-h-56 overflow-auto rounded-lg bg-slate-900 p-3 text-xs text-slate-100">{apply.preview.lines.join("\n")}</pre>}
            <div className="flex gap-2"><Button variant="outline" disabled={!apply.ids.length} onClick={preview}>Preview</Button>
              <Button disabled={!apply.preview} loading={busy} onClick={send}>Send to {apply.ids.length} router(s)</Button></div>
          </>}
        </div>}
      </Modal>
    </div>
  );
}
