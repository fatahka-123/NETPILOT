"use client";
import { Activity, AlertTriangle, Radio, Router, Satellite, Users, Wifi } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Lines } from "@/components/Charts";
import { Badge, Card, DemoBadge, Loading, PageHeader, Stat, Table, useToast } from "@/components/ui";
import { post } from "@/lib/api";
import { dt, mbps } from "@/lib/format";
import { useApi, useLiveSocket } from "@/lib/hooks";
import { useNocHref } from "@/lib/portalLinks";
import { useRouter } from "next/navigation";

export default function NOC() {
  const href = useNocHref();
  const nav = useRouter();
  const ov = useApi<any>("/network/overview/");
  const routers = useApi<any>("/network/routers/?page_size=50");
  const alerts = useApi<any>("/network/alerts/?open=true");
  const sl = useApi<any>(ov.data?.upstream?.[0] ? `/network/starlink/${ov.data.upstream[0].id}/history/?hours=24` : null, [ov.data?.upstream?.[0]?.id]);
  const [live, setLive] = useState<any[]>([]);
  const toast = useToast();
  const [polling, setPolling] = useState(false);
  const pollAll = async () => {
    const list = routers.data?.results ?? [];
    setPolling(true);
    const failed: string[] = [];
    for (const r of list) { try { await post(`/network/routers/${r.id}/poll/`); } catch { failed.push(r.name); } }
    setPolling(false);
    ov.reload(); routers.reload();
    if (!list.length) toast("No routers to poll yet.", "info");
    else if (failed.length) toast(`${list.length - failed.length} of ${list.length} routers answered. Couldn't reach: ${failed.join(", ")}`, "error");
    else toast(`All ${list.length} routers answered.`, "success");
  };
  useLiveSocket("/ws/noc/", (m) => { setLive((x) => [m, ...x].slice(0, 20)); if (m.type === "alert") alerts.reload(); });
  // Refreshed by the portal-wide 15-second auto-refresh (and live socket events).
  if (ov.loading) return <Loading />;
  const o = ov.data;
  const latency = (sl.data?.series?.latency_ms ?? []).map((p: any) => ({ t: new Date(p.t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }), latency: +p.v.toFixed(1) }));
  return (
    <div>
      <PageHeader title="Network overview" subtitle="Auto-refreshes every 30 s; live events stream over WebSocket." actions={<><DemoBadge show={o.simulated} label="Includes simulated metrics" /><button className="link text-sm disabled:opacity-50" disabled={polling} onClick={pollAll}>{polling ? "Polling routers…" : "Poll all routers now"}</button></>} />
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat icon={Router} label="Routers online" value={`${o.routers_online}/${o.routers_total}`} hint={`${o.routers_offline} offline`} tone={o.routers_offline ? "red" : "green"} />
        <Stat icon={Users} label="Connected subscribers" value={o.connected_subscribers} hint={`${o.active_pppoe_sessions} PPPoE · ${o.active_hotspot_sessions} hotspot`} />
        <Stat icon={Activity} label="Network throughput" value={mbps(o.network_throughput_bps)} hint={`${o.access_points} APs · ${o.distribution_nodes} nodes`} />
        <Stat icon={AlertTriangle} label="Open alerts / incidents" value={`${o.open_alerts} / ${o.open_incidents}`} tone={o.open_alerts ? "amber" : "green"} />
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2" title={<span className="flex items-center gap-2"><Satellite className="h-5 w-5 text-electric-500" />Upstream (Starlink)</span>}>
          <div className="mb-4 grid gap-3 sm:grid-cols-2">{o.upstream.map((u: any) => (
            <div key={u.id} className="rounded-xl border border-slate-200 p-4 dark:border-white/10">
              <div className="flex items-center justify-between"><p className="font-semibold">{u.name}</p><Badge>{u.status}</Badge></div>
              <p className="mt-1 text-sm text-slate-500">Latency {u.metrics?.latency_ms ?? "—"} ms · loss {u.metrics?.packet_loss_percent ?? "—"}% · ↓ {mbps(u.metrics?.downlink_throughput_bps)}</p>
              {u.unavailable_metrics?.length > 0 && <p className="mt-1 text-xs text-slate-400">Not exposed by this terminal/interface: {u.unavailable_metrics.join(", ")}</p>}
              {u.metrics?.simulated && <DemoBadge label="Simulated" />}
            </div>))}</div>
          <Lines data={latency} x="t" ys={[{ key: "latency", color: "var(--chart-1)", name: "Latency (ms)" }]} height={200} />
        </Card>
        <Card title="Open alerts" action={<Link href={href("/noc/alerts")} className="link text-sm">All</Link>}>
          <ul className="space-y-2">{(alerts.data?.results ?? []).slice(0, 8).map((a: any) => <li key={a.id} className="flex items-start gap-2 text-sm"><Badge>{a.severity}</Badge><span>{a.message}<span className="block text-xs text-slate-500">{dt(a.created_at)}</span></span></li>)}</ul>
          {!alerts.data?.results?.length && <p className="text-sm text-slate-500">No open alerts.</p>}
        </Card>
      </div>
      <Card className="mt-6" title="Routers">
        <Table rows={routers.data?.results ?? []} onRowClick={(r: any) => nav.push(href(`/noc/routers/${r.id}`))} columns={[
          { key: "name", label: "Router", render: (r: any) => <span><span className="font-medium">{r.name}</span><span className="block text-xs text-slate-500">{r.model} · {r.host}</span></span> },
          { key: "role", label: "Role", render: (r: any) => <Badge tone="blue">{r.role}</Badge> }, { key: "status", label: "Status", render: (r: any) => <Badge>{r.status}</Badge> },
          { key: "cpu_load", label: "CPU", render: (r: any) => r.cpu_load != null ? `${r.cpu_load}%` : "—" }, { key: "memory_used_percent", label: "Memory", render: (r: any) => r.memory_used_percent != null ? `${r.memory_used_percent}%` : "—" },
          { key: "active_sessions", label: "Sessions" }, { key: "last_seen_at", label: "Last seen", render: (r: any) => dt(r.last_seen_at) }]} />
      </Card>
      {live.length > 0 && <Card className="mt-6" title={<span className="flex items-center gap-2"><Wifi className="h-4 w-4" />Live events</span>}><ul className="space-y-1 font-mono text-xs">{live.map((e, i) => <li key={i}>{JSON.stringify(e)}</li>)}</ul></Card>}
      <p className="mt-6 flex items-center gap-2 text-xs text-slate-500"><Radio className="h-3 w-3" />Prometheus metrics & Grafana dashboards are provisioned by the Docker stack for long-term monitoring.</p>
    </div>
  );
}
