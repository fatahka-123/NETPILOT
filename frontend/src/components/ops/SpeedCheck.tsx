"use client";
/** Check a customer's speed from the office, the same way the NetPilot Speed Test looks and runs: press GO, the needle
 *  measures ping, then download, then upload, then the results. Measured on the router that serves the customer. */
import { useEffect, useRef, useState } from "react";
import { AlertTriangle, ArrowDown, ArrowUp, CheckCircle2, Gauge as GaugeIcon, Info, Router as RouterIcon, Square, XCircle } from "lucide-react";
import { Alert, Button, Card, DemoBadge } from "@/components/ui";
import { SpeedGauge, Stat } from "@/components/NetPilotSpeedtest";
import { api } from "@/lib/api";
import type { Phase } from "@/lib/speedtest";

const VERDICT = {
  ok: { icon: CheckCircle2, cls: "text-emerald-600" }, info: { icon: Info, cls: "text-electric-600" },
  warning: { icon: AlertTriangle, cls: "text-amber-600" }, error: { icon: XCircle, cls: "text-red-600" },
} as const;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

type Res = { download_mbps?: number; upload_mbps?: number; latency_ms?: number; jitter_ms?: number };

export function SpeedCheck({ customerId }: { customerId: string | number }) {
  const [info, setInfo] = useState<any>(null);       // latest full reading (router, plan, limit, session, verdicts)
  const [error, setError] = useState("");
  const [phase, setPhase] = useState<Phase>("idle");
  const [running, setRunning] = useState(false);
  const [needle, setNeedle] = useState(0);           // what the gauge shows, gliding towards `target`
  const [res, setRes] = useState<Res>({});
  const [line, setLine] = useState<any>(null);
  const target = useRef(0);
  const stopped = useRef(false);

  const read = (ping: boolean) => api(`/network/speed-check/?customer=${customerId}&ping=${ping ? 1 : 0}`);

  useEffect(() => {  // load the router and plan so the page can say what will be tested
    stopped.current = false;
    read(false).then(setInfo).catch((e) => setError(e.message));
    return () => { stopped.current = true; };
  }, [customerId]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {  // smooth needle, like the speed test: glide towards each new reading
    if (!running) return;
    let raf = 0;
    const step = () => { setNeedle((n) => n + (target.current - n) * 0.12); raf = requestAnimationFrame(step); };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [running]);

  const measure = async (key: "download_mbps" | "upload_mbps", agent: boolean) => {
    // Routers reached directly are read every second for 8 s; routers behind a site agent report about once a
    // minute, so their latest reading is shown.
    let peak = 0;
    const rounds = agent ? 2 : 8;
    for (let i = 0; i < rounds && !stopped.current; i++) {
      const r = await read(false);
      const v = r.live && !r.live.pending ? Number(r.live[key] ?? 0) : 0;
      target.current = v; peak = Math.max(peak, v);
      setInfo(r);
      await sleep(agent ? 1500 : 1000);
    }
    return peak;
  };

  const go = async () => {
    stopped.current = false;
    setError(""); setRes({}); setLine(null); setNeedle(0); target.current = 0;
    setRunning(true); setPhase("ping");
    try {
      const first = await read(true);
      setInfo(first);
      if (first.problem) { setPhase("idle"); return; }
      const agent = first.router?.mode === "agent";
      setLine(first.line || null);
      setRes({ latency_ms: first.line?.avg_ms ?? undefined, jitter_ms: first.line?.jitter_ms ?? undefined });
      if (stopped.current) return;

      setPhase("download");
      const down = await measure("download_mbps", agent);
      setRes((r) => ({ ...r, download_mbps: down }));
      if (stopped.current) return;
      target.current = 0; setNeedle(0);

      setPhase("upload");
      const up = await measure("upload_mbps", agent);
      setRes((r) => ({ ...r, upload_mbps: up }));
      if (stopped.current) return;

      if (agent && first.line?.pending) {  // the site agent pings within a minute: pick the answer up if it's there
        const again = await read(true).catch(() => null);
        if (again) {
          setInfo(again); setLine(again.line);
          setRes((r) => ({ ...r, latency_ms: again.line?.avg_ms ?? undefined, jitter_ms: again.line?.jitter_ms ?? undefined }));
        }
      }
      // Readings during download/upload skip the ping, so keep the line-quality findings from the first step.
      setInfo((i: any) => {
        const seen = new Set((i.verdict || []).map((v: any) => v.text));
        return { ...i, verdict: [...(i.verdict || []), ...(first.verdict || []).filter((v: any) => !seen.has(v.text))] };
      });
      setPhase("done");
    } catch (e: any) {
      setError(e.message); setPhase("idle");
    } finally { setRunning(false); target.current = 0; }
  };

  const stop = () => { stopped.current = true; setRunning(false); setPhase("idle"); };

  if (error && !info) return <Alert tone="error">{error}</Alert>;
  if (!info) return <div className="h-72 animate-pulse rounded-2xl bg-slate-100 dark:bg-white/5" />;
  if (info.problem) return <Alert tone="info">{info.problem}</Alert>;

  const plan = info.plan || {}, limit = info.limit || {}, s = info.session || {};
  const agent = info.router?.mode === "agent";
  const planDown = plan.download_mbps;
  const pct = phase === "done" && planDown && res.download_mbps != null ? Math.round((100 * res.download_mbps) / planDown) : null;

  return (
    <div data-testid="speed-check">
      <Card title={<span className="flex items-center gap-2"><GaugeIcon className="h-5 w-5 text-electric-500" />NetPilot Speed Test · this customer</span>}
        subtitle="Press GO. Measured on your router, so the customer's Wi-Fi and phone don't affect it.">
        <div className="grid items-center gap-6 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
          <div>
            <SpeedGauge mbps={needle} phase={phase} running={running} onGo={go} />
            <p className="mt-2 flex flex-wrap items-center justify-center gap-1.5 text-xs text-slate-500">
              <RouterIcon className="h-3.5 w-3.5" />Router: {info.router?.name}{agent ? " · via site agent" : ""}
              {info.simulated && <DemoBadge label="Simulated" />}
            </p>
            {running && <div className="mt-3 text-center"><Button size="sm" variant="outline" onClick={stop}><Square className="h-3.5 w-3.5" />Stop</Button></div>}
          </div>

          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3" data-testid="speed-results">
              <Stat label="Download" icon={<ArrowDown className="h-3.5 w-3.5 text-cyan-500" />} value={phase === "download" && running ? undefined : res.download_mbps} unit="Mbps" active={running && phase === "download"} />
              <Stat label="Upload" icon={<ArrowUp className="h-3.5 w-3.5 text-purple-500" />} value={phase === "upload" && running ? undefined : res.upload_mbps} unit="Mbps" active={running && phase === "upload"} />
              <Stat label="Ping" value={res.latency_ms} unit="ms" active={running && phase === "ping"} />
              <Stat label="Jitter" value={res.jitter_ms} unit="ms" active={running && phase === "ping"} />
            </div>

            <dl className="divide-y divide-slate-100 rounded-xl bg-slate-50 px-3 text-sm dark:divide-white/10 dark:bg-white/5">
              <div className="flex justify-between gap-3 py-2"><dt className="text-slate-500">Plan</dt><dd className="text-right font-medium">{plan.name} · {plan.download_mbps}/{plan.upload_mbps} Mbps</dd></div>
              <div className="flex justify-between gap-3 py-2"><dt className="text-slate-500">Speed the router allows</dt>
                <dd className={`text-right font-medium ${limit.matches_plan === false ? "text-red-600" : limit.matches_plan ? "text-emerald-600" : ""}`} data-testid="speed-limit">
                  {limit.download_mbps != null ? `${limit.download_mbps}/${limit.upload_mbps ?? "—"} Mbps` : "—"}
                  {limit.matches_plan === true ? " ✓" : limit.matches_plan === false ? " ✕" : ""}</dd></div>
              <div className="flex justify-between gap-3 py-2"><dt className="text-slate-500">Connection</dt>
                <dd className="text-right">{s.error ? "Router unreachable" : s.online ? `Online${s.uptime ? ` · up ${s.uptime}` : ""}` : "Offline"}</dd></div>
              {line?.loss_percent != null && <div className="flex justify-between gap-3 py-2"><dt className="text-slate-500">Packets lost</dt><dd className="text-right">{line.loss_percent}%</dd></div>}
            </dl>

            {error && <Alert tone="error">{error}</Alert>}
            {phase === "ping" && running && agent && <p className="text-sm text-slate-500">Asking the site agent… it answers within a minute.</p>}
            {line?.pending && phase === "done" && <p className="text-sm text-slate-500">The site agent is still pinging the customer&apos;s router; press GO again in a minute for ping and jitter.</p>}
            {phase === "done" && (
              <div className="space-y-2" data-testid="speed-verdict">
                {pct != null && (
                  <Alert tone={pct >= 85 ? "success" : "info"}>
                    <b>The customer used up to {res.download_mbps?.toFixed(1)} Mbps of their {planDown} Mbps ({pct}%) during the test. </b>
                    {pct < 85 && "That's what they were using, not the most they can get: ask them to start a big download or run the speed test in their portal, then press GO again."}
                  </Alert>
                )}
                {(info.verdict || []).map((v: any, i: number) => { const V = VERDICT[v.tone as keyof typeof VERDICT] || VERDICT.info; return <div key={i} className="flex items-start gap-2 text-sm"><V.icon className={`mt-0.5 h-4 w-4 shrink-0 ${V.cls}`} /><span>{v.text}</span></div>; })}
              </div>
            )}
          </div>
        </div>
      </Card>
    </div>
  );
}
