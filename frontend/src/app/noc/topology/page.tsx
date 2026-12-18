"use client";
import dynamic from "next/dynamic";
import { Badge, Card, Loading, PageHeader, ErrorState } from "@/components/ui";
import { useApi } from "@/lib/hooks";

const CoverageMap = dynamic(() => import("@/components/CoverageMap"), { ssr: false, loading: () => <div className="h-[420px] animate-pulse rounded-2xl bg-slate-100 dark:bg-white/5" /> });
const COLORS: Record<string, string> = { online: "#10B981", offline: "#EF4444", degraded: "#F59E0B", unknown: "#94A3B8", maintenance: "#8B5CF6" };
const ORDER = ["starlink", "core", "pop", "tower", "distribution", "building", "router", "access_point"];

export default function Topology() {
  const { data, error } = useApi<any>("/network/topology/");
  const zones = useApi<any>("/coverage/zones/");
  if (error) return <ErrorState error={error} />;
  if (!data) return <Loading />;
  const byId: Record<string, any> = Object.fromEntries(data.nodes.map((n: any) => [n.id, n]));
  const children: Record<string, string[]> = {};
  const hasParent = new Set<string>();
  data.edges.forEach((e: any) => { (children[e.from] ||= []).push(e.to); hasParent.add(e.to); });
  const roots = data.nodes.filter((n: any) => !hasParent.has(n.id)).sort((a: any, b: any) => ORDER.indexOf(a.type) - ORDER.indexOf(b.type));
  const seen = new Set<string>();
  const Tree = ({ id, depth }: { id: string; depth: number }) => {
    if (seen.has(id) || !byId[id]) return null;
    seen.add(id);
    const n = byId[id];
    return (
      <li>
        <div className="flex items-center gap-2 py-1" style={{ paddingLeft: depth * 20 }}>
          <span className="h-2.5 w-2.5 rounded-full" style={{ background: COLORS[n.status] || COLORS.unknown }} />
          <span className="font-medium">{n.label}</span><Badge tone="blue">{n.type.replace("_", " ")}</Badge>
          {n.sessions != null && <span className="text-xs text-slate-500">{n.sessions} sessions</span>}{n.clients != null && <span className="text-xs text-slate-500">{n.clients} clients</span>}
        </div>
        {children[id]?.length ? <ul>{children[id].map((c) => <Tree key={c} id={c} depth={depth + 1} />)}</ul> : null}
      </li>
    );
  };
  const points = data.nodes.filter((n: any) => n.lat).map((n: any) => ({ lat: +n.lat, lng: +n.lng, label: `${n.label} (${n.type})`, status: n.status }));
  return (
    <div>
      <PageHeader title="Network topology" subtitle="Upstream → sites → routers → access points, with live status." />
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Hierarchy"><ul className="text-sm">{roots.map((r: any) => <Tree key={r.id} id={r.id} depth={0} />)}</ul>
          <div className="mt-4 flex flex-wrap gap-3 text-xs">{Object.entries(COLORS).map(([k, c]) => <span key={k} className="flex items-center gap-1"><span className="h-2 w-2 rounded-full" style={{ background: c }} />{k}</span>)}</div></Card>
        <Card title="Map"><CoverageMap zones={zones.data?.results ?? []} points={points} height={480} /></Card>
      </div>
    </div>
  );
}
