"use client";
import { useEffect } from "react";
import { Cpu, Radio, Router as RouterIcon, Satellite, Users } from "lucide-react";
import { Alert, Card, ErrorState, Loading, PageHeader, Stat } from "@/components/ui";
import { useApi } from "@/lib/hooks";
import { dt } from "@/lib/format";

const DOT: Record<string, string> = { green: "bg-emerald-500", amber: "bg-amber-500", red: "bg-red-500", grey: "bg-slate-400" };
const Light = ({ c }: { c: string }) => <span className={`inline-block h-2.5 w-2.5 shrink-0 rounded-full ${DOT[c] || DOT.grey}`} />;

function ago(s: number | null | undefined) {
  if (s == null) return "never";
  if (s < 90) return `${s}s ago`;
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 172800) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
}

/** Live picture of every site: on-site agent, Starlink dishes, routers, customers online and current problems. */
export default function NetworkHealth() {
  const { data, error, loading, reload } = useApi<any>("/network/health-board/");
  useEffect(() => { const t = setInterval(reload, 30000); return () => clearInterval(t); }, [reload]);
  if (error && !loading) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  const t = data.totals;
  return (
    <div className="space-y-6">
      <PageHeader title="Network health" subtitle={`Every site at a glance · refreshes every 30 seconds · updated ${dt(data.generated_at)}`} />
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat icon={Radio} label="Sites" value={t.sites} hint={`${t.red} down · ${t.amber} with problems`} tone={t.red ? "red" : t.amber ? "amber" : "green"} />
        <Stat icon={RouterIcon} label="Routers online" value={`${t.routers_online} / ${t.routers}`} tone={t.routers_online < t.routers ? "amber" : "green"} />
        <Stat icon={Satellite} label="Starlink dishes online" value={`${t.dishes_online} / ${t.dishes}`} tone={t.dishes_online < t.dishes ? "amber" : "green"} />
        <Stat icon={Users} label="Customers online" value={data.sites.reduce((n: number, s: any) => n + (s.customers_online || 0), 0)} />
      </div>
      {data.problems.length > 0 && (
        <Card>
          <h3 className="mb-2 font-semibold">Problems right now</h3>
          <ul className="space-y-2 text-sm">
            {data.problems.map((p: any, i: number) => (
              <li key={i} className="flex gap-2"><Light c={p.severity === "critical" ? "red" : "amber"} />
                <div><b>{p.title}</b>{p.count > 1 && <span className="text-slate-500"> · seen {p.count}×</span>}<p className="text-slate-500">{p.detail}</p></div></li>
            ))}
          </ul>
        </Card>
      )}
      {data.sites.length === 0 && <Alert tone="info">No sites yet. Add a site, its routers and its Starlink dish in NOC → Nodes, then install the edge agent there.</Alert>}
      <div className="grid gap-4 lg:grid-cols-2">
        {data.sites.map((s: any) => (
          <Card key={s.id ?? "none"}>
            <div className="mb-3 flex items-center gap-2"><Light c={s.light} /><h3 className="flex-1 font-semibold">{s.name}</h3>
              <span className="text-sm text-slate-500">{s.customers_online} online</span></div>
            <div className="space-y-3 text-sm">
              {s.agents.length === 0 && s.routers.some((r: any) => r.management === "agent") && <Alert tone="warning">This site has routers managed through an agent but no agent token yet.</Alert>}
              {s.agents.map((a: any) => (
                <Row key={`a${a.id}`} light={a.light} icon={Cpu} title={`Site agent · ${a.name}`}
                  sub={`Last report ${ago(a.last_seen_seconds)}${a.version ? ` · v${a.version}` : ""}${a.host ? ` · ${a.host}` : ""}`}
                  extra={a.errors?.length ? a.errors.join(" · ") : ""} />
              ))}
              {s.dishes.map((d: any) => (
                <Row key={`d${d.id}`} light={d.light} icon={Satellite} title={`Starlink · ${d.name}${d.simulated && !/demo/i.test(d.name) ? " (demo)" : ""}`}
                  sub={`${d.status} · last report ${ago(d.last_seen_seconds)}`}
                  extra={[d.latency_ms != null && `${Math.round(d.latency_ms)} ms`, d.packet_loss_percent != null && `${d.packet_loss_percent}% loss`,
                    d.download_mbps != null && `↓ ${d.download_mbps} Mbps`, d.upload_mbps != null && `↑ ${d.upload_mbps} Mbps`,
                    d.obstruction_percent != null && `${d.obstruction_percent}% obstructed`].filter(Boolean).join(" · ")}
                  problem={d.problem} alerts={d.alerts} />
              ))}
              {s.routers.map((r: any) => (
                <Row key={`r${r.id}`} light={r.light} icon={RouterIcon} title={`${r.name} · ${r.role}`}
                  sub={`${r.status} · ${r.management === "agent" ? "via site agent" : "direct"} · last report ${ago(r.last_seen_seconds)}`}
                  extra={[r.customers_online != null && `${r.customers_online} home online`, r.wifi_online != null && `${r.wifi_online} Wi-Fi online`,
                    r.cpu != null && `CPU ${Math.round(r.cpu)}%`, r.memory != null && `memory ${Math.round(r.memory)}%`,
                    r.pending_instructions > 0 && `${r.pending_instructions} instruction(s) on the way`,
                    r.failed_instructions > 0 && `${r.failed_instructions} failed today`].filter(Boolean).join(" · ")}
                  problem={r.problem} alerts={r.alerts} />
              ))}
            </div>
          </Card>
        ))}
      </div>
    </div>
  );
}

function Row({ light, icon: Icon, title, sub, extra, problem, alerts }: any) {
  return (
    <div className="flex gap-3 rounded-xl border border-slate-100 p-3 dark:border-slate-800">
      <Light c={light} /><Icon className="h-4 w-4 shrink-0 text-slate-400" />
      <div className="min-w-0 flex-1">
        <p className="font-medium">{title}</p>
        <p className="text-slate-500">{sub}</p>
        {extra && <p className="text-slate-600 dark:text-slate-300">{extra}</p>}
        {problem && <p className="text-red-600">{problem}</p>}
        {alerts?.map((a: any, i: number) => <p key={i} className={a.severity === "critical" ? "text-red-600" : "text-amber-600"}>{a.message}</p>)}
      </div>
    </div>
  );
}
