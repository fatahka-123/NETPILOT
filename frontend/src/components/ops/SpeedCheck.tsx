"use client";
/** Check a customer's speed from the office, looking and moving like the NetPilot Speed Test: press GO, the needle
 *  measures ping, download (10 s), upload (10 s), then shows the results. Speeds are read on the router serving the
 *  customer several times a second; the customer's own speed tests (their real top speed) appear underneath, live. */
import { useEffect, useRef, useState } from "react";
import { AlertTriangle, ArrowDown, ArrowUp, CheckCircle2, Gauge as GaugeIcon, Info, Laptop, Router as RouterIcon, Send, Smartphone, Sparkles, Square, Wifi, XCircle } from "lucide-react";
import { Alert, Button, Card, DemoBadge, useToast } from "@/components/ui";
import { SpeedGauge, Stat } from "@/components/NetPilotSpeedtest";
import { api, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt } from "@/lib/format";
import type { Phase } from "@/lib/speedtest";

const VERDICT = {
  ok: { icon: CheckCircle2, cls: "text-emerald-600" }, info: { icon: Info, cls: "text-electric-600" },
  warning: { icon: AlertTriangle, cls: "text-amber-600" }, error: { icon: XCircle, cls: "text-red-600" },
} as const;
const PHASE_SECONDS = 10;           // same length as the NetPilot Speed Test
const WINDOW_MS = 1200;             // the needle shows the average of the last 1.2 s, like the speed test's live value
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

type Res = { download_mbps?: number; upload_mbps?: number; latency_ms?: number; jitter_ms?: number };
type Sample = { t: number; v: number };

/** The result of a phase: the speed the customer reached, leaving out brief spikes (the top 10% of readings). */
function reached(samples: Sample[]) {
  if (!samples.length) return 0;
  const v = samples.map((s) => s.v).sort((a, b) => a - b);
  return v[Math.min(v.length - 1, Math.floor(v.length * 0.9))];
}

function ago(iso: string) {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  return s < 60 ? "just now" : s < 3600 ? `${Math.round(s / 60)} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : dt(iso);
}

export function SpeedCheck({ customerId }: { customerId: string | number }) {
  const toast = useToast();
  const { can } = useAuth();
  const canMessage = can("customers.manage") || can("notifications.manage") || can("customers.create");
  const [info, setInfo] = useState<any>(null);
  const [error, setError] = useState("");
  const [phase, setPhase] = useState<Phase>("idle");
  const [running, setRunning] = useState(false);
  const [needle, setNeedle] = useState(0);
  const [progress, setProgress] = useState(0);
  const [res, setRes] = useState<Res>({});
  const [line, setLine] = useState<any>(null);
  const [tests, setTests] = useState<any[]>([]);
  const [fresh, setFresh] = useState<any>(null);    // a test the customer finished while this page was open
  const [asking, setAsking] = useState(false);
  const target = useRef(0);
  const motion = useRef({ x: 0, v: 0 });
  const stopped = useRef(false);
  const seen = useRef<number | null>(null);

  const q = (extra: string) => api(`/network/speed-check/?customer=${customerId}&${extra}`);

  useEffect(() => {
    stopped.current = false;
    q("ping=0").then((d) => { setInfo(d); setTests(d.device_tests || []); seen.current = d.device_tests?.[0]?.id ?? 0; })
      .catch((e) => setError(e.message));
    return () => { stopped.current = true; };
  }, [customerId]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {  // watch for a speed test the customer runs on their own device
    const t = setInterval(async () => {
      if (document.hidden) return;
      try {
        const d = await q("part=tests");
        const list = d.device_tests || [];
        setTests(list);
        if (seen.current != null && list[0] && list[0].id !== seen.current) {
          seen.current = list[0].id;
          setFresh(list[0]);
          if (!running) {  // show it on the gauge, like a finished test
            setPhase("done"); setLine(null);
            setRes({ download_mbps: list[0].download_mbps, upload_mbps: list[0].upload_mbps, latency_ms: list[0].latency_ms, jitter_ms: list[0].jitter_ms ?? undefined });
          }
        }
      } catch { /* try again next time */ }
    }, 8000);
    return () => clearInterval(t);
  }, [customerId, running]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {  // a real needle: springs towards the reading with a little weight, 60 times a second
    if (!running) return;
    let raf = 0;
    const step = () => {
      const m = motion.current;
      m.v = (m.v + (target.current - m.x) * 0.06) * 0.78;
      m.x = Math.max(0, m.x + m.v);
      setNeedle(m.x);
      raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [running]);

  const measure = async (key: "download_mbps" | "upload_mbps", agent: boolean) => {
    const samples: Sample[] = [];
    const t0 = Date.now();
    target.current = 0; motion.current = { x: 0, v: 0 };
    if (agent) {  // a site agent reports about once a minute: show its latest reading
      for (let i = 0; i < 2 && !stopped.current; i++) {
        const r = await q("ping=0");
        setInfo(r);
        const v = r.live && !r.live.pending ? Number(r.live[key] ?? 0) : 0;
        samples.push({ t: Date.now(), v }); target.current = v;
        setProgress(Math.min(1, (Date.now() - t0) / 4000));
        await sleep(1800);
      }
      return reached(samples);
    }
    while (!stopped.current && Date.now() - t0 < PHASE_SECONDS * 1000) {
      const asked = Date.now();
      try {
        const r = await q("part=live");
        if (r.error) throw new Error(r.error);
        samples.push({ t: Date.now(), v: Number(r[key] ?? 0) });
      } catch (e: any) { if (!samples.length) throw e; }
      const recent = samples.filter((s) => Date.now() - s.t <= WINDOW_MS);
      target.current = recent.length ? recent.reduce((a, s) => a + s.v, 0) / recent.length : 0;
      setProgress(Math.min(1, (Date.now() - t0) / (PHASE_SECONDS * 1000)));
      await sleep(Math.max(0, 250 - (Date.now() - asked)));  // about 4 readings a second
    }
    return reached(samples);
  };

  const go = async () => {
    stopped.current = false;
    setError(""); setRes({}); setLine(null); setFresh(null); setNeedle(0); setProgress(0);
    target.current = 0; motion.current = { x: 0, v: 0 };
    setRunning(true); setPhase("ping");
    try {
      const first = await q("ping=1");
      setInfo(first);
      if (first.problem) { setPhase("idle"); return; }
      const agent = first.router?.mode === "agent";
      setLine(first.line || null);
      setRes({ latency_ms: first.line?.avg_ms ?? undefined, jitter_ms: first.line?.jitter_ms ?? undefined });
      if (stopped.current) return;

      setPhase("download"); setProgress(0);
      const down = await measure("download_mbps", agent);
      setRes((r) => ({ ...r, download_mbps: down }));
      if (stopped.current) return;

      setPhase("upload"); setProgress(0);
      const up = await measure("upload_mbps", agent);
      setRes((r) => ({ ...r, upload_mbps: up }));
      if (stopped.current) return;

      let last = first;
      if (agent && first.line?.pending) {
        const again = await q("ping=1").catch(() => null);
        if (again) { last = again; setLine(again.line); setRes((r) => ({ ...r, latency_ms: again.line?.avg_ms ?? undefined, jitter_ms: again.line?.jitter_ms ?? undefined })); }
      }
      const now = await q("ping=0").catch(() => null);  // fresh connection, limit and verdicts, keeping the line findings
      setInfo((i: any) => {
        const base = now || i;
        const texts = new Set((base.verdict || []).map((v: any) => v.text));
        return { ...base, verdict: [...(base.verdict || []), ...(last.verdict || []).filter((v: any) => !texts.has(v.text))] };
      });
      setPhase("done");
    } catch (e: any) {
      setError(e.message); setPhase("idle");
    } finally { setRunning(false); target.current = 0; setProgress(0); }
  };

  const stop = () => { stopped.current = true; setRunning(false); setPhase("idle"); setProgress(0); };

  const askCustomer = async () => {
    setAsking(true);
    try {
      await post(`/ops/customers/${customerId}/message/`, {
        channel: "sms",
        text: `Hi {name}, to check your internet speed please open ${window.location.origin}/portal/internet and press GO on the speed test. Thank you, NetPilot`,
      });
      toast("Sent. Their result will appear here as soon as they finish.", "success");
    } catch (e: any) { toast(e.message, "error"); } finally { setAsking(false); }
  };

  if (error && !info) return <Alert tone="error">{error}</Alert>;
  if (!info) return <div className="h-72 animate-pulse rounded-2xl bg-slate-100 dark:bg-white/5" />;
  if (info.problem) return <Alert tone="info">{info.problem}</Alert>;

  const plan = info.plan || {}, limit = info.limit || {}, s = info.session || {};
  const agent = info.router?.mode === "agent";
  const planDown = plan.download_mbps;
  const fromDevice = phase === "done" && fresh && !line;
  const pct = phase === "done" && !fromDevice && planDown && res.download_mbps != null ? Math.round((100 * res.download_mbps) / planDown) : null;
  const best = tests.length ? tests.reduce((a, t) => (t.download_mbps > a.download_mbps ? t : a), tests[0]) : null;

  return (
    <div className="space-y-4" data-testid="speed-check">
      <Card title={<span className="flex items-center gap-2"><GaugeIcon className="h-5 w-5 text-electric-500" />NetPilot Speed Test · this customer</span>}
        subtitle="Press GO. Read on your router about 4 times a second, so the customer's Wi-Fi and phone don't affect it.">
        <div className="grid items-center gap-6 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
          <div>
            <SpeedGauge mbps={needle} phase={phase} running={running} onGo={go} />
            <div className={`mx-auto mt-1 h-1 w-48 overflow-hidden rounded-full bg-slate-200 transition-opacity dark:bg-white/10 ${running ? "opacity-100" : "opacity-0"}`} aria-hidden>
              <div className={`h-full rounded-full ${phase === "upload" ? "bg-purple-500" : "bg-cyan-500"}`} style={{ width: `${Math.round(progress * 100)}%`, transition: "width .25s linear" }} />
            </div>
            <p className="mt-2 flex flex-wrap items-center justify-center gap-1.5 text-xs text-slate-500">
              {fromDevice ? <><Smartphone className="h-3.5 w-3.5" />Customer&apos;s own test · {fresh.connection_type === "ethernet" ? "cable" : fresh.connection_type || "device"} · {ago(fresh.created_at)}</>
                : <><RouterIcon className="h-3.5 w-3.5" />Router: {info.router?.name}{agent ? " · via site agent" : ""}</>}
              {info.simulated && !fromDevice && <DemoBadge label="Simulated" />}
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
            {fromDevice && (
              <Alert tone={fresh.percent_of_plan == null ? "info" : fresh.percent_of_plan >= 85 ? "success" : fresh.percent_of_plan >= 50 ? "warning" : "error"}>
                <b>The customer just tested on their own device: {fresh.download_mbps.toFixed(1)} Mbps{fresh.percent_of_plan != null ? `, ${fresh.percent_of_plan}% of their plan` : ""}.</b> This is their real top speed.
              </Alert>
            )}
            {phase === "done" && !fromDevice && (
              <div className="space-y-2" data-testid="speed-verdict">
                {pct != null && (
                  <Alert tone={pct >= 85 ? "success" : "info"}>
                    <b>The customer reached {res.download_mbps?.toFixed(1)} Mbps of their {planDown} Mbps ({pct}%) during the test. </b>
                    {pct < 85 && "That's what they were using, not the most they can get. For their real top speed, ask them to run the speed test on their phone: the result shows up below."}
                  </Alert>
                )}
                {(info.verdict || []).map((v: any, i: number) => { const V = VERDICT[v.tone as keyof typeof VERDICT] || VERDICT.info; return <div key={i} className="flex items-start gap-2 text-sm"><V.icon className={`mt-0.5 h-4 w-4 shrink-0 ${V.cls}`} /><span>{v.text}</span></div>; })}
              </div>
            )}
          </div>
        </div>
      </Card>

      <Card title={<span className="flex items-center gap-2"><Sparkles className="h-5 w-5 text-electric-500" />Real top speed · the customer&apos;s own tests</span>}
        subtitle="Tests the customer ran on their phone or computer from their portal. New ones appear here within seconds."
        action={canMessage && <Button size="sm" variant="outline" loading={asking} onClick={askCustomer} data-testid="ask-test"><Send className="h-4 w-4" />Ask them to test</Button>}>
        {tests.length === 0 ? (
          <p className="text-sm text-slate-500" data-testid="device-tests-empty">No tests from the customer yet.{canMessage ? " Press \"Ask them to test\" to send them an SMS with the link." : " Ask them to open their portal and press GO on the speed test."}</p>
        ) : (
          <div className="space-y-2" data-testid="device-tests">
            {tests.map((t) => {
              const tone = t.percent_of_plan == null ? "bg-slate-400" : t.percent_of_plan >= 85 ? "bg-emerald-500" : t.percent_of_plan >= 50 ? "bg-amber-500" : "bg-red-500";
              return (
                <div key={t.id} className={`flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl px-3 py-2.5 ring-1 transition ${fresh?.id === t.id ? "bg-cyan-50 ring-cyan-300 dark:bg-cyan-500/10" : "ring-slate-200 dark:ring-white/10"}`}>
                  <span className="flex w-28 items-center gap-1.5 text-xs text-slate-500">
                    {t.connection_type === "ethernet" ? <Laptop className="h-3.5 w-3.5" /> : <Wifi className="h-3.5 w-3.5" />}{ago(t.created_at)}
                  </span>
                  <span className="flex items-center gap-1 font-semibold tabular-nums"><ArrowDown className="h-3.5 w-3.5 text-cyan-500" />{t.download_mbps.toFixed(1)}</span>
                  <span className="flex items-center gap-1 tabular-nums text-slate-600 dark:text-slate-300"><ArrowUp className="h-3.5 w-3.5 text-purple-500" />{t.upload_mbps.toFixed(1)}</span>
                  <span className="tabular-nums text-slate-500">{Math.round(t.latency_ms)} ms</span>
                  {t.percent_of_plan != null && (
                    <span className="ml-auto flex min-w-[8rem] items-center gap-2 text-xs text-slate-500">
                      <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-200 dark:bg-white/10"><span className={`block h-full rounded-full ${tone}`} style={{ width: `${Math.min(100, t.percent_of_plan)}%` }} /></span>
                      {t.percent_of_plan}%
                    </span>
                  )}
                </div>
              );
            })}
            {best && best.percent_of_plan != null && <p className="pt-1 text-xs text-slate-500">Best recent result: {best.download_mbps.toFixed(1)} Mbps ({best.percent_of_plan}% of the plan).</p>}
          </div>
        )}
      </Card>
    </div>
  );
}
