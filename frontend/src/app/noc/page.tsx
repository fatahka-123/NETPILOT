"use client";
import { Activity, AlertTriangle, Router, Satellite, Users, Wifi } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { Lines } from "@/components/Charts";
import { Badge, Card, DemoBadge, Loading, PageHeader, Stat, Table, useToast } from "@/components/ui";
import { post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { clock, dt, mbps } from "@/lib/format";
import { useApi, useLiveSocket } from "@/lib/hooks";
import { useNocHref } from "@/lib/portalLinks";
import { useRouter } from "next/navigation";

const METRIC_NAMES: Record<string, string> = { obstruction_percent: "sky blocked", snr: "signal quality", uptime_seconds: "time switched on",
  latency_ms: "latency", packet_loss_percent: "packet loss", downlink_throughput_bps: "download", uplink_throughput_bps: "upload" };
const quietMin = (t?: string | null) => (t ? (Date.now() - new Date(t).getTime()) / 60000 : 0);
const seenAt = (r: any) => (r.management === "agent" ? r.agent_reported_at || r.last_seen_at : r.last_seen_at);

/** One live event in plain words (router/dish status changes and alerts pushed by NetPilot as they happen). */
function eventText(e: any, names: Record<string, string>) {
  if (e.type === "alert") return `${e.severity === "critical" ? "Critical" : "Alert"}: ${e.message}`;
  if (e.type === "router") return `Router ${names[`r${e.id}`] || `#${e.id}`} is ${e.status}${e.cpu != null ? ` · CPU ${e.cpu}%` : ""}`;
  if (e.type === "starlink") return `Starlink ${names[`s${e.id}`] || `#${e.id}`} is ${e.status}${e.metrics?.latency_ms != null ? ` · ${e.metrics.latency_ms} ms` : ""}`;
  return e.message || e.title || e.type || "Update";
}

export default function NOC() {
  const href = useNocHref();
  const nav = useRouter();
  const { can } = useAuth();
  const toast = useToast();
  // Sample (demo) routers and dishes from setup are hidden once real ones exist; one click shows them again.
  const [samples, setSamples] = useState<"auto" | "show" | "hide">("auto");
  const [real, setReal] = useState<number | null>(null);
  const hide = samples === "hide" || (samples === "auto" && real !== 0);
  const ov = useApi<any>(`/network/overview/${hide ? "?samples=hide" : ""}`, [hide]);
  const routers = useApi<any>(`/network/routers/?page_size=100${hide ? "&is_demo=false" : ""}`, [hide]);
  const alerts = useApi<any>("/network/alerts/?open=true");
  useEffect(() => { if (ov.data && typeof ov.data.real === "number") setReal(ov.data.real); }, [ov.data]);
  const dish = ov.data?.upstream?.[0];
  const sl = useApi<any>(dish ? `/network/starlink/${dish.id}/history/?hours=24` : null, [dish?.id]);
  const [live, setLive] = useState<any[]>([]);
  const [polling, setPolling] = useState(false);
  const names = useMemo(() => {
    const n: Record<string, string> = {};
    (routers.data?.results ?? []).forEach((r: any) => { n[`r${r.id}`] = r.name; });
    (ov.data?.upstream ?? []).forEach((u: any) => { n[`s${u.id}`] = u.name; });
    return n;
  }, [routers.data, ov.data]);
  const checkAll = async () => {
    const list = routers.data?.results ?? [];
    setPolling(true);
    const failed: string[] = [];
    for (const r of list) { try { await post(`/network/routers/${r.id}/poll/`); } catch { failed.push(r.name); } }
    setPolling(false);
    ov.reload(); routers.reload();
    if (!list.length) toast("No routers to check yet.", "info");
    else if (failed.length) toast(`${list.length - failed.length} of ${list.length} routers answered. Couldn't reach: ${failed.join(", ")}`, "error");
    else toast(`All ${list.length} routers answered.`, "success");
  };
  useLiveSocket("/ws/noc/", (m) => { setLive((x) => [{ ...m, at: new Date().toISOString() }, ...x].slice(0, 20)); if (m.type === "alert") alerts.reload(); });
  if (ov.loading && !ov.data) return <Loading />;
  const o = ov.data;
  if (!o) return null;
  const latency = (sl.data?.series?.latency_ms ?? []).map((p: any) => ({ t: clock(p.t), latency: +p.v.toFixed(1) }));
  const rows = routers.data?.results ?? [];
  return (
    <div>
      <PageHeader title="Network overview" subtitle="Routers, Starlink and who is online — updates by itself every few seconds."
        actions={<><DemoBadge show={o.simulated} label="Includes sample readings" />
          {can("network.manage") && <button className="link text-sm disabled:opacity-50" disabled={polling} onClick={checkAll}>{polling ? "Checking routers…" : "Check all routers now"}</button>}</>} />
      {o.samples > 0 && <p className="mb-4 flex flex-wrap items-center gap-2 rounded-xl bg-violet-50 px-3 py-2 text-sm text-violet-800 dark:bg-violet-500/10 dark:text-violet-200" data-testid="sample-note">
        {hide ? <>{o.samples} sample router{o.samples === 1 ? "" : "s"} and dish{o.samples === 1 ? "" : "es"} from the demo data are hidden.</> : <>Showing {o.samples} sample devices (not real equipment).</>}
        <button className="link" onClick={() => setSamples(hide ? "show" : "hide")}>{hide ? "Show them" : "Hide them"}</button></p>}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat icon={Router} label="Routers online" value={`${o.routers_online}/${o.routers_total}`}
          hint={[o.routers_offline && `${o.routers_offline} offline`, o.routers_quiet && `${o.routers_quiet} not reporting`].filter(Boolean).join(" · ") || "All reporting"}
          tone={o.routers_offline ? "red" : o.routers_quiet ? "amber" : "green"} />
        <Stat icon={Users} label="Customers online now" value={o.online_now} hint={`${o.active_pppoe_sessions} home · ${o.active_hotspot_sessions} Wi-Fi · ${o.paying_customers} paying plans`} />
        <Stat icon={Activity} label="Traffic right now" value={o.network_throughput_bps ? mbps(o.network_throughput_bps) : "0 Mbps"}
          hint={o.network_throughput_bps || o.upload_bps ? `Download · upload ${mbps(o.upload_bps) === "—" ? "0 Mbps" : mbps(o.upload_bps)}` : "No traffic reported in the last 10 minutes"} />
        <Stat icon={AlertTriangle} label="Open alerts / incidents" value={`${o.open_alerts} / ${o.open_incidents}`} tone={o.open_alerts ? "amber" : "green"} />
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2" title={<span className="flex items-center gap-2"><Satellite className="h-5 w-5 text-electric-500" />Internet links (Starlink)</span>}
          subtitle={dish ? `Latency over the last 24 hours — ${dish.name}` : undefined}>
          {!o.upstream.length ? <p className="text-sm text-slate-500">No Starlink dish added yet. Add one in Devices → Starlink dishes.</p> : <>
            <div className="mb-4 grid gap-3 sm:grid-cols-2">{o.upstream.map((u: any) => (
              <div key={u.id} className="rounded-xl border border-slate-200 p-4 dark:border-white/10">
                <div className="flex items-center justify-between gap-2"><p className="font-semibold">{u.name}</p>
                  {u.quiet ? <span title={u.quiet}><Badge tone="amber">Not reporting</Badge></span> : <Badge>{u.status}</Badge>}</div>
                <p className="mt-1 text-sm text-slate-500">Latency {u.metrics?.latency_ms ?? "—"} ms · loss {u.metrics?.packet_loss_percent ?? "—"}% · ↓ {mbps(u.metrics?.downlink_throughput_bps)}</p>
                {u.unavailable_metrics?.length > 0 && <p className="mt-1 text-xs text-slate-400">This dish doesn't report: {u.unavailable_metrics.map((k: string) => METRIC_NAMES[k] || k.replace(/_/g, " ")).join(", ")}</p>}
                <div className="mt-1 flex gap-1">{u.sample && <Badge tone="violet">Sample</Badge>}{u.metrics?.simulated && <DemoBadge label="Sample readings" />}</div>
              </div>))}</div>
            {latency.length ? <Lines data={latency} x="t" ys={[{ key: "latency", color: "var(--chart-1)", name: "Latency (ms)" }]} height={200} />
              : <p className="py-8 text-center text-sm text-slate-500">The latency chart fills in as the dish reports (every minute).</p>}
          </>}
        </Card>
        <Card title="Open alerts" action={<Link href={href("/noc/alerts")} className="link text-sm">See all</Link>}>
          <ul className="space-y-2">{(alerts.data?.results ?? []).slice(0, 8).map((a: any) => <li key={a.id} className="flex items-start gap-2 text-sm">
            <Badge tone={a.severity === "critical" ? "red" : a.severity === "warning" ? "amber" : "blue"}>{a.severity}</Badge>
            <span>{a.message}<span className="block text-xs text-slate-500">{a.device ? `${a.device} · ` : ""}{dt(a.created_at)}</span></span></li>)}</ul>
          {!alerts.data?.results?.length && <p className="text-sm text-slate-500">No open alerts — everything is fine.</p>}
        </Card>
      </div>
      <Card className="mt-6" title="Routers" subtitle="Click a router for its details, graphs and tools.">
        <Table rows={rows} onRowClick={(r: any) => nav.push(href(`/noc/routers/${r.id}`))} empty="No routers yet. Add one in Network → Routers." columns={[
          { key: "name", label: "Router", render: (r: any) => <span><span className="flex items-center gap-1.5 font-medium">{r.name}{r.is_demo && <Badge tone="violet">Sample</Badge>}</span><span className="block text-xs text-slate-500">{[r.model, r.host].filter(Boolean).join(" · ")}</span></span> },
          { key: "role", label: "Role", render: (r: any) => <Badge tone="blue">{r.role}</Badge> },
          { key: "status", label: "Status", render: (r: any) => (r.status === "online" && quietMin(seenAt(r)) > 10 ? <span title="Nothing heard from it for a while — the status may be out of date"><Badge tone="amber">Not reporting</Badge></span> : <Badge>{r.status}</Badge>) },
          { key: "cpu_load", label: "CPU", render: (r: any) => r.cpu_load != null ? `${r.cpu_load}%` : "—" }, { key: "memory_used_percent", label: "Memory", render: (r: any) => r.memory_used_percent != null ? `${r.memory_used_percent}%` : "—" },
          { key: "active_sessions", label: "Online", render: (r: any) => r.active_sessions ?? 0 }, { key: "last_seen_at", label: "Last report", render: (r: any) => (seenAt(r) ? dt(seenAt(r)) : "Never") }]} />
      </Card>
      {live.length > 0 && <Card className="mt-6" title={<span className="flex items-center gap-2"><Wifi className="h-4 w-4" />As it happens</span>}>
        <ul className="space-y-1.5 text-sm">{live.map((e, i) => <li key={i} className="flex gap-3"><span className="w-16 shrink-0 text-xs text-slate-400">{clock(e.at)}</span><span>{eventText(e, names)}</span></li>)}</ul></Card>}
    </div>
  );
}
