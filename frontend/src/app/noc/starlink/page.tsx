"use client";
import { useEffect, useState } from "react";
import { Lines } from "@/components/Charts";
import ResourcePage from "@/components/ResourcePage";
import { Alert, Badge, Button, Card, PageHeader, ErrorState, Secret, useToast } from "@/components/ui";
import { confirmAction } from "@/components/Dialogs";
import { post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useApi } from "@/lib/hooks";
import { BIZ_TZ, dt } from "@/lib/format";

const ACTIONS: [string, string, string][] = [["reboot", "Restart dish", "Restart the dish? Internet at this site stops for 2–5 minutes."],
  ["stow", "Stow (lay flat)", "Stow the dish? It lies flat and internet at this site STOPS until you unstow it. Use it before moving the dish or in a storm."],
  ["unstow", "Unstow", "Unstow the dish so it goes back to work?"]];

const METRIC_NAMES: Record<string, string> = { obstruction_percent: "how much of the sky is blocked", snr: "signal quality", uptime_seconds: "how long it has been on",
  latency_ms: "latency", packet_loss_percent: "packet loss", downlink_throughput_bps: "download speed", uplink_throughput_bps: "upload speed" };
/** "Online" is only trusted while the dish keeps reporting (it is checked every minute). */
const quiet = (t: any) => {
  if (t.status !== "online" || !t.last_seen_at) return "";
  const min = (Date.now() - new Date(t.last_seen_at).getTime()) / 60000;
  return min > 10 ? `no report for ${min < 120 ? `${Math.round(min)} min` : min < 2880 ? `${Math.round(min / 60)} h` : `${Math.round(min / 1440)} days`}` : "";
};

function History({ t }: { t: any }) {
  const { data, error, reload } = useApi<any>(`/network/starlink/${t.id}/history/?hours=48`);
  const { can } = useAuth();
  const toast = useToast();
  if (error) return <ErrorState error={error} />;
  if (!data) return <div className="h-[560px] animate-pulse rounded-2xl bg-slate-100 dark:bg-white/5" aria-busy="true" />;
  const map = (k: string, f = 1) => (data.series[k] ?? []).map((p: any) => ({ t: new Date(p.t).toLocaleString("en-GB", { day: "2-digit", hour: "2-digit", timeZone: BIZ_TZ }), v: +(p.v / f).toFixed(2) }));
  const m = t.latest_metrics || {};
  const act = async (what: string, ask: string) => {
    if (!(await confirmAction(ask))) return;
    try { const r = await post(`/network/starlink/${t.id}/control/`, { action: what }); toast(r.detail, "success"); reload(); } catch (x: any) { toast(x.message, "error"); }
  };
  const last = data.last_action;
  return (
    <Card title={<span className="flex items-center gap-2">{t.name}{quiet(t) ? <Badge tone="amber">Not reporting</Badge> : <Badge>{t.status}</Badge>}</span>} subtitle={[t.service_plan, t.kit_number && `kit ${t.kit_number}`, `${data.interruptions} interruption${data.interruptions === 1 ? "" : "s"} (48h)`, quiet(t)].filter(Boolean).join(" · ")}
      action={can("network.provision") ? <div className="flex flex-wrap gap-1">{ACTIONS.map(([a, l, ask]) => <Button key={a} size="sm" variant="outline" onClick={() => act(a, ask)}>{l}</Button>)}</div> : undefined}>
      <div className="mb-3 grid grid-cols-3 gap-2 text-xs sm:grid-cols-6">
        {([["Latency", m.latency_ms != null && `${Math.round(m.latency_ms)} ms`], ["Loss", m.packet_loss_percent != null && `${m.packet_loss_percent}%`],
          ["Down", m.downlink_throughput_bps != null && `${(m.downlink_throughput_bps / 1e6).toFixed(1)} Mbps`], ["Up", m.uplink_throughput_bps != null && `${(m.uplink_throughput_bps / 1e6).toFixed(1)} Mbps`],
          ["Obstructed", m.obstruction_percent != null && `${m.obstruction_percent}%`], ["State", m.state]] as const).map(([k, v]) => (
          <div key={k} className="rounded-lg bg-slate-50 p-2 dark:bg-white/5"><p className="text-slate-500">{k}</p><p className={`font-semibold ${k === "Obstructed" && m.obstruction_percent > t.obstruction_alert_percent ? "text-amber-600" : ""}`}>{v || "—"}</p></div>))}
      </div>
      {last && <Alert tone={last.ok ? "success" : "error"} className="mb-3">Last action: {last.what} — {last.detail} ({dt(last.at)})</Alert>}
      <Lines data={map("latency_ms")} x="t" ys={[{ key: "v", color: "var(--chart-1)", name: "Latency ms" }]} height={180} />
      {data.series.downlink_throughput_bps && <Lines data={map("downlink_throughput_bps", 1e6)} x="t" ys={[{ key: "v", color: "#10B981", name: "Downlink Mbps" }]} height={160} />}
      {data.series.obstruction_percent && <Lines data={map("obstruction_percent")} x="t" ys={[{ key: "v", color: "#F59E0B", name: "Obstructed %" }]} height={140} />}
      {data.series.packet_loss_percent && <Lines data={map("packet_loss_percent")} x="t" ys={[{ key: "v", color: "#EF4444", name: "Packet loss %" }]} height={140} />}
      {m.obstruction_percent > t.obstruction_alert_percent && <Alert tone="warning" className="mt-2">The sky view is {m.obstruction_percent}% blocked. Move the dish higher or away from trees / walls (check with the Starlink app → Obstructions).</Alert>}
      {data.unavailable_metrics?.length > 0 && <p className="mt-2 text-xs text-slate-500">This dish doesn't report: {data.unavailable_metrics.map((k: string) => METRIC_NAMES[k] || k.replace(/_/g, " ")).join(", ")}.</p>}
    </Card>
  );
}

function AgentToken() {
  const [tok, setTok] = useState<any>(null);
  const [origin, setOrigin] = useState("https://<your NetPilot address>");
  useEffect(() => setOrigin(window.location.origin), []);
  const [err, setErr] = useState("");
  const { can } = useAuth();
  if (!can("network.change")) return null;
  return (
    <Card title="Edge agent token" subtitle="The NetPilot edge agent runs on the dish's LAN (gRPC 192.168.100.1:9200) and pushes metrics with this token.">
      {tok ? <Alert tone="success">Token (copy now — shown once): <Secret value={tok.token} /></Alert> : <Button onClick={async () => { setErr(""); try { setTok(await post("/network/agent-tokens/", { name: "Starlink edge agent" })); } catch (x: any) { setErr(x.message); } }}>Create token</Button>}
      {err && <Alert tone="error" className="mt-2">{err}</Alert>}
      <pre className="mt-4 overflow-x-auto rounded-xl bg-navy-900 p-4 text-xs text-navy-50">{`docker run -d --restart unless-stopped --network host \\
  -e NETPILOT_API=${origin}/api/v1 \\
  -e NETPILOT_AGENT_TOKEN=<token> -e STARLINK_TERMINAL_ID=<id> \\
  -e MIKROTIK_ROUTERS='[{"id":<router id>,"host":"192.168.88.1","user":"netpilot","password":"..."}]' \\
  netpilot-agent`}</pre>
      <p className="mt-2 text-xs text-slate-500">Full steps (Raspberry Pi or inside the MikroTik): Devices → Install guides → Site agent. Only metrics the dish actually exposes are stored; others are marked unavailable.</p>
    </Card>
  );
}

export default function Starlink() {
  const { data } = useApi<any>("/network/starlink/");
  const { can } = useAuth();
  return (
    <div className="space-y-6">
      <PageHeader title="Starlink upstream" subtitle="Availability, latency, throughput, obstructions and interruptions — and restart or stow a dish from here (through the site agent next to it)."
        actions={<Button variant="outline" href="/admin/devices/guide#starlink">Install guide</Button>} />
      <div className="grid gap-6 lg:grid-cols-2">{(data?.results ?? []).map((t: any) => <History key={t.id} t={t} />)}</div>
      <AgentToken />
      <ResourcePage title="Terminals" endpoint="/network/starlink/" canCreate={can("network.manage")} canEdit={can("network.manage")} columns={[{ key: "name", label: "Terminal" }, { key: "kit_number", label: "Kit" }, { key: "service_plan", label: "Plan" }, { key: "is_primary_uplink", label: "Primary", render: (t: any) => t.is_primary_uplink ? "Yes" : "Backup" }, { key: "status", label: "Status", render: (t: any) => <Badge>{t.status}</Badge> }]}
        fields={[{ name: "name", required: true }, { name: "node", label: "Site", type: "select", optionsFrom: { endpoint: "/network/nodes/", label: "name" }, hint: "Needed for restart/stow: the site's agent does it" }, { name: "kit_number" }, { name: "serial_number" }, { name: "service_plan" }, { name: "account_reference" }, { name: "dish_ip" }, { name: "is_primary_uplink", type: "checkbox" }, { name: "latency_alert_ms", type: "number" }, { name: "loss_alert_percent", type: "number" }, { name: "obstruction_alert_percent", type: "number", hint: "Warn when the sky view is blocked more than this %" }]} />
    </div>
  );
}
