"use client";
import { Activity, CheckCircle2, Gauge as GaugeIcon, Play, XCircle } from "lucide-react";
import { useState } from "react";
import { Gauge, Lines } from "@/components/Charts";
import { Alert, Badge, Button, Card, DemoBadge, Field, Loading, PageHeader, Select, Table, useToast } from "@/components/ui";
import { api, post } from "@/lib/api";
import { date, dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import OoklaSpeedtest from "@/components/OoklaSpeedtest";
import NetPilotSpeedtest from "@/components/NetPilotSpeedtest";
import MyWifi from "@/components/portal/MyWifi";

export default function InternetPage() {
  const toast = useToast();
  const subs = useApi<any>("/subscriptions/subscriptions/");
  const health = useApi<any>("/quality/health-score/");
  const history = useApi<any>("/quality/history/");
  const status = useApi<any>("/network/incidents/status_page/");
  const [diag, setDiag] = useState<any>(null);
  const [diagBusy, setDiagBusy] = useState(false);
  const sub = (subs.data?.results ?? []).find((s: any) => ["active", "grace", "suspended", "expired"].includes(s.status));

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
        <div className="space-y-4 lg:col-span-2">
          <NetPilotSpeedtest mode="customer" onSaved={() => { health.reload(); history.reload(); }} />
          {(health.data?.recommendations ?? []).length > 0 && <div className="space-y-2">{health.data.recommendations.map((r: any) => <Alert key={r.type} tone="info">{r.message}</Alert>)}</div>}
        </div>
      </div>

      <p className="mt-6 text-sm text-slate-500">Want a second opinion? Compare with Speedtest by Ookla:</p>
      <div className="mt-2" id="ookla"><OoklaSpeedtest mode="customer" onSaved={() => { health.reload(); history.reload(); }} /></div>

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
          <Lines data={(history.data?.tests ?? []).map((t: any) => ({ ...t, at: date(t.at) }))} x="at" ys={[{ key: "down", color: "#1E7BFF", name: "Download" }, { key: "up", color: "#10B981", name: "Upload" }]} format={(v) => `${v}`} />
          <Button size="sm" variant="outline" className="mt-2" onClick={() => api("/quality/speed-tests/report/?format_type=pdf", { raw: true }).then(async (r: Response) => { const b = await r.blob(); window.open(URL.createObjectURL(b)); })}>Download report (PDF)</Button>
        </Card>
        <Card title="Connection interruptions (30 days)">
          <Table rows={history.data?.interruptions ?? []} empty="No interruptions recorded." columns={[{ key: "at", label: "When", render: (r: any) => dt(r.at) }, { key: "detail", label: "Detail" }]} />
        </Card>
      </div>
      <MyWifi />
    </div>
  );
}
