"use client";
import { Activity, CheckCircle2, Gauge as GaugeIcon, Play, XCircle } from "lucide-react";
import { useState } from "react";
import { Gauge, Lines } from "@/components/Charts";
import { Alert, Badge, Button, Card, DemoBadge, Field, Loading, PageHeader, Select, Table, useToast } from "@/components/ui";
import { api, post } from "@/lib/api";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import OoklaSpeedtest from "@/components/OoklaSpeedtest";

async function measure(onProgress: (s: string) => void) {
  const base = "/api/v1/quality/speedtest";
  onProgress("Measuring latency…");
  const pings: number[] = [];
  for (let i = 0; i < 8; i++) { const t = performance.now(); await fetch(`${base}/ping/?t=${Math.random()}`, { cache: "no-store" }); pings.push(performance.now() - t); }
  pings.sort((a, b) => a - b);
  const latency = pings.slice(0, 6).reduce((a, b) => a + b, 0) / 6;
  const jitter = pings.slice(1).reduce((a, p, i) => a + Math.abs(p - pings[i]), 0) / (pings.length - 1);
  onProgress("Testing download…");
  let t = performance.now();
  const dl = await fetch(`${base}/download/?size=20&t=${Math.random()}`, { cache: "no-store" });
  const bytes = (await dl.arrayBuffer()).byteLength;
  const down = (bytes * 8) / ((performance.now() - t) / 1000) / 1e6;
  onProgress("Testing upload…");
  const payload = new Uint8Array(8 * 1024 * 1024);
  crypto.getRandomValues(payload.subarray(0, 65536));
  t = performance.now();
  await fetch(`${base}/upload/`, { method: "POST", body: payload });
  const up = (payload.byteLength * 8) / ((performance.now() - t) / 1000) / 1e6;
  return { latency_ms: +latency.toFixed(1), jitter_ms: +jitter.toFixed(1), download_mbps: +down.toFixed(2), upload_mbps: +up.toFixed(2) };
}

export default function InternetPage() {
  const toast = useToast();
  const subs = useApi<any>("/subscriptions/subscriptions/");
  const health = useApi<any>("/quality/health-score/");
  const history = useApi<any>("/quality/history/");
  const status = useApi<any>("/network/incidents/status_page/");
  const [progress, setProgress] = useState("");
  const [conn, setConn] = useState("wifi");
  const [result, setResult] = useState<any>(null);
  const [diag, setDiag] = useState<any>(null);
  const [diagBusy, setDiagBusy] = useState(false);
  const sub = (subs.data?.results ?? []).find((s: any) => ["active", "grace", "suspended", "expired"].includes(s.status));

  const run = async () => {
    setResult(null);
    try {
      const m = await measure(setProgress);
      setProgress("Saving…");
      const saved = await post("/quality/speed-tests/", { ...m, connection_type: conn });
      setResult(saved);
      health.reload(); history.reload();
    } catch (e: any) { toast(e.message, "error"); }
    setProgress("");
  };

  return (
    <div>
      <PageHeader title="Internet & speed" subtitle="Test your speed, check your connection and fix common issues." />
      {status.data?.active?.length > 0 && <Alert tone="warning" className="mb-6">Known issue: {status.data.active[0].title} ({status.data.active[0].reference}). We'll notify you when it's fixed.</Alert>}
      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Internet Health Score">
          {health.loading ? <Loading /> : (
            <>
              <Gauge value={health.data?.score ?? null} label={health.data?.label} />
              <ul className="mt-4 space-y-1 text-sm">{Object.entries(health.data?.components ?? {}).map(([k, v]: any) => (
                <li key={k} className="flex justify-between"><span className="text-slate-500">{k.replace("_", " ")}</span><span className="font-medium">{v}/100</span></li>))}</ul>
              {health.data?.missing?.length > 0 && <p className="mt-2 text-xs text-slate-500">Not yet measured: {health.data.missing.join(", ")}</p>}
              <p className="mt-3 text-xs text-slate-500">{health.data?.explanation}</p>
            </>
          )}
        </Card>
        <Card title="Quick speed test" className="lg:col-span-2" subtitle="A quick check of your device → NetPilot path, including your Wi-Fi. For the full test, use Speedtest by Ookla below.">
          <div className="flex flex-wrap items-end gap-3">
            <Field label="How are you connected?"><Select value={conn} onChange={(e) => setConn(e.target.value)} options={[{ value: "wifi", label: "Wi-Fi" }, { value: "ethernet", label: "Ethernet cable" }, { value: "unknown", label: "Not sure" }]} /></Field>
            <Button onClick={run} loading={!!progress}><Play className="h-4 w-4" />{progress || "Start test"}</Button>
          </div>
          {result && (
            <div className="mt-5">
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                {[["Download", `${result.download_mbps} Mbps`], ["Upload", `${result.upload_mbps} Mbps`], ["Latency", `${result.latency_ms} ms`], ["Jitter", `${result.jitter_ms} ms`]].map(([l, v]) => (
                  <div key={l} className="rounded-xl bg-slate-50 p-3 text-center dark:bg-white/5"><p className="text-xs text-slate-500">{l}</p><p className="text-xl font-bold">{v}</p></div>))}
              </div>
              <Alert tone="info" className="mt-4"><b>{result.result_interpretation?.verdict}</b>{result.result_interpretation?.tips?.map((t: string) => <span key={t} className="mt-1 block">{t}</span>)}
                <span className="mt-2 block text-xs opacity-80">{result.result_interpretation?.disclaimer}</span></Alert>
            </div>
          )}
          {(health.data?.recommendations ?? []).length > 0 && <div className="mt-4 space-y-2">{health.data.recommendations.map((r: any) => <Alert key={r.type} tone="info">{r.message}</Alert>)}</div>}
        </Card>
      </div>

      <div className="mt-6" id="ookla"><OoklaSpeedtest mode="customer" onSaved={() => { health.reload(); history.reload(); }} /></div>

      <Card className="mt-6" title={<span className="flex items-center gap-2"><Activity className="h-5 w-5 text-electric-500" />Automatic troubleshooting</span>}
        action={sub && <Button loading={diagBusy} onClick={async () => { setDiagBusy(true); try { setDiag(await post(`/subscriptions/subscriptions/${sub.id}/diagnose/`)); } catch (e: any) { toast(e.message, "error"); } setDiagBusy(false); }}>Run diagnostics</Button>}>
        {!diag ? <p className="text-sm text-slate-500">Checks upstream, your serving router, PPPoE login, latency and packet loss, interface errors and your access point.</p> : (
          <div>
            <div className="mb-3 flex items-center gap-2"><Badge>{diag.overall}</Badge><DemoBadge show={diag.simulated} label="Simulated network readings" /></div>
            <ul className="space-y-3">{diag.checks.map((c: any) => (
              <li key={c.check} className="flex gap-3">{c.status === "pass" ? <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-500" /> : c.status === "skip" ? <GaugeIcon className="h-5 w-5 shrink-0 text-slate-400" /> : <XCircle className={`h-5 w-5 shrink-0 ${c.status === "warn" ? "text-amber-500" : "text-red-500"}`} />}
                <div><p className="font-medium capitalize">{c.check.replace(/_/g, " ")}</p><p className="text-sm text-slate-500">{c.detail}</p>{c.recommendation && <p className="text-sm text-electric-700 dark:text-electric-300">→ {c.recommendation}</p>}</div></li>))}</ul>
            {diag.escalate && <Button className="mt-4" href={`/portal/support?diag=${diag.report_id}`}>Open a ticket with this report</Button>}
          </div>
        )}
      </Card>

      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Card title="Speed history">
          <Lines data={(history.data?.tests ?? []).map((t: any) => ({ ...t, at: new Date(t.at).toLocaleDateString() }))} x="at" ys={[{ key: "down", color: "#1E7BFF", name: "Download" }, { key: "up", color: "#10B981", name: "Upload" }]} format={(v) => `${v}`} />
          <Button size="sm" variant="outline" className="mt-2" onClick={() => api("/quality/speed-tests/report/?format_type=pdf", { raw: true }).then(async (r: Response) => { const b = await r.blob(); window.open(URL.createObjectURL(b)); })}>Download report (PDF)</Button>
        </Card>
        <Card title="Connection interruptions (30 days)">
          <Table rows={history.data?.interruptions ?? []} empty="No interruptions recorded." columns={[{ key: "at", label: "When", render: (r: any) => dt(r.at) }, { key: "detail", label: "Detail" }]} />
        </Card>
      </div>
    </div>
  );
}
