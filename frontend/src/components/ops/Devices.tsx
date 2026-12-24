"use client";
/** Devices: every piece of network equipment in one place (health + performance), and one "Add a device" guide.
 *  Each device type keeps its own page for setup and actions; these pages only gather and link. */
import clsx from "clsx";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Antenna, ArrowRight, Battery, BookOpen, Box, CheckCircle2, Cpu, Network, Radio, RadioTower, RefreshCw, Router as RouterIcon, Satellite, Search, Server, Smartphone, Wifi } from "lucide-react";
import { Badge, Button, Card, ErrorState, Loading, PageHeader } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { useApi } from "@/lib/hooks";

const ICONS: Record<string, any> = { starlink: Satellite, router: RouterIcon, access_point: Wifi, customer_router: Smartphone, onu: Box, tr069: Cpu, olt: Server, controller: RadioTower,
  wireless_link: Antenna, switch: Network, ups: Battery };
const HEALTH: Record<string, { label: string; dot: string; tone: any }> = {
  online: { label: "Online", dot: "bg-emerald-500", tone: "green" }, warning: { label: "Needs attention", dot: "bg-amber-500", tone: "amber" },
  offline: { label: "Offline", dot: "bg-red-500", tone: "red" }, unknown: { label: "Not reporting yet", dot: "bg-slate-400", tone: "slate" },
};

export function DevicesOverview() {
  const [type, setType] = useState("");
  const [health, setHealth] = useState("");
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  useEffect(() => { const t = setTimeout(() => setSearch(q), 300); return () => clearTimeout(t); }, [q]);
  // Sample (demo) devices from setup are hidden once real devices exist; one click shows them again.
  const [samples, setSamples] = useState<"auto" | "show" | "hide">("auto");
  const [realCount, setRealCount] = useState<number | null>(null);
  const hide = samples === "hide" || (samples === "auto" && realCount !== 0);
  const qs = new URLSearchParams({ ...(type && { type }), ...(health && { health }), ...(search && { q: search }), ...(hide && { samples: "hide" }) }).toString();
  const { data, error, reload, loading } = useApi<any>(`/ops/devices/${qs ? `?${qs}` : ""}`, [qs]);
  useEffect(() => { if (data && typeof data.real === "number") setRealCount(data.real); }, [data]);
  useEffect(() => { const t = setInterval(reload, 60000); return () => clearInterval(t); }, [reload]);
  if (error) return <ErrorState error={error} retry={reload} />;
  const sum: any[] = data?.summary || [];
  const tot = sum.reduce((a, s) => ({ total: a.total + s.total, online: a.online + s.online, warning: a.warning + s.warning, offline: a.offline + s.offline }), { total: 0, online: 0, warning: 0, offline: 0 });
  return (
    <div className="space-y-6">
      <PageHeader title="All devices" subtitle="Every Starlink dish, MikroTik router, access point, OLT, fibre box, wireless link, switch and UPS — how each one is doing right now."
        actions={<div className="flex gap-2"><Button variant="outline" href="/admin/devices/guide"><BookOpen className="h-4 w-4" />Install guides</Button><Button variant="outline" onClick={reload} loading={loading && !!data}><RefreshCw className="h-4 w-4" />Refresh</Button>
          <Button href="/admin/devices/add"><Network className="h-4 w-4" />Add a device</Button></div>} />
      {!data ? <Loading /> : <>
        {data.samples > 0 && <p className="flex flex-wrap items-center gap-2 rounded-xl bg-violet-50 px-3 py-2 text-sm text-violet-800 dark:bg-violet-500/10 dark:text-violet-200" data-testid="sample-note">
          {hide ? <>{data.samples} sample device{data.samples === 1 ? " is" : "s are"} hidden — they came with the demo data and aren't real equipment.</> : <>Showing {data.samples} sample device{data.samples === 1 ? "" : "s"} (marked “Sample”) — not real equipment.</>}
          <button className="link" onClick={() => setSamples(hide ? "show" : "hide")}>{hide ? "Show them" : "Hide them"}</button></p>}
        <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-5" data-testid="device-health">
          {([["", "All devices", tot.total, "slate"], ["online", "Online", tot.online, "green"], ["warning", "Needs attention", tot.warning, "amber"], ["offline", "Offline", tot.offline, "red"],
            ["unknown", "Not reporting yet", tot.total - tot.online - tot.warning - tot.offline, "slate"]] as const).map(([h, l, n, t]) => (
            <button key={l} onClick={() => setHealth(h)} className={clsx("card np-pad text-left transition hover:-translate-y-0.5", health === h && "ring-2 ring-electric-500")}>
              <p className="text-sm text-slate-500">{l}</p><p className={clsx("mt-1 text-3xl font-bold", { "text-emerald-600": t === "green", "text-amber-600": t === "amber", "text-red-600": t === "red" })}>{n}</p>
            </button>))}
        </div>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6" data-testid="device-types">
          {sum.map((s) => { const I = ICONS[s.type]; return (
            <button key={s.type} onClick={() => setType(type === s.type ? "" : s.type)} data-type={s.type}
              className={clsx("card np-pad text-left transition hover:-translate-y-0.5", type === s.type && "ring-2 ring-electric-500")}>
              <div className="flex items-center gap-2"><span className="rounded-lg bg-electric-50 p-1.5 text-electric-600 dark:bg-electric-500/10"><I className="h-4 w-4" /></span><p className="text-sm font-semibold">{s.label}</p></div>
              <p className="mt-2 text-2xl font-bold">{s.total}</p>
              <p className="mt-1 flex flex-wrap gap-x-2 text-xs"><span className="text-emerald-600">{s.online} on</span>{s.warning > 0 && <span className="text-amber-600">{s.warning} attention</span>}<span className={s.offline ? "text-red-600" : "text-slate-400"}>{s.offline} off</span></p>
            </button>); })}
        </div>
        <Card title={type ? sum.find((s) => s.type === type)?.label : "Devices"} subtitle="Problems first. Updates every minute."
          action={<div className="relative w-64"><Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input aria-label="Search devices" className="input pl-9" placeholder="Name, place, model or IP" value={q} onChange={(e) => setQ(e.target.value)} /></div>}>
          {data.results.length === 0 ? (
            <div className="py-10 text-center text-sm text-slate-500">
              {tot.total === 0 ? <>No devices yet. <Link className="link" href="/admin/devices/add">Add your first device</Link>.</> : "No devices match."}
            </div>) : (
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3" data-testid="device-list">
              {data.results.map((d: any) => { const I = ICONS[d.type]; const h = HEALTH[d.health]; return (
                <Link key={d.key} href={d.href} className="group rounded-xl border border-slate-200 p-4 transition hover:border-electric-400 hover:shadow-md dark:border-white/10" data-device={d.type}>
                  <div className="flex items-start gap-3">
                    <span className="rounded-lg bg-slate-100 p-2 text-slate-600 dark:bg-white/5 dark:text-slate-300"><I className="h-5 w-5" /></span>
                    <div className="min-w-0 flex-1">
                      <p className="flex items-center gap-1.5 truncate font-semibold">{d.name}{d.sample && <Badge tone="violet">Sample</Badge>}</p>
                      <p className="truncate text-xs text-slate-500">{d.type_label}{d.where && ` · ${d.where}`}{d.model && ` · ${d.model}`}</p>
                    </div>
                    <span className="flex shrink-0 items-center gap-1.5 text-xs font-medium"><span className={clsx("h-2 w-2 rounded-full", h.dot)} />{h.label}</span>
                  </div>
                  {d.problem && <p className="mt-2 rounded-lg bg-amber-50 px-2 py-1 text-xs text-amber-800 dark:bg-amber-500/10 dark:text-amber-200">{d.problem}</p>}
                  {d.metrics.length > 0 && <dl className="mt-3 grid grid-cols-3 gap-2 text-xs">{d.metrics.slice(0, 6).map(([k, v]: any) => (
                    <div key={k}><dt className="text-slate-500">{k}</dt><dd className="truncate font-semibold">{String(v)}</dd></div>))}</dl>}
                  <p className="mt-3 flex items-center justify-between text-xs text-slate-500"><span>{d.ip && `${d.ip} · `}{d.last_seen_text ? `Seen ${d.last_seen_text}` : "Never reported"}</span>
                    <span className="flex items-center gap-1 text-electric-600 opacity-0 transition group-hover:opacity-100">Manage<ArrowRight className="h-3 w-3" /></span></p>
                </Link>); })}
            </div>)}
          {data.count > data.results.length && <p className="mt-3 text-xs text-slate-500">Showing the first {data.results.length} of {data.count}. Search or filter to narrow down.</p>}
        </Card>
      </>}
    </div>
  );
}

/* ------------------------------------------------------------------ Add a device guide */
const ADD = [
  { type: "starlink", title: "Starlink dish", icon: Satellite, href: "/admin/devices/starlink", button: "Add Starlink dish", guide: "starlink",
    steps: ["Mount it with a clear sky view (Starlink app → Check for obstructions), activate it and turn on bypass mode.", "Cable the Starlink router to MikroTik ether1; note the kit number and serial.", "Add it here with its site, then restart / stow it from NetPilot when needed."] },
  { type: "router", title: "MikroTik router", icon: RouterIcon, href: "/admin/ops/self-install", button: "Start router setup", guide: "mikrotik",
    steps: ["Reset with no default config and update RouterOS + firmware.", "Follow the setup guide: it gives you one script to paste into the router (WAN, RADIUS tunnel, PPPoE, hotspot).", "The router appears here as soon as it reports in. Keep it updated from Router updates & templates."] },
  { type: "agent", title: "Site agent", icon: Cpu, href: "/admin/devices/guide#agent", button: "Open the agent guide", guide: "agent",
    steps: ["Make a token (Starlink dishes → Edge agent token).", "Run the agent on a Raspberry Pi or inside the MikroTik with your routers and dish id.", "It reports every minute and does the jobs NetPilot can't do from the internet (behind Starlink)."] },
  { type: "access_point", title: "Wi-Fi access point", icon: Wifi, href: "/admin/devices/access-points", button: "Add access point", guide: "ap",
    steps: ["Connect it to a MikroTik port (PoE lets NetPilot restart it).", "Pick its brand (MikroTik, UniFi, Omada, Ruijie) and venue.", "NetPilot starts counting its users and watching it."] },
  { type: "olt", title: "OLT (fibre)", icon: Server, href: "/admin/devices/olts", button: "Add OLT", guide: "olt",
    steps: ["Uplink it to the MikroTik (internet VLAN + a fixed management IP) and make an OLT user for NetPilot with Telnet/SSH and SNMP on.", "Add it here: brand, router, LAN IP, login, VLAN and profiles. Check its Commands once.", "Press Check now, then Find new boxes."] },
  { type: "onu", title: "Fibre box (ONU)", icon: Box, href: "/admin/ops/olt", button: "Add fibre box", guide: "onu",
    steps: ["Run the drop, clean the connectors and check the light (-15 to -24 dBm).", "Plug the ONU in, then 'Find new boxes' on its OLT.", "Authorise it ON THE OLT (port, ONU number, VLAN, customer) and read its signal."] },
  { type: "controller", title: "TP-Link Omada", icon: RadioTower, href: "/admin/devices/omada", button: "Connect Omada", count: "omada", guide: "omada",
    steps: ["In Omada: Settings → Platform Integration → Open API → add an app (client credentials).", "Add the controller here with its URL, controller ID, client ID and secret, then Test connection.", "Import its access points, then run Automatic setup for the Wi-Fi portal."] },
  { type: "controller", title: "Ruijie / Reyee Cloud", icon: Radio, href: "/admin/devices/ruijie", button: "Connect Ruijie Cloud", count: "ruijie", guide: "ruijie",
    steps: ["In Ruijie Cloud: add the devices by serial, create an open SSID and an External captive portal pointing to your NetPilot portal link.", "Create an Open API app (App ID + secret), add the account here (Europe/Africa region), then Test connection.", "Import its access points: NetPilot watches and restarts them."] },
  { type: "wireless_link", title: "Wireless link (PTP / sector)", icon: Antenna, href: "/admin/devices/links", button: "Add wireless link", guide: "links",
    steps: ["Mount both ends with line of sight and align with the radio's signal meter (-45 to -60 dBm).", "Bridge them and switch on SNMP (read-only).", "Add both ends here: NetPilot warns when the signal weakens or the link drops."] },
  { type: "switch", title: "Switch", icon: Network, href: "/admin/devices/links", button: "Add switch", guide: "switch",
    steps: ["Give it a fixed IP in the site's management network.", "Switch on SNMP v2c read-only.", "Add it here: NetPilot shows ports up/down and warns if it stops answering."] },
  { type: "ups", title: "UPS / battery", icon: Battery, href: "/admin/devices/links", button: "Add UPS", guide: "ups",
    steps: ["Size it for 2–4 hours of dish + router + OLT + radios.", "Fit the network card, give it an IP and switch on SNMP.", "Add it here: you get an alert the moment a site runs on battery."] },
  { type: "customer_router", title: "Customer home router", icon: Smartphone, href: "/admin/customer-routers", button: "Register customer router", guide: "customer-router",
    steps: ["Register its serial and MAC (it goes 'in stock').", "Assign it to a customer or an installation job.", "It sets itself up at the customer's home once the plan is paid."] },
  { type: "tr069", title: "TR-069 router", icon: Cpu, href: "/admin/ops/acs", button: "Set up TR-069", guide: "tr069",
    steps: ["Point the router's TR-069 (ACS) address at your GenieACS.", "It shows up after its first check-in.", "Change Wi-Fi names and passwords remotely."] },
];

export function AddDevice() {
  const { can } = useAuth();
  const [pick, setPick] = useState<string>("");
  const sel = ADD.find((a) => a.title === pick);
  const { data } = useApi<any>("/ops/devices/");
  const count = (t: string) => data?.summary?.find((s: any) => s.type === t)?.total ?? 0;
  const ctl = (v: string) => (data?.results || []).filter((r: any) => r.type === "controller" && r.href.endsWith(v)).length;
  return (
    <div className="space-y-6">
      <PageHeader title="Add a device" subtitle="What are you setting up? Pick one and follow the steps." back="/admin/devices" />
      {!can("network.manage") && <p className="rounded-xl bg-amber-50 p-3 text-sm text-amber-800 dark:bg-amber-500/10 dark:text-amber-200">You can look at devices, but adding them needs network management access. Ask the owner.</p>}
      <div role="radiogroup" aria-label="Device type" className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" data-testid="add-types">
        {ADD.map((a) => (
          <button key={a.title} role="radio" aria-checked={pick === a.title} onClick={() => setPick(a.title)} data-add={(a as any).count || a.type}
            className={clsx("card np-pad flex items-center gap-3 text-left transition hover:-translate-y-0.5", pick === a.title && "ring-2 ring-electric-500")}>
            <span className="rounded-xl bg-electric-50 p-3 text-electric-600 dark:bg-electric-500/10"><a.icon className="h-6 w-6" /></span>
            <span className="flex-1"><span className="block font-semibold">{a.title}</span><span className="text-xs text-slate-500">{(a as any).count ? `${ctl((a as any).count)} connected` : a.type === "agent" ? "Needed behind Starlink" : `${count(a.type)} already added`}</span></span>
            {pick === a.title && <CheckCircle2 className="h-5 w-5 text-electric-500" />}
          </button>))}
      </div>
      {sel && (
        <Card title={`Setting up a ${sel.title.toLowerCase()}`}>
          <ol className="space-y-3" data-testid="add-steps">{sel.steps.map((s, i) => (
            <li key={i} className="flex gap-3 text-sm"><span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-electric-500 text-xs font-bold text-white">{i + 1}</span><span className="pt-0.5">{s}</span></li>))}</ol>
          <div className="mt-5 flex flex-wrap gap-2"><Button href={sel.href}>{sel.button}<ArrowRight className="h-4 w-4" /></Button>
            <Button variant="outline" href={`/admin/devices/guide#${sel.guide}`}><BookOpen className="h-4 w-4" />Full step-by-step guide</Button>
            <Button variant="outline" href="/admin/devices">Back to all devices</Button></div>
        </Card>)}
    </div>
  );
}

export function DeviceBadge({ health }: { health: string }) { return <Badge tone={HEALTH[health]?.tone}>{HEALTH[health]?.label}</Badge>; }
