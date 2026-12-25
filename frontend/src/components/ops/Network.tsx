"use client";
/** Router tools (look inside, check, restart, scripts), backups, RADIUS log, fibre map, OLT/ONUs, TR-069 devices. */
import dynamic from "next/dynamic";
import { usePathname, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { FIBRE_NAMES } from "@/lib/fibre";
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

const POINT_KINDS = ["pop", "olt", "closure", "splitter", "odb", "pole", "customer"].map((v) => ({ value: v, label: FIBRE_NAMES[v] }));
const CABLE_KINDS = ["trunk", "distribution", "drop"].map((v) => ({ value: v, label: FIBRE_NAMES[v] }));

export function Fiber() {
  const geo = useApi<any>("/ops/fiber-routes/geojson/");
  const { can } = useAuth();
  const manage = can("network.manage");
  return <TabbedPage title="Fibre map" subtitle="Your main sites, OLTs, closures, splitters and distribution boxes, and the cables between them." tabs={[
    { value: "map", label: "Map", render: () => geo.loading && !geo.data ? <Loading /> : geo.error && !geo.data ? <ErrorState error={geo.error} retry={geo.reload} /> : <FibreMapTools geo={geo.data} reload={geo.reload} manage={manage} /> },
    { value: "nodes", label: "Points", render: () => <ResourcePage title="Fibre points" endpoint="/ops/fiber-nodes/" canCreate={manage} canEdit={manage} canDelete={manage} createLabel="Add point"
      filters={[{ name: "kind", label: "Type", options: POINT_KINDS }]}
      columns={[{ key: "name", label: "Name" }, { key: "kind", label: "Type", render: (n: any) => FIBRE_NAMES[n.kind] || n.kind },
        { key: "ports", label: "Ports used", render: (n: any) => n.ports ? <span>{n.ports_used} / {n.ports}{n.ports_used >= n.ports ? <Badge tone="red">Full</Badge> : n.ports - n.ports_used <= 2 ? <Badge tone="amber">Nearly full</Badge> : null}</span> : "—" },
        { key: "latitude", label: "Location", render: (n: any) => <a className="link font-mono text-xs" target="_blank" rel="noreferrer" href={`https://www.google.com/maps?q=${n.latitude},${n.longitude}`}>{Number(n.latitude).toFixed(5)}, {Number(n.longitude).toFixed(5)}</a> },
        { key: "notes", label: "Notes" }]}
      fields={[{ name: "name", required: true, placeholder: "e.g. Busia market closure 1" }, { name: "kind", label: "Type", type: "select", required: true, options: POINT_KINDS },
        { name: "latitude", required: true, hint: "In Google Maps, press and hold the spot — the first number (Busia ≈ 0.46)" },
        { name: "longitude", required: true, hint: "The second number (Busia ≈ 34.11)" },
        { name: "ports", type: "number", label: "Ports (splitter/box size)" }, { name: "ports_used", type: "number", label: "Ports in use" }, { name: "notes" }]} /> },
    { value: "routes", label: "Cables", render: () => <ResourcePage title="Fibre cables" endpoint="/ops/fiber-routes/" canCreate={manage} canEdit={manage} canDelete={manage} createLabel="Add cable"
      filters={[{ name: "kind", label: "Type", options: CABLE_KINDS }]}
      columns={[{ key: "name", label: "Cable" }, { key: "kind", label: "Type", render: (r: any) => FIBRE_NAMES[r.kind] || r.kind }, { key: "cores", label: "Cores" },
        { key: "length_m", label: "Length", render: (r: any) => (r.length_m ? `${r.length_m.toLocaleString()} m` : "—") }]}
      fields={[{ name: "name", required: true, placeholder: "e.g. Market trunk A" }, { name: "kind", label: "Type", type: "select", options: CABLE_KINDS },
        { name: "from_node", label: "From point", type: "select", required: true, optionsFrom: { endpoint: "/ops/fiber-nodes/", label: "name" } },
        { name: "to_node", label: "To point", type: "select", required: true, optionsFrom: { endpoint: "/ops/fiber-nodes/", label: "name" } },
        { name: "cores", type: "number" }, { name: "length_m", type: "number", label: "Length (m)", hint: "Leave empty to work it out from the map" },
        { name: "coordinates", type: "json", label: "Bends on the way (optional)", hint: "Only if the cable doesn't run straight: [[lat, lng], [lat, lng]]" }]}
      defaults={{ kind: "distribution", cores: 12, coordinates: [] }} /> },
    { value: "care", label: "Capacity & cuts", render: () => <FibreCare manage={manage} /> },
  ]} />;
}

function FibreMapTools({ geo, reload, manage }: { geo: any; reload: () => void; manage: boolean }) {
  const toast = useToast();
  const [mode, setMode] = useState<"point" | "cable" | null>(null);
  const [pt, setPt] = useState<any>(null);          // new point form
  const [start, setStart] = useState<any>(null);    // cable: first point
  const [bends, setBends] = useState<[number, number][]>([]);
  const [cable, setCable] = useState<any>(null);    // cable form (after the end point)
  const [busy, setBusy] = useState(false);
  const stop = () => { setMode(null); setStart(null); setBends([]); setCable(null); setPt(null); };
  const savePoint = async () => {
    setBusy(true);
    try { await post("/ops/fiber-nodes/", pt); toast(`${pt.name} added`, "success"); setPt(null); reload(); }
    catch (e) { toast(err(e), "error"); } finally { setBusy(false); }
  };
  const saveCable = async () => {
    setBusy(true);
    try {
      const r = await post("/ops/fiber-routes/", { name: cable.name, kind: cable.kind, cores: cable.cores, from_node: start.id, to_node: cable.end.id,
        coordinates: [[start.lat, start.lng], ...bends, [cable.end.lat, cable.end.lng]] });
      toast(`${cable.name} added — ${Number(r.length_m || 0).toLocaleString()} m`, "success"); setStart(null); setBends([]); setCable(null); reload();
    } catch (e) { toast(err(e), "error"); } finally { setBusy(false); }
  };
  const hint = mode === "point" ? "Tap the map where the point is." : mode === "cable" ? (!start ? "Tap the point the cable starts from." : `From ${start.name}: tap the map for each bend, then tap the point it ends at.`) : "";
  return (<div className="space-y-3">
    {manage && <div className="flex flex-wrap items-center gap-2">
      <Button variant={mode === "point" ? "primary" : "outline"} onClick={() => (mode === "point" ? stop() : (stop(), setMode("point")))}>Add point on map</Button>
      <Button variant={mode === "cable" ? "primary" : "outline"} disabled={(geo?.features || []).filter((f: any) => f.geometry.type === "Point").length < 2}
        onClick={() => (mode === "cable" ? stop() : (stop(), setMode("cable")))}>Draw cable</Button>
      {mode && <><span className="text-sm text-slate-600 dark:text-slate-300">{hint}</span>
        {mode === "cable" && bends.length > 0 && <Button size="sm" variant="ghost" onClick={() => setBends(bends.slice(0, -1))}>Undo bend</Button>}
        <Button size="sm" variant="ghost" onClick={stop}>Done</Button></>}
    </div>}
    <FiberMapView data={geo} mode={mode}
      draft={start ? [[start.lat, start.lng], ...bends] : undefined}
      onMapClick={(lat, lng) => {
        if (mode === "point") setPt({ name: "", kind: "odb", latitude: lat, longitude: lng, ports: "" });
        else if (mode === "cable" && start) setBends([...bends, [lat, lng]]);
      }}
      onPointClick={(p) => {
        if (!start) { setStart(p); return; }
        if (p.id === start.id) { toast("Tap a different point to finish the cable", "info"); return; }
        setCable({ name: `${start.name} – ${p.name}`, kind: "distribution", cores: 12, end: p });
      }} />
    <Modal open={!!pt} onClose={() => !busy && setPt(null)} title="New fibre point">
      {pt && <div className="space-y-3">
        <p className="font-mono text-xs text-slate-500">{pt.latitude}, {pt.longitude}</p>
        <Field label="Name"><Input autoFocus value={pt.name} placeholder="e.g. Busia market box 3" onChange={(e) => setPt({ ...pt, name: e.target.value })} /></Field>
        <Field label="Type"><Select value={pt.kind} onChange={(e) => setPt({ ...pt, kind: e.target.value })} options={POINT_KINDS} /></Field>
        <Field label="Ports (splitter/box size, optional)"><Input type="number" min={0} value={pt.ports} onChange={(e) => setPt({ ...pt, ports: e.target.value })} /></Field>
        <div className="flex gap-2"><Button disabled={busy || !pt.name.trim()} onClick={savePoint}>{busy ? "Saving…" : "Save point"}</Button><Button variant="ghost" onClick={() => setPt(null)}>Cancel</Button></div>
      </div>}
    </Modal>
    <Modal open={!!cable} onClose={() => !busy && setCable(null)} title="New fibre cable">
      {cable && <div className="space-y-3">
        <p className="text-sm text-slate-600 dark:text-slate-300">{start?.name} → {cable.end.name}{bends.length ? ` · ${bends.length} bend${bends.length > 1 ? "s" : ""}` : ""}</p>
        <Field label="Name"><Input autoFocus value={cable.name} onChange={(e) => setCable({ ...cable, name: e.target.value })} /></Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Type"><Select value={cable.kind} onChange={(e) => setCable({ ...cable, kind: e.target.value })} options={CABLE_KINDS} /></Field>
          <Field label="Cores"><Input type="number" min={1} value={cable.cores} onChange={(e) => setCable({ ...cable, cores: e.target.value })} /></Field>
        </div>
        <div className="flex gap-2"><Button disabled={busy || !cable.name.trim()} onClick={saveCable}>{busy ? "Saving…" : "Save cable"}</Button><Button variant="ghost" onClick={() => setCable(null)}>Keep drawing</Button></div>
      </div>}
    </Modal>
  </div>);
}

function FibreCare({ manage }: { manage: boolean }) {
  const toast = useToast();
  const cuts = useApi<any>("/ops/fibre-care/cuts/");
  const boxes = useApi<any>("/ops/fibre-care/boxes/");
  const cfg = useApi<any>("/ops/fibre-care/settings/");
  const [f, setF] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const v = f || cfg.data || {};
  const save = async () => { setBusy(true); try { await post("/ops/fibre-care/settings/", f); toast("Saved", "success"); setF(null); cfg.reload(); boxes.reload(); } catch (e) { toast(err(e), "error"); } finally { setBusy(false); } };
  const check = async () => { setBusy(true); try { const r = await post("/ops/fibre-care/check/"); toast(`Checked — ${r.cuts?.now ?? 0} likely cut${r.cuts?.now === 1 ? "" : "s"}, ${r.boxes || 0} new box alert${r.boxes === 1 ? "" : "s"}`, "success"); cuts.reload(); boxes.reload(); } catch (e) { toast(err(e), "error"); } finally { setBusy(false); } };
  const rows = (boxes.data?.rows || []) as any[];
  const tight = rows.filter((r) => r.state !== "ok");
  return (<div className="space-y-4">
    <Card className="space-y-3 p-5">
      <div className="flex flex-wrap items-center gap-2"><h3 className="font-semibold">Likely fibre cuts</h3>
        {manage && <Button size="sm" variant="outline" className="ml-auto" disabled={busy} onClick={check}>Check now</Button>}</div>
      {cuts.loading && !cuts.data ? <Loading /> : (cuts.data?.rows || []).length === 0
        ? <p className="text-sm text-slate-500">None right now. When every fibre box behind a cable loses light at once, the cable shows in red on the map, an incident opens and your phone gets an alert. Customers are only messaged when you choose to.</p>
        : (cuts.data.rows as any[]).map((c) => <Alert key={c.id} tone="error"><b>{c.name}</b>{c.length_m ? ` (${c.length_m.toLocaleString()} m)` : ""} — since {dt(c.since)}. {c.incident && <a className="link" href="/noc/incidents">Incident {c.incident}</a>}</Alert>)}
      <p className="text-xs text-slate-500">For this to work, each fibre box needs its “Fed from” point (OLT &amp; fibre boxes → More → Set fibre point it&apos;s fed from) and the cables need their From/To points.</p>
    </Card>
    <Card className="space-y-3 p-5">
      <h3 className="font-semibold">Boxes filling up</h3>
      {boxes.loading && !boxes.data ? <Loading /> : rows.length === 0 ? <p className="text-sm text-slate-500">No points with a port count yet. Give your splitters and distribution boxes their number of ports in the Points tab.</p> :
        <Table columns={[{ key: "name", label: "Point" }, { key: "kind", label: "Type", render: (r: any) => FIBRE_NAMES[r.kind] || r.kind },
          { key: "used", label: "Used", render: (r: any) => `${r.used} / ${r.ports}` }, { key: "free", label: "Free" },
          { key: "state", label: "", render: (r: any) => r.state === "full" ? <Badge tone="red">Full</Badge> : r.state === "low" ? <Badge tone="amber">Nearly full</Badge> : <Badge tone="green">OK</Badge> }]}
          rows={[...tight, ...rows.filter((r) => r.state === "ok")]} />}
      <p className="text-xs text-slate-500">“Used” is the bigger of the number typed in and the fibre boxes linked to that point.</p>
    </Card>
    {cfg.data && <Card className="space-y-3 p-5">
      <h3 className="font-semibold">Automatic checks</h3>
      <label className="flex flex-wrap items-center gap-2 text-sm"><input type="checkbox" disabled={!manage} checked={!!v.box_alert} onChange={(e) => setF({ ...v, box_alert: e.target.checked })} />
        Phone alert when a box has <Input aria-label="Free ports" type="number" min={0} max={16} disabled={!manage} className="w-20" value={v.box_free_ports} onChange={(e) => setF({ ...v, box_free_ports: e.target.value })} /> free ports or fewer (and when it&apos;s full)</label>
      <label className="flex flex-wrap items-center gap-2 text-sm"><input type="checkbox" disabled={!manage} checked={!!v.cut_finder} onChange={(e) => setF({ ...v, cut_finder: e.target.checked })} />
        Fibre cut finder: flag a cable when <Input aria-label="Dark boxes" type="number" min={1} max={50} disabled={!manage} className="w-20" value={v.cut_min_boxes} onChange={(e) => setF({ ...v, cut_min_boxes: e.target.value })} /> or more boxes behind it lose light</label>
      {manage && <div className="flex gap-2"><Button disabled={!f || busy} onClick={save}>Save</Button>{f && <Button variant="ghost" onClick={() => setF(null)}>Cancel</Button>}</div>}
    </Card>}
  </div>);
}

export function Olt() {
  return <TabbedPage title="OLT & fibre boxes" tabs={[{ value: "boxes", label: "Fibre boxes", render: () => <OnuPage /> },
    { value: "signal", label: "Signal check", render: () => <FibreSignal /> }]} />;
}

export function Acs() {
  return <TabbedPage title="TR-069 customer routers" subtitle="Fibre customers' home routers, managed through GenieACS: status, Wi-Fi name, firmware, and changes sent straight to the router."
    tabs={[{ value: "devices", label: "Routers", render: () => <AcsDevices /> },
      { value: "weak", label: "Weak signal", render: () => <AcsWeak /> },
      { value: "connect", label: "GenieACS connection", render: () => <><AcsConnection /><AcsCareSettings /></> },
      { value: "setup", label: "Old setup (no PPPoE)", render: () => <AcsSetup /> }]} />;
}

const ACS_KINDS: Record<string, string> = { wifi: "Wi-Fi", pppoe: "PPPoE login", reboot: "Restart", factory_reset: "Factory reset" };
const ACS_STATE: Record<string, [string, "green" | "amber" | "red" | "slate"]> = {
  done: ["Done", "green"], queued: ["Waiting for router", "amber"], failed: ["Failed", "red"], sample: ["Sample — not sent", "slate"] };

function AcsWeak() {
  const w = useApi<any>("/ops/fibre-care/weak/");
  if (w.loading && !w.data) return <Loading />;
  if (w.error) return <ErrorState error={w.error} retry={w.reload} />;
  const rows = (w.data?.rows || []) as any[];
  return (<div className="space-y-3">
    <p className="text-sm text-slate-500">Customer routers whose fibre light got weaker this week compared with last week, or that are already weak. Fix them early — usually a dirty connector or a bent drop cable — before the customer calls. Your phone gets this list on Monday mornings.</p>
    <Card className="p-0"><Table empty="No weak or weakening routers. 👍" columns={[
      { key: "customer", label: "Customer", render: (r: any) => <span>{r.customer || <span className="text-slate-400">Not linked</span>} {r.sample && <Badge tone="slate">Sample</Badge>}</span> },
      { key: "serial", label: "Router", render: (r: any) => <span className="font-mono text-xs">{r.serial}</span> },
      { key: "rx_power", label: "Now", render: (r: any) => r.rx_power == null ? "—" : `${r.rx_power} dBm` },
      { key: "last_week", label: "Last week", render: (r: any) => r.last_week == null ? "—" : `${r.last_week} dBm` },
      { key: "this_week", label: "This week", render: (r: any) => r.this_week == null ? "—" : `${r.this_week} dBm` },
      { key: "why", label: "Why", render: (r: any) => <Badge tone={r.drop ? "amber" : "red"}>{r.why}</Badge> }]} rows={rows} /></Card>
  </div>);
}

function AcsCareSettings() {
  const toast = useToast();
  const { can, user } = useAuth();
  const owner = ["super_admin", "isp_owner"].includes(user?.role || "");
  const manage = can("network.manage");
  const cfg = useApi<any>("/ops/fibre-care/settings/");
  const [f, setF] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  if (!cfg.data) return null;
  const v = f || cfg.data;
  const save = async () => {
    setBusy(true);
    const body = { ...f }; if (!owner) delete body.welcome_setup;
    try { await post("/ops/fibre-care/settings/", body); toast("Saved", "success"); setF(null); cfg.reload(); } catch (e) { toast(err(e), "error"); } finally { setBusy(false); }
  };
  const tick = (k: string, label: React.ReactNode, ok = manage) => <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" disabled={!ok} checked={!!v[k]} onChange={(e) => setF({ ...v, [k]: e.target.checked })} /><span>{label}</span></label>;
  return (<Card className="mt-4 space-y-3 p-5">
    <h3 className="font-semibold">New routers, customers &amp; signal</h3>
    {tick("welcome_link", <>Link each new router to its customer automatically (same serial as their fibre box or equipment record)</>)}
    {tick("welcome_setup", <>Also put the customer&apos;s PPPoE login on a new router, so their internet works straight away <span className="text-slate-500">(owner only; never changes their plan or price). Leave this off unless only your own routers can reach GenieACS — a router that copies a customer&apos;s serial number would be given that customer&apos;s login. The “Set up from account” button is the safer way.</span></>, owner)}
    {tick("self_wifi", <>Customers can change their own Wi-Fi name and password in their portal (up to 5 times a day)</>)}
    <label className="flex flex-wrap items-center gap-2 text-sm"><input type="checkbox" disabled={!manage} checked={!!v.weak_alert} onChange={(e) => setF({ ...v, weak_alert: e.target.checked })} />
      Monday phone list of routers whose signal dropped <Input aria-label="Signal drop dB" type="number" step="0.5" min={1} max={10} disabled={!manage} className="w-20" value={v.weak_drop_db} onChange={(e) => setF({ ...v, weak_drop_db: e.target.value })} /> dB or more in a week</label>
    {manage && <div className="flex gap-2"><Button disabled={!f || busy} onClick={save}>Save</Button>{f && <Button variant="ghost" onClick={() => setF(null)}>Cancel</Button>}</div>}
  </Card>);
}

function AcsConnection() {
  const toast = useToast();
  const { can, user } = useAuth();
  const owner = ["super_admin", "isp_owner"].includes(user?.role || "");
  const c = useApi<any>("/ops/acs-devices/connection/");
  const [f, setF] = useState<any>(null);
  const [busy, setBusy] = useState("");
  if (c.loading && !c.data) return <Loading />;
  if (c.error) return <ErrorState error={c.error} retry={c.reload} />;
  const v = f || { url: c.data.url, username: c.data.username, password: "", auto_sync: c.data.auto_sync };
  const changed = !!f;
  const save = async () => {
    setBusy("save");
    try { await api("/ops/acs-devices/connection/", { method: "PUT", json: v }); toast("Saved", "success"); setF(null); c.reload(); }
    catch (e) { toast(err(e), "error"); } finally { setBusy(""); }
  };
  const test = async () => {
    setBusy("test");
    try { const r = await post("/ops/acs-devices/connection/test/"); toast(r.detail, r.ok ? "success" : "error"); }
    catch (e) { toast(err(e), "error"); } finally { setBusy(""); }
  };
  return (<div className="grid gap-4 lg:grid-cols-3">
    <Card className="space-y-3 p-5 lg:col-span-2">
      <div className="flex flex-wrap items-center gap-2"><h3 className="font-semibold">GenieACS server</h3>
        {c.data.url ? <Badge tone={c.data.last_error ? "red" : "green"}>{c.data.last_error ? "Problem" : "Connected"}</Badge> : <Badge tone="slate">Not connected — showing sample routers</Badge>}</div>
      <p className="text-sm text-slate-500">GenieACS is the free TR-069 server your fibre customers&apos; routers report to. Put its <b>NBI</b> address here (usually port 7557) — not the port the routers use (7547).</p>
      <Field label="GenieACS address (NBI)"><Input value={v.url || ""} disabled={!owner} placeholder="http://203.0.113.10:7557" onChange={(e) => setF({ ...v, url: e.target.value })} /></Field>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Username (if you set one)"><Input value={v.username || ""} disabled={!owner} autoComplete="off" onChange={(e) => setF({ ...v, username: e.target.value })} /></Field>
        <Field label={c.data.has_password ? "Password (saved — type to change)" : "Password"}><Input type="password" value={v.password || ""} disabled={!owner} autoComplete="new-password" onChange={(e) => setF({ ...v, password: e.target.value })} /></Field>
      </div>
      <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={!!v.auto_sync} disabled={!owner} onChange={(e) => setF({ ...v, auto_sync: e.target.checked })} /> Read the routers from GenieACS every 5 minutes</label>
      {c.data.last_error && <Alert tone="error">{c.data.last_error}</Alert>}
      <div className="flex flex-wrap gap-2">
        {owner && <Button disabled={!changed || !!busy} onClick={save}>{busy === "save" ? "Saving…" : "Save"}</Button>}
        {can("network.manage") && <Button variant="secondary" disabled={!c.data.url || changed || !!busy} onClick={test}>{busy === "test" ? "Testing…" : "Test connection"}</Button>}
        {changed && <Button variant="ghost" onClick={() => setF(null)}>Cancel</Button>}
      </div>
      {!owner && <p className="text-xs text-slate-500">Only the owner can change this connection.</p>}
    </Card>
    <Card className="space-y-2 p-5 text-sm">
      <h3 className="font-semibold">Status</h3>
      <p>Real routers: <b>{c.data.real_devices}</b></p>
      <p>Sample routers: <b>{c.data.sample_devices}</b>{c.data.real_devices > 0 && c.data.sample_devices > 0 ? " (hidden)" : ""}</p>
      <p>Last read: <b>{c.data.last_sync_at ? dt(c.data.last_sync_at) : "never"}</b></p>
      <p className="pt-2 text-xs text-slate-500">On each customer router set the ACS URL to your GenieACS address on port 7547 and periodic inform to 300 seconds. Changes use the standard TR-069 settings; a few router models name them differently.</p>
    </Card>
  </div>);
}

function AcsDevices() {
  const toast = useToast();
  const { can, user } = useAuth();
  const owner = ["super_admin", "isp_owner"].includes(user?.role || "");
  const conn = useApi<any>("/ops/acs-devices/connection/");
  const [k, setK] = useState(0);
  const [dev, setDev] = useState<any>(null);
  const [f, setF] = useState<any>({ kind: "wifi" });
  const [busy, setBusy] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const connected = !!conn.data?.url;
  const sync = async () => {
    setSyncing(true);
    try { const r = await post("/ops/acs-devices/sync/"); toast(r.mode === "live" ? `Read ${r.count} routers from GenieACS` : `GenieACS isn't connected — ${r.count} sample routers shown`, r.mode === "live" ? "success" : "info"); setK(k + 1); conn.reload(); }
    catch (e) { toast(err(e), "error"); } finally { setSyncing(false); }
  };
  const send = async () => {
    if (f.kind === "reboot" && !(await confirmAction(`Restart ${dev.serial}? The customer loses internet for about 2 minutes.`))) return;
    if (f.kind === "factory_reset" && !(await confirmAction(`Factory-reset ${dev.serial}? Everything on it is wiped — Wi-Fi name, password and PPPoE login — and the customer stays offline until it is set up again.`, { danger: true, okLabel: "Factory reset" }))) return;
    setBusy(true);
    try { const r = await post(`/ops/acs-devices/${dev.id}/command/`, f); toast(r.detail || "Sent", r.state === "failed" ? "error" : r.state === "queued" ? "info" : "success"); setDev(null); setK(k + 1); }
    catch (e) { toast(err(e), "error"); setK(k + 1); } finally { setBusy(false); }
  };
  const kinds = [{ value: "wifi", label: "Change Wi-Fi name / password" }, { value: "pppoe", label: "Change PPPoE login" }, { value: "reboot", label: "Restart" },
    ...(owner ? [{ value: "factory_reset", label: "Factory reset" }] : [])];
  const last = (d: any) => (d.pending || [])[(d.pending || []).length - 1];
  return (<div className="space-y-4">
    <div className="flex flex-wrap items-center gap-2">
      {!conn.loading && !connected && <Alert tone="info" className="flex-1">GenieACS isn&apos;t connected, so these are sample routers and nothing is sent. Connect it in the GenieACS connection tab.</Alert>}
      <div className="ml-auto">{can("network.manage") && <Button variant="secondary" disabled={syncing} onClick={sync}>{syncing ? "Checking…" : "Check GenieACS now"}</Button>}</div>
    </div>
    <ResourcePage key={k} title="Customer routers" endpoint="/ops/acs-devices/"
      filters={[{ name: "online", label: "Status", options: [{ value: "true", label: "Online" }, { value: "false", label: "Offline" }] }]}
      columns={[{ key: "serial", label: "Serial", render: (d: any) => <span className="font-mono text-xs">{d.serial} {d.is_demo && <Badge tone="slate">Sample</Badge>}</span> },
        { key: "model", label: "Model", render: (d: any) => [d.manufacturer, d.model].filter(Boolean).join(" ") || "—" },
        { key: "customer_name", label: "Customer", render: (d: any) => d.customer_name || <span className="text-slate-400">Not linked</span> },
        { key: "ssid", label: "Wi-Fi name" }, { key: "pppoe_username", label: "PPPoE user" },
        { key: "rx_power", label: "Fibre signal", render: (d: any) => d.rx_power == null ? "—" : <span className={d.rx_power < -27 ? "text-red-600" : d.rx_power < -25 ? "text-amber-600" : ""}>{d.rx_power} dBm</span> },
        { key: "online", label: "Status", render: (d: any) => d.online ? <Badge tone="green">Online</Badge> : <Badge tone="red">Offline</Badge> },
        dateCol("last_inform_at", "Last check-in"),
        { key: "pending", label: "Last change", render: (d: any) => { const p = last(d); if (!p) return "—"; const [t, tone] = ACS_STATE[p.state] || ["Saved", "slate"]; return <span className="text-xs">{ACS_KINDS[p.kind] || p.kind} <Badge tone={tone}>{t}</Badge></span>; } }]}
      fields={[{ name: "customer", label: "Customer this router belongs to", type: "customer" }]}
      canEdit={can("network.manage")}
      actions={can("network.provision") || can("network.manage") ? [{ label: "Change / restart", onClick: (d: any) => { setF({ kind: "wifi", ssid: d.ssid || "" }); setDev(d); } },
        { label: "Set up from account", onClick: async (d: any) => {
          if (!d.customer) { toast("Link the router to its customer first (pencil button)", "info"); return; }
          if (!(await confirmAction(`Put ${d.customer_name}'s PPPoE login on ${d.serial}? Their plan and price don't change.`))) return;
          try { const r = await post(`/ops/acs-devices/${d.id}/welcome/`); toast(r.detail || "Done", r.result === "failed" ? "error" : "success"); setK(k + 1); } catch (e) { toast(err(e), "error"); }
        } }] : []} />
    <Modal open={!!dev} onClose={() => !busy && setDev(null)} title={`Send to ${dev?.serial || ""}`}>
      <div className="space-y-3">
        {dev?.is_demo && <Alert tone="info">This is a sample router — nothing will actually be sent.</Alert>}
        <Field label="What"><Select value={f.kind} onChange={(e) => setF({ kind: e.target.value, ssid: e.target.value === "wifi" ? dev?.ssid || "" : undefined, username: e.target.value === "pppoe" ? dev?.pppoe_username || "" : undefined })} options={kinds} /></Field>
        {f.kind === "wifi" && <><Field label="Wi-Fi name" hint="Up to 32 characters"><Input value={f.ssid || ""} maxLength={32} onChange={(e) => setF({ ...f, ssid: e.target.value })} /></Field>
          <Field label="New Wi-Fi password" hint="8–63 characters; leave empty to keep the old one"><Input type="password" autoComplete="new-password" value={f.wifi_password || ""} maxLength={63} onChange={(e) => setF({ ...f, wifi_password: e.target.value })} /></Field></>}
        {f.kind === "pppoe" && <><p className="text-xs text-slate-500">Must match the customer&apos;s PPPoE account, or the router won&apos;t get internet.</p>
          <Field label="Username"><Input value={f.username || ""} onChange={(e) => setF({ ...f, username: e.target.value })} /></Field>
          <Field label="Password"><Input type="password" autoComplete="new-password" value={f.password || ""} onChange={(e) => setF({ ...f, password: e.target.value })} /></Field></>}
        {f.kind === "reboot" && <p className="text-sm text-slate-600 dark:text-slate-300">The router restarts — the customer is offline for about 2 minutes.</p>}
        {f.kind === "factory_reset" && <Alert tone="error">Wipes the router back to factory settings. Only use this when a router is stuck and you can set it up again.</Alert>}
        {dev?.welcome_note && <p className="text-xs text-slate-500">New-router check: {dev.welcome_note}</p>}
        {!!(dev?.pending || []).length && <div className="rounded-xl bg-slate-50 p-3 text-xs dark:bg-white/5"><p className="mb-1 font-medium">Recent changes</p>
          {(dev.pending as any[]).slice(-4).reverse().map((p, i) => <p key={i}>{dt(p.at)} · {ACS_KINDS[p.kind] || p.kind} · {(ACS_STATE[p.state] || ["Saved"])[0]}{p.detail ? ` — ${p.detail}` : ""} · {p.who || p.by}</p>)}</div>}
        <div className="flex gap-2"><Button disabled={busy || (f.kind === "wifi" && !f.ssid && !f.wifi_password) || (f.kind === "pppoe" && (!f.username || !f.password))} variant={f.kind === "factory_reset" ? "danger" : "primary"} onClick={send}>{busy ? "Sending…" : f.kind === "reboot" ? "Restart router" : f.kind === "factory_reset" ? "Factory reset" : "Send"}</Button>
          <Button variant="ghost" disabled={busy} onClick={() => setDev(null)}>Cancel</Button></div>
      </div>
    </Modal>
  </div>);
}
