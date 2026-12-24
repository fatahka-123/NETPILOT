"use client";
/** Router tools (look inside, check, restart, scripts), backups, RADIUS log, fibre map, OLT/ONUs, TR-069 devices. */
import dynamic from "next/dynamic";
import { usePathname, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { FibreSignal } from "@/components/ops/DeviceCare";
import { confirmAction } from "@/components/Dialogs";
import { Alert, Badge, Button, Card, ErrorState, Field, Input, Loading, Modal, PageHeader, Select, Table, useToast } from "@/components/ui";
import { api, download, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { AcsSetup } from "./Favorites";
import { OnuPage } from "./Fibre";

const CoverageMap = dynamic(() => import("@/components/CoverageMap"), { ssr: false, loading: () => <div className="h-[420px] animate-pulse rounded-2xl bg-slate-100 dark:bg-white/5" /> });
const FiberMapView = dynamic(() => import("./FiberMapView"), { ssr: false, loading: () => <div className="h-[420px] animate-pulse rounded-2xl bg-slate-100 dark:bg-white/5" /> });
const err = (e: any) => e?.message || "Something went wrong";

const PATHS: [string, string][] = [["interface", "Interfaces"], ["ip/address", "IP addresses"], ["ip/pool", "IP pools"], ["ip/dhcp-server/lease", "DHCP leases"],
  ["ip/arp", "ARP table"], ["ip/route", "Routes"], ["ppp/active", "PPPoE online"], ["ppp/secret", "PPPoE logins"], ["ppp/profile", "PPP profiles"],
  ["ip/hotspot", "Hotspot servers"], ["ip/hotspot/active", "Hotspot online"], ["ip/hotspot/user", "Hotspot users"], ["ip/hotspot/ip-binding", "IP bindings"],
  ["queue/simple", "Queues"], ["interface/bridge", "Bridges"], ["interface/bridge/port", "Bridge ports"], ["interface/wireless", "Wireless"],
  ["interface/wifi", "Wi-Fi (v7)"], ["file", "Files"], ["user", "Router users"], ["ip/firewall/nat", "NAT rules"], ["ip/dns", "DNS"], ["radius", "RADIUS"],
  ["system/resource", "Resources"], ["system/health", "Health (temp/voltage)"], ["system/routerboard", "Routerboard"]];

function RowsTable({ rows }: { rows: any[] }) {
  if (!rows?.length) return <p className="text-sm text-slate-500">Nothing here.</p>;
  const keys = Array.from(new Set(rows.flatMap((r) => Object.keys(r)))).filter((k) => k !== "simulated").slice(0, 10);
  return <div className="overflow-x-auto"><table className="w-full text-left text-xs"><thead><tr>{keys.map((k) => <th key={k} className="border-b px-2 py-1 font-semibold dark:border-white/10">{k}</th>)}</tr></thead>
    <tbody>{rows.map((r, i) => <tr key={i} className="border-b border-slate-100 dark:border-white/5">{keys.map((k) => <td key={k} className="px-2 py-1 font-mono">{String(r[k] ?? "")}</td>)}</tr>)}</tbody></table></div>;
}

function Script({ path }: { path: string }) {
  const { data, loading } = useApi<any>(path, [path]);
  return loading ? <Loading /> : <div><div className="mb-2 flex justify-end"><Button size="sm" variant="outline" onClick={() => navigator.clipboard.writeText(data?.script || "")}>Copy</Button></div>
    <pre className="max-h-96 overflow-auto rounded-lg bg-slate-900 p-3 text-xs text-slate-100">{data?.script || data?.error}</pre></div>;
}

export function RouterTools() { return <Suspense><RouterToolsInner /></Suspense>; }
function RouterToolsInner() {
  const sp = useSearchParams();
  const lbBase = (usePathname() || "").startsWith("/admin") ? "/admin/ops" : "/noc";
  const toast = useToast();
  const { can } = useAuth();
  const routers = useApi<any>("/network/routers/?page_size=200");
  const [rid, setRid] = useState(sp.get("router") || "");
  const [path, setPath] = useState("interface");
  const [lb, setLb] = useState<any>({ mode: "failover", wan1: "ether1", wan2: "ether2" });
  const list = [...(routers.data?.results || [])].sort((a: any, b: any) => Number(a.is_demo) - Number(b.is_demo));  // real routers first
  const id = rid || (list[0] ? String(list[0].id) : "");
  const r = list.find((x: any) => String(x.id) === id);
  const explore = useApi<any>(id ? `/ops/routers/${id}/explore/?path=${path}` : null, [id, path]);
  const diag = useApi<any>(id ? `/ops/routers/${id}/diagnostics/` : null, [id]);
  const disc = useApi<any>(id ? `/ops/routers/${id}/discovery/` : null, [id]);
  const logs = useApi<any>(id ? `/ops/routers/${id}/logs/` : null, [id]);
  const hist = useApi<any>(id ? `/ops/routers/${id}/offline-history/` : null, [id]);
  const act = async (tool: string, body: any, msg: string, ask?: string) => {
    if (ask && !(await confirmAction(ask))) return;
    try { await post(`/ops/routers/${id}/${tool}/`, body); toast(msg, "success"); routers.reload(); } catch (e) { toast(err(e), "error"); }
  };
  if (routers.loading) return <Loading />;
  if (!list.length) return <Alert tone="info">Add a MikroTik router in Network first.</Alert>;
  return (<div className="space-y-4">
    <PageHeader title="Router tools" subtitle="Look inside a MikroTik (read-only, passwords hidden), check it, restart it, switch its hotspot, and get ready-made scripts."
      actions={<div className="w-64"><Select value={id} onChange={(e) => setRid(e.target.value)} options={list.map((x: any) => ({ value: String(x.id), label: `${x.name}${x.is_demo ? " (sample)" : ""} — ${x.status}` }))} /></div>} />
    {can("network.change") || can("network.manage") || can("network.provision") ? <Card title="Actions"><div className="flex flex-wrap items-center gap-2">
      {(can("network.change") || can("network.provision")) && <Button variant="outline" onClick={() => act("reboot", {}, "Restart sent — the router is back in about a minute", `Restart ${r?.name} now? Everyone on it drops for about a minute.`)}>Restart router</Button>}
      {(can("network.change") || can("network.manage")) && <Button variant="outline" onClick={() => act("hotspot", { enabled: true }, "Wi-Fi login page is on")}>Hotspot login page on</Button>}
      {can("network.manage") && <Button variant="outline" href="/admin/ops/hotspot-server">Disable hotspot server…</Button>}
      {can("network.manage") && <div className="flex items-center gap-2"><span className="text-sm">Restart daily at</span>
        <Input key={`${id}-${r?.auto_reboot_at || ""}`} type="time" className="w-28" aria-label="Daily restart time" defaultValue={r?.auto_reboot_at?.slice(0, 5) || ""}
          onBlur={(e) => { const was = r?.auto_reboot_at?.slice(0, 5) || ""; if (e.target.value !== was) act("auto-reboot", { time: e.target.value }, e.target.value ? `Will restart daily at ${e.target.value}` : "Daily restart off"); }} /></div>}
      {can("network.manage") && <Button variant="outline" onClick={async () => {
        try { const x: any = await post("/ops/router-backups/", { router: id }); toast(x.detail || (x.ok ? "Backup saved" : `Backup failed: ${x.error}`), x.detail ? "info" : x.ok ? "success" : "error"); }
        catch (e) { toast(err(e), "error"); } }}>Back up now</Button>}
    </div></Card> : null}
    <TabbedPage title="" tabs={[
      { value: "diag", label: "Diagnostics", render: () => diag.loading ? <Loading /> : <Card>{diag.data?.error && <Alert tone="error">{diag.data.error}</Alert>}
        <div className="space-y-2">{(diag.data?.checks || []).map((c: any) => <div key={c.check} className="flex gap-3 rounded-lg border border-slate-100 p-3 text-sm dark:border-white/10">
          <span className={c.ok ? "text-emerald-600" : "text-red-600"}>{c.ok ? "✓" : "✕"}</span><div><b>{c.check}</b> <span className="text-slate-500">— {c.detail}</span>{c.fix && <p className="mt-1 text-amber-700 dark:text-amber-300">{c.fix}</p>}</div></div>)}</div>
        <Button className="mt-3" size="sm" variant="outline" onClick={diag.reload}>Run again</Button></Card> },
      { value: "explore", label: "Look inside", render: () => <Card action={<div className="w-56"><Select value={path} onChange={(e) => setPath(e.target.value)} options={PATHS.map(([v, l]) => ({ value: v, label: l }))} /></div>}>
        {explore.loading ? <Loading /> : explore.data?.error ? <Alert tone="warning">{explore.data.error}</Alert> : <RowsTable rows={explore.data?.rows || []} />}</Card> },
      { value: "discovery", label: "Devices on the network", render: () => <Card>{disc.loading ? <Loading /> : disc.data?.error ? <Alert tone="warning">{disc.data.error}</Alert> :
        <Table rows={(disc.data?.rows || []).map((d: any, i: number) => ({ id: i, ...d }))} columns={[{ key: "ip", label: "IP" }, { key: "mac", label: "MAC" }, { key: "hostname", label: "Name" }, { key: "source", label: "Seen via" }, { key: "user", label: "Customer / code" }, { key: "status", label: "Status" }]} />}</Card> },
      { value: "logs", label: "Router log", render: () => <Card>{logs.loading ? <Loading /> : logs.data?.error ? <Alert tone="warning">{logs.data.error}</Alert> : <RowsTable rows={(logs.data?.rows || []).slice().reverse()} />}</Card> },
      { value: "offline", label: "Offline history", render: () => <Card><Table rows={(hist.data?.rows || []).map((h: any, i: number) => ({ id: i, ...h }))} empty="No outages recorded." columns={[dateCol("date", "When"), { key: "title", label: "What" }, { key: "severity", label: "Severity" }, dateCol("resolved_at", "Fixed")]} /></Card> },
      { value: "lb", label: "Two internet lines", render: () => <Card>
        <Alert tone="info" className="mb-3">NetPilot can set this up on the router for you, with live link checks and an automatic undo: open <a className="link" href={`${lbBase}/load-balance?router=${id}`}>Load balance</a>. The script below is for routers NetPilot can&apos;t reach.</Alert>
        <p className="mb-3 text-sm text-slate-500">Add a second line (fibre, 4G or a second dish): <b>backup only</b> switches over when Starlink drops; <b>share the load</b> uses both at once.</p>
        <div className="mb-3 grid gap-3 sm:grid-cols-5"><Field label="Mode"><Select value={lb.mode} onChange={(e) => setLb({ ...lb, mode: e.target.value })} options={[{ value: "failover", label: "Backup only" }, { value: "pcc", label: "Share the load" }]} /></Field>
          <Field label="Main port"><Input value={lb.wan1} onChange={(e) => setLb({ ...lb, wan1: e.target.value })} /></Field><Field label="Second port"><Input value={lb.wan2} onChange={(e) => setLb({ ...lb, wan2: e.target.value })} /></Field>
          <Field label="Main gateway"><Input value={lb.gw1 || ""} onChange={(e) => setLb({ ...lb, gw1: e.target.value })} /></Field><Field label="Second gateway"><Input value={lb.gw2 || ""} onChange={(e) => setLb({ ...lb, gw2: e.target.value })} /></Field></div>
        <Script path={`/ops/routers/${id}/load-balance/?${new URLSearchParams(lb).toString()}`} /></Card> },
      { value: "qos", label: "Fair sharing (QoS)", render: () => <Card><p className="mb-3 text-sm text-slate-500">When the line is busy everyone gets an equal share, and calls go first.</p><Script path={`/ops/routers/${id}/qos/`} /></Card> },
    ]} />
  </div>);
}

export function Backups() {
  const toast = useToast();
  const { can } = useAuth();
  const [restore, setRestore] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const preview = async (b: any) => { try { const r = await post(`/ops/router-backups/${b.id}/restore/`, {}); setRestore({ b, lines: r.lines }); } catch (e) { toast(err(e), "error"); } };
  const send = async () => {
    setBusy(true);
    try { const r = await post(`/ops/router-backups/${restore.b.id}/restore/`, { confirm: true }); toast(r.detail || "Sent", "success"); setRestore(null); }
    catch (e) { toast(err(e), "error"); }
    setBusy(false);
  };
  const st = useApi<any[]>("/ops/router-backups/status/");
  const [k, setK] = useState(0);
  const now = async (r: any) => {
    try { const x = await post("/ops/router-backups/", { router: r.router_id }); toast(x.detail || (x.ok ? "Backup saved" : `Backup failed: ${x.error}`), x.detail ? "info" : x.ok ? "success" : "error"); st.reload(); setK(k + 1); }
    catch (e) { toast(err(e), "error"); }
  };
  const STATE: Record<string, [string, string]> = { ok: ["green", "Up to date"], old: ["amber", "Out of date"], never: ["red", "No good backup yet"] };
  return (<>
    <Card title="Each router" subtitle="Every router gets one good backup a day. Routers behind Starlink are read through their site agent, so an agent that isn't running means no backups.">
      {st.error ? <ErrorState error={st.error} retry={st.reload} /> : !st.data ? <Loading /> :
        <Table noDetails rows={st.data.map((r: any) => ({ ...r, id: r.router_id }))} empty="No managed routers yet."
          columns={[{ key: "router", label: "Router", render: (r: any) => <span className="flex items-center gap-1.5">{r.router}{r.sample && <Badge tone="violet">Sample</Badge>}</span> },
            { key: "state", label: "Backup", render: (r: any) => <Badge tone={STATE[r.state][0]}>{STATE[r.state][1]}</Badge> },
            { key: "last_good_at", label: "Last good backup", render: (r: any) => (r.last_good_at ? dt(r.last_good_at) : "—") },
            { key: "last_error", label: "Last problem", render: (r: any) => <span className="text-xs text-slate-500">{r.last_error || "—"}</span> },
            { key: "act", label: "", render: (r: any) => can("network.manage") ? <Button size="sm" variant="outline" onClick={() => now(r)}>Back up now</Button> : null }]} />}
    </Card>
    <ResourcePage key={k} title="Router backups" subtitle="The latest 7 good backups of each router are kept. Download one as a script, or put back what a router lost (nothing existing is removed)." endpoint="/ops/router-backups/"
      filters={[{ name: "router", label: "Router", optionsFrom: { endpoint: "/network/router-choices/", label: "name" } }]}
      columns={[dateCol("created_at", "Saved"), { key: "router_name", label: "Router" }, { key: "sections", label: "Sections" }, { key: "ok", label: "OK", render: (b: any) => b.ok ? <Badge tone="green">yes</Badge> : <Badge tone="red">failed</Badge> }, { key: "error", label: "Problems" }]}
      actions={[{ label: "Download script", onClick: (b: any) => download(`/ops/router-backups/${b.id}/script/`, `${b.router_name}-backup.rsc`), show: (b: any) => b.ok },
        { label: "Restore to router", onClick: preview, show: (b: any) => b.ok && can("network.change") }]} />
    <Modal open={!!restore} onClose={() => setRestore(null)} title={restore ? `Restore ${restore.b.router_name}` : ""} wide>
      {restore && <div className="space-y-3">
        <Alert tone="info">Only what's missing is added back — entries the router still has stay as they are. Logins with passwords and the RADIUS secret are never in a backup (customers' logins come from RADIUS anyway).</Alert>
        <pre className="max-h-72 overflow-auto rounded-lg bg-slate-900 p-3 text-xs text-slate-100">{restore.lines.join("\n")}</pre>
        <Button loading={busy} onClick={send}>Send to {restore.b.router_name}</Button>
      </div>}
    </Modal>
  </>);
}

export function RadiusLog() {
  const { data, loading, reload } = useApi<any>("/ops/radius-log/");
  return (<div className="space-y-4"><PageHeader title="RADIUS log" subtitle="Every sign-in attempt RADIUS answered: Accept = let in, Reject = refused (unpaid, expired, wrong password)." actions={<Button variant="outline" onClick={reload}>Refresh</Button>} />
    {loading ? <Loading /> : <>{data.note && <Alert tone="info">{data.note}</Alert>}<Card><Table rows={(data.rows || []).map((r: any, i: number) => ({ id: i, ...r }))} empty="No sign-ins yet." columns={[dateCol("at", "When"), { key: "username", label: "Login" }, { key: "result", label: "Answer", render: (r: any) => <Badge tone={String(r.result).includes("Accept") ? "green" : "red"}>{r.result}</Badge> }]} /></Card></>}
  </div>);
}

export function Fiber() {
  const geo = useApi<any>("/ops/fiber-routes/geojson/");
  return <TabbedPage title="Fibre map" subtitle="POPs, OLTs, closures, splitters, distribution boxes and the cables between them." tabs={[
    { value: "map", label: "Map", render: () => geo.loading ? <Loading /> : <FiberMapView data={geo.data} /> },
    { value: "nodes", label: "Points", render: () => <ResourcePage title="Fibre points" endpoint="/ops/fiber-nodes/" canCreate canEdit canDelete createLabel="Add point"
      filters={[{ name: "kind", label: "Type", options: ["pop", "olt", "closure", "splitter", "odb", "pole", "customer"] }]}
      columns={[{ key: "name", label: "Name" }, { key: "kind", label: "Type" }, { key: "ports", label: "Ports" }, { key: "ports_used", label: "Used" }, { key: "latitude", label: "Lat" }, { key: "longitude", label: "Lng" }]}
      fields={[{ name: "name", required: true }, { name: "kind", type: "select", required: true, options: ["pop", "olt", "closure", "splitter", "odb", "pole", "customer"] }, { name: "latitude", required: true }, { name: "longitude", required: true }, { name: "ports", type: "number" }, { name: "ports_used", type: "number" }, { name: "notes" }]} /> },
    { value: "routes", label: "Cables", render: () => <ResourcePage title="Fibre cables" endpoint="/ops/fiber-routes/" canCreate canEdit canDelete createLabel="Add cable"
      columns={[{ key: "name", label: "Cable" }, { key: "kind", label: "Type" }, { key: "cores", label: "Cores" }, { key: "length_m", label: "Length (m)" }]}
      fields={[{ name: "name", required: true }, { name: "kind", type: "select", options: ["trunk", "distribution", "drop"] }, { name: "cores", type: "number" }, { name: "coordinates", type: "json", hint: "[[lat, lng], [lat, lng], …]" }, { name: "from_node", type: "select", optionsFrom: { endpoint: "/ops/fiber-nodes/", label: "name" } }, { name: "to_node", type: "select", optionsFrom: { endpoint: "/ops/fiber-nodes/", label: "name" } }, { name: "length_m", type: "number" }]} /> },
  ]} />;
}

export function Olt() {
  return <TabbedPage title="OLT & fibre boxes" tabs={[{ value: "boxes", label: "Fibre boxes", render: () => <OnuPage /> },
    { value: "signal", label: "Signal check", render: () => <FibreSignal /> }]} />;
}

export function Acs() {
  return <TabbedPage title="TR-069 customer routers" tabs={[{ value: "devices", label: "Devices", render: () => <AcsDevices /> },
    { value: "setup", label: "Old setup (no PPPoE)", render: () => <AcsSetup /> }]} />;
}
function AcsDevices() {
  const toast = useToast();
  const { can } = useAuth();
  const [k, setK] = useState(0);
  const [dev, setDev] = useState<any>(null);
  const [f, setF] = useState<any>({ kind: "wifi" });
  return (<div className="space-y-4">
    <PageHeader title="Devices" subtitle="Customer routers managed remotely (GenieACS): online status, fibre signal, Wi-Fi name, and changes sent at their next check-in. Without GenieACS connected you see sample data."
      actions={can("network.manage") && <Button onClick={async () => { try { const r = await post("/ops/acs-devices/sync/"); toast(`${r.count} devices (${r.mode})`, "success"); setK(k + 1); } catch (e) { toast(err(e), "error"); } }}>Refresh</Button>} />
    <ResourcePage key={k} title="Devices" endpoint="/ops/acs-devices/" filters={[{ name: "online", label: "Status", options: [{ value: "true", label: "Online" }, { value: "false", label: "Offline" }] }]}
      columns={[{ key: "serial", label: "Serial" }, { key: "model", label: "Model" }, { key: "ssid", label: "Wi-Fi name" }, { key: "ip_address", label: "IP" }, { key: "rx_power", label: "RX (dBm)" },
        { key: "online", label: "Status", render: (d: any) => d.online ? <Badge tone="green">online</Badge> : <Badge tone="red">offline</Badge> }, dateCol("last_inform_at", "Last check-in"), { key: "customer_name", label: "Customer" }]}
      actions={can("network.provision") || can("network.manage") ? [{ label: "Change / restart", onClick: (d: any) => setDev(d) }] : []} />
    <Modal open={!!dev} onClose={() => setDev(null)} title={`Send to ${dev?.serial}`}>
      <div className="space-y-3"><Field label="What"><Select value={f.kind} onChange={(e) => setF({ kind: e.target.value })} options={[{ value: "wifi", label: "Change Wi-Fi name/password" }, { value: "pppoe", label: "Change PPPoE login" }, { value: "reboot", label: "Restart" }, { value: "factory_reset", label: "Factory reset (owner)" }]} /></Field>
        {f.kind === "wifi" && <><Field label="Wi-Fi name"><Input value={f.ssid || ""} onChange={(e) => setF({ ...f, ssid: e.target.value })} /></Field><Field label="Wi-Fi password"><Input type="password" value={f.wifi_password || ""} onChange={(e) => setF({ ...f, wifi_password: e.target.value })} /></Field></>}
        {f.kind === "pppoe" && <><Field label="Username"><Input value={f.username || ""} onChange={(e) => setF({ ...f, username: e.target.value })} /></Field><Field label="Password"><Input type="password" value={f.password || ""} onChange={(e) => setF({ ...f, password: e.target.value })} /></Field></>}
        <Button onClick={async () => { try { await post(`/ops/acs-devices/${dev.id}/command/`, f); toast("Queued for the device's next check-in", "success"); setDev(null); setK(k + 1); } catch (e) { toast(err(e), "error"); } }}>Send</Button></div>
    </Modal>
  </div>);
}
