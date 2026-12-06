"use client";
import { useState } from "react";
import { Lines } from "@/components/Charts";
import ResourcePage from "@/components/ResourcePage";
import { Alert, Badge, Button, Card, Loading, PageHeader, ErrorState } from "@/components/ui";
import { post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useApi } from "@/lib/hooks";

function History({ t }: { t: any }) {
  const { data, error } = useApi<any>(`/network/starlink/${t.id}/history/?hours=48`);
  if (error) return <ErrorState error={error} />;
  if (!data) return <Loading />;
  const map = (k: string, f = 1) => (data.series[k] ?? []).map((p: any) => ({ t: new Date(p.t).toLocaleString([], { day: "2-digit", hour: "2-digit" }), v: +(p.v / f).toFixed(2) }));
  return (
    <Card title={<span className="flex items-center gap-2">{t.name}<Badge>{t.status}</Badge></span>} subtitle={`${t.service_plan || ""} · kit ${t.kit_number || "—"} · ${data.interruptions} interruptions (48h)`}>
      <Lines data={map("latency_ms")} x="t" ys={[{ key: "v", color: "var(--chart-1)", name: "Latency ms" }]} height={180} />
      {data.series.downlink_throughput_bps && <Lines data={map("downlink_throughput_bps", 1e6)} x="t" ys={[{ key: "v", color: "#10B981", name: "Downlink Mbps" }]} height={160} />}
      {data.unavailable_metrics?.length > 0 && <p className="mt-2 text-xs text-slate-500">Not available via the supported interface for this terminal: {data.unavailable_metrics.join(", ")}.</p>}
    </Card>
  );
}

function AgentToken() {
  const [tok, setTok] = useState<any>(null);
  const [err, setErr] = useState("");
  const { can } = useAuth();
  if (!can("network.manage")) return null;
  return (
    <Card title="Edge agent token" subtitle="The NetPilot edge agent runs on the dish's LAN (gRPC 192.168.100.1:9200) and pushes metrics with this token.">
      {tok ? <Alert tone="success">Token (copy now — shown once): <span className="break-all font-mono">{tok.token}</span></Alert> : <Button onClick={async () => { setErr(""); try { setTok(await post("/network/agent-tokens/", { name: "Starlink edge agent" })); } catch (x: any) { setErr(x.message); } }}>Create token</Button>}
      {err && <Alert tone="error" className="mt-2">{err}</Alert>}
      <pre className="mt-4 overflow-x-auto rounded-xl bg-navy-900 p-4 text-xs text-navy-50">{`docker run -d --network host -e NETPILOT_URL=https://api.netpilot.co.ke \\
  -e NETPILOT_AGENT_TOKEN=<token> -e TERMINAL_ID=<id> netpilot/edge-agent`}</pre>
      <p className="mt-2 text-xs text-slate-500">See docs/NETWORK_INTEGRATION.md → Starlink. Only metrics the dish actually exposes are stored; others are marked unavailable.</p>
    </Card>
  );
}

export default function Starlink() {
  const { data } = useApi<any>("/network/starlink/");
  return (
    <div className="space-y-6">
      <PageHeader title="Starlink upstream" subtitle="Availability, latency, throughput and interruptions." />
      <div className="grid gap-6 lg:grid-cols-2">{(data?.results ?? []).map((t: any) => <History key={t.id} t={t} />)}</div>
      <AgentToken />
      <ResourcePage title="Terminals" endpoint="/network/starlink/" canCreate canEdit columns={[{ key: "name", label: "Terminal" }, { key: "kit_number", label: "Kit" }, { key: "service_plan", label: "Plan" }, { key: "is_primary_uplink", label: "Primary", render: (t: any) => t.is_primary_uplink ? "Yes" : "Backup" }, { key: "status", label: "Status", render: (t: any) => <Badge>{t.status}</Badge> }]}
        fields={[{ name: "name", required: true }, { name: "node", type: "select", optionsFrom: { endpoint: "/network/nodes/", label: "name" } }, { name: "kit_number" }, { name: "serial_number" }, { name: "service_plan" }, { name: "account_reference" }, { name: "dish_ip" }, { name: "is_primary_uplink", type: "checkbox" }, { name: "latency_alert_ms", type: "number" }, { name: "loss_alert_percent", type: "number" }]} />
    </div>
  );
}
