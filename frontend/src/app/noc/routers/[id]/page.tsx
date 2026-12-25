"use client";
import { useParams, usePathname, useRouter } from "next/navigation";
import { DeleteRouterDialog, useCanDeleteRouter } from "@/components/ops/DeleteRouter";
import { useMemo, useState } from "react";
import { Lines } from "@/components/Charts";
import { Alert, Badge, Button, Card, DemoBadge, ErrorState, Field, Input, Loading, PageHeader, Stat, Table, useToast } from "@/components/ui";
import { download, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { BIZ_TZ, dt, mbps } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { Cpu, MemoryStick, Timer, Users } from "lucide-react";

export default function RouterDetail() {
  const { id } = useParams<{ id: string }>();
  // Opened from the admin portal's hotspot routers: go back there, not into Network Operations.
  const p = usePathname() || "";
  const back = p.startsWith("/admin") ? "/admin/ops/routers" : p.startsWith("/support-desk") ? "/support-desk" : "/noc/routers";
  const { can } = useAuth();
  const toast = useToast();
  const nav = useRouter();
  const canDelete = useCanDeleteRouter();
  const [deleting, setDeleting] = useState(false);
  const r = useApi<any>(`/network/routers/${id}/`);
  const m = useApi<any>(`/network/routers/${id}/metrics/?hours=24`);
  const ifs = useApi<any>(`/network/interfaces/?router=${id}`);
  const al = useApi<any>(`/network/alerts/?router=${id}`);
  const [sessions, setSessions] = useState<any>(null);
  const [ping, setPing] = useState({ address: "", result: null as any });
  // Built once per download (a day of per-minute readings is ~1,400 points per graph): rebuilding a series for every
  // point froze the page on routers with a full day of history.
  const { merged, traffic } = useMemo(() => {
    const fmt = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: BIZ_TZ });
    const series = (k: string) => (m.data?.series?.[k] ?? []).map((p: any) => ({ t: fmt.format(new Date(p.t)), v: Number(p.v) || 0 }));
    const cpu = series("cpu"), mem = series("memory"), rx = series("rx_bps");
    return {
      merged: cpu.map((p: any, i: number) => ({ t: p.t, cpu: +p.v.toFixed(1), mem: mem[i] ? +mem[i].v.toFixed(1) : undefined })),
      traffic: rx.map((p: any) => ({ t: p.t, mbps: +(p.v / 1e6).toFixed(1) })),
    };
  }, [m.data]);
  if (r.error && !r.data) return <div className="space-y-4"><PageHeader title="Router" back={back} /><ErrorState error={r.error} retry={r.reload} /></div>;
  if (r.loading || !r.data) return <Loading />;
  const d = r.data;
  return (
    <div>
      <PageHeader back={back} title={<span className="flex items-center gap-3">{d.name}<Badge>{d.status}</Badge></span>} subtitle={`${d.model || ""} · RouterOS ${d.routeros_version || "?"} · ${d.host}`}
        actions={<><Button variant="outline" onClick={async () => { const x = await post(`/network/routers/${id}/test_connection/`); toast(x.ok ? `Connected: ${x.identity}` : x.error, x.ok ? "success" : "error"); }}>Test connection</Button>
          {can("network.manage") && <Button variant="outline" onClick={() => download(`/network/routers/${id}/setup_script/`, `netpilot-router-${id}.rsc`)}>Setup script</Button>}
          {can("network.manage") && <Button variant="outline" title="Closes the router's and access points' admin to customers (paid or not). Safe to paste again; your own devices keep access." onClick={() => download(`/network/routers/${id}/lockdown_script/`, `netpilot-lockdown-${id}.rsc`)}>Security lock-down script</Button>}
          <Button onClick={async () => { await post(`/network/routers/${id}/poll/`); r.reload(); m.reload(); ifs.reload(); }}>Poll now</Button>
          {canDelete && <Button variant="danger" onClick={() => setDeleting(true)}>Delete router</Button>}</>} />
      <DeleteRouterDialog router={deleting ? d : null} onClose={() => setDeleting(false)} onDeleted={() => nav.push(back)} />
      {d.last_poll_error && <Alert tone="error" className="mb-4">{d.last_poll_error}</Alert>}
      <div className="grid gap-4 sm:grid-cols-4">
        <Stat icon={Cpu} label="CPU" value={d.cpu_load != null ? `${d.cpu_load}%` : "—"} tone={d.cpu_load > d.cpu_alert_percent ? "red" : "blue"} />
        <Stat icon={MemoryStick} label="Memory" value={d.memory_used_percent != null ? `${d.memory_used_percent}%` : "—"} />
        <Stat icon={Users} label="Active sessions" value={d.active_sessions} />
        <Stat icon={Timer} label="Availability (30d)" value={m.data?.availability_30d != null ? `${m.data.availability_30d}%` : "—"} hint={`Last seen ${dt(d.last_seen_at)}`} />
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Card title="CPU & memory (24h)" action={<DemoBadge show={(m.data?.series?.cpu ?? []).some((p: any) => p.simulated)} label="Simulated" />}><Lines data={merged} x="t" ys={[{ key: "cpu", color: "#1E7BFF", name: "CPU %" }, { key: "mem", color: "#0B1F4D", name: "Memory %" }]} /></Card>
        <Card title="Traffic (24h)"><Lines data={traffic} x="t" ys={[{ key: "mbps", color: "#10B981", name: "Mbps" }]} /></Card>
      </div>
      <Card className="mt-6" title="Interfaces"><Table rows={ifs.data?.results ?? []} columns={[{ key: "name", label: "Interface" }, { key: "interface_type", label: "Type" }, { key: "is_running", label: "State", render: (i: any) => <Badge>{i.is_running ? "online" : "offline"}</Badge> },
        { key: "rx_bps", label: "RX", render: (i: any) => mbps(i.rx_bps) }, { key: "tx_bps", label: "TX", render: (i: any) => mbps(i.tx_bps) }, { key: "rx_errors", label: "Errors", render: (i: any) => i.rx_errors + i.tx_errors }]} /></Card>
      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Card title="Active sessions" action={<Button size="sm" variant="outline" onClick={async () => setSessions(await (await import("@/lib/api")).get(`/network/routers/${id}/sessions/`))}>Load</Button>}>
          {sessions ? <Table rows={[...sessions.pppoe.map((s: any) => ({ ...s, kind: "PPPoE" })), ...sessions.hotspot.map((s: any) => ({ ...s, name: s.user, kind: "Hotspot" }))]} columns={[{ key: "kind", label: "Type" }, { key: "name", label: "User" }, { key: "address", label: "IP" }, { key: "uptime", label: "Uptime" }]} /> : <p className="text-sm text-slate-500">Fetch live sessions from the router.</p>}
        </Card>
        <Card title="Ping from router">
          <form className="flex gap-2" onSubmit={async (e) => { e.preventDefault(); try { setPing({ ...ping, result: await post(`/network/routers/${id}/ping/`, { address: ping.address }) }); } catch (x: any) { toast(x.message, "error"); } }}>
            <Field className="flex-1"><Input placeholder="IP address" value={ping.address} onChange={(e) => setPing({ ...ping, address: e.target.value })} aria-label="IP address" /></Field><Button type="submit">Ping</Button></form>
          {ping.result && <p className="mt-3 text-sm">Sent {ping.result.sent}, received {ping.result.received}, loss {ping.result.loss_percent}%, avg {ping.result.avg_ms} ms {ping.result.simulated && <Badge tone="violet">simulated</Badge>}</p>}
        </Card>
      </div>
      <Card className="mt-6" title="Alert history"><Table rows={al.data?.results ?? []} columns={[{ key: "severity", label: "Severity", render: (a: any) => <Badge>{a.severity}</Badge> }, { key: "message", label: "Message" }, { key: "created_at", label: "Raised", render: (a: any) => dt(a.created_at) }, { key: "resolved_at", label: "Resolved", render: (a: any) => dt(a.resolved_at) }]} /></Card>
    </div>
  );
}
