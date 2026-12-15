"use client";
/**
 * NetPilot Speed Test — our own Ookla-style test: GO button, live speed gauge, ping, jitter, download and upload.
 * Customers' and staff results are saved automatically and compared with the customer's plan.
 */
import { ArrowDown, ArrowUp, Gauge as GaugeIcon, RotateCcw, Server, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { get, post } from "@/lib/api";
import { cloudflareCity, cloudflareTarget, netpilotTarget, runSpeedTest, SpeedTestError, type Phase, type SpeedResult } from "@/lib/speedtest";
import { Alert, Button, Card, Field, Input, Select, useToast } from "./ui";

type Mode = "customer" | "staff" | "public";

// Same kind of scale as Ookla: more room for the low speeds most people have.
const MARKS = [0, 5, 10, 25, 50, 100, 250, 500, 1000];
const START = 135; // degrees, clockwise from 3 o'clock
const SWEEP = 270;

function scaleFraction(mbps: number) {
  if (!(mbps > 0)) return 0;
  if (mbps >= MARKS[MARKS.length - 1]) return 1;
  const i = MARKS.findIndex((m) => m > mbps) - 1;
  return (i + (mbps - MARKS[i]) / (MARKS[i + 1] - MARKS[i])) / (MARKS.length - 1);
}

function point(cx: number, cy: number, r: number, deg: number) {
  const a = (deg * Math.PI) / 180;
  return [cx + r * Math.cos(a), cy + r * Math.sin(a)];
}

function arc(cx: number, cy: number, r: number, from: number, to: number) {
  const [x1, y1] = point(cx, cy, r, from);
  const [x2, y2] = point(cx, cy, r, to);
  return `M ${x1} ${y1} A ${r} ${r} 0 ${to - from > 180 ? 1 : 0} 1 ${x2} ${y2}`;
}

export function SpeedGauge({ mbps, phase, onGo, running }: { mbps: number; phase: Phase; onGo: () => void; running: boolean }) {
  const f = scaleFraction(mbps);
  const end = START + SWEEP * Math.max(0.001, f);
  const colour = phase === "upload" ? "#a855f7" : "#06b6d4";
  const [nx, ny] = point(150, 150, 106, START + SWEEP * f);
  const [bx, by] = point(150, 150, 66, START + SWEEP * f);
  return (
    <div className="relative mx-auto aspect-square w-full max-w-[320px]">
      <svg viewBox="0 0 300 300" className="h-full w-full" role="img" aria-label={running ? `${mbps.toFixed(1)} megabits per second` : "Speed gauge"}>
        <path d={arc(150, 150, 120, START, START + SWEEP)} fill="none" stroke="currentColor" strokeWidth="18" strokeLinecap="round" className="text-slate-200 dark:text-white/10" />
        {running && (phase === "download" || phase === "upload") && (
          <path d={arc(150, 150, 120, START, end)} fill="none" stroke={colour} strokeWidth="18" strokeLinecap="round" style={{ transition: "all 0.2s linear" }} />
        )}
        {MARKS.map((m, i) => {
          const [x, y] = point(150, 150, 92, START + (SWEEP * i) / (MARKS.length - 1));
          return <text key={m} x={x} y={y} textAnchor="middle" dominantBaseline="middle" className="fill-slate-400 text-[11px]">{m}</text>;
        })}
        {running && (phase === "download" || phase === "upload") && (
          <line x1={bx} y1={by} x2={nx} y2={ny} stroke={colour} strokeWidth="4" strokeLinecap="round" style={{ transition: "all 0.2s linear" }} />
        )}
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        {running ? (
          <div className="mt-24 text-center">
            {phase === "ping" ? (
              <p className="text-lg font-semibold text-slate-500">Measuring ping…</p>
            ) : (
              <>
                <p className="text-4xl font-bold tabular-nums">{mbps < 10 ? mbps.toFixed(2) : mbps.toFixed(1)}</p>
                <p className="flex items-center justify-center gap-1 text-sm text-slate-500">
                  {phase === "upload" ? <ArrowUp className="h-4 w-4 text-purple-500" /> : <ArrowDown className="h-4 w-4 text-cyan-500" />}Mbps
                </p>
              </>
            )}
          </div>
        ) : (
          <button type="button" onClick={onGo} data-testid="speedtest-go"
            className="h-32 w-32 rounded-full border-4 border-cyan-400 bg-white text-3xl font-bold tracking-wider text-cyan-600 shadow-[0_0_30px_rgba(6,182,212,0.35)] transition hover:scale-105 hover:bg-cyan-50 focus:outline-none focus-visible:ring-4 focus-visible:ring-cyan-300 dark:bg-slate-900 dark:text-cyan-300 dark:hover:bg-slate-800">
            {phase === "done" ? <RotateCcw className="mx-auto h-10 w-10" aria-label="Test again" /> : "GO"}
          </button>
        )}
      </div>
    </div>
  );
}

export function Stat({ label, value, unit, active, icon }: { label: string; value?: number; unit: string; active: boolean; icon?: React.ReactNode }) {
  return (
    <div className={`rounded-xl p-3 text-center transition ${active ? "bg-cyan-50 ring-2 ring-cyan-300 dark:bg-cyan-500/10" : "bg-slate-50 dark:bg-white/5"}`}>
      <p className="flex items-center justify-center gap-1 text-xs font-medium uppercase tracking-wide text-slate-500">{icon}{label}</p>
      <p className="mt-1 text-2xl font-bold tabular-nums">{value == null ? "—" : value < 10 && unit === "Mbps" ? value.toFixed(2) : unit === "Mbps" ? value.toFixed(1) : Math.round(value)}</p>
      <p className="text-xs text-slate-500">{unit}</p>
    </div>
  );
}

export default function NetPilotSpeedtest({ mode, onSaved, compact = false }: { mode: Mode; onSaved?: (r: any) => void; compact?: boolean }) {
  const toast = useToast();
  const [cfg, setCfg] = useState<{ provider: string; server_url: string; server_name: string } | null>(null);
  const [serverLabel, setServerLabel] = useState("");
  const [phase, setPhase] = useState<Phase>("idle");
  const [running, setRunning] = useState(false);
  const [mbps, setMbps] = useState(0);
  const [res, setRes] = useState<Partial<SpeedResult>>({});
  const [conn, setConn] = useState("wifi");
  const [account, setAccount] = useState("");
  const [note, setNote] = useState("");
  const [saved, setSaved] = useState<any>(null);
  const [error, setError] = useState("");
  const ctrl = useRef<AbortController | null>(null);

  useEffect(() => {
    get("/quality/speedtest/config/").then(setCfg).catch(() => setCfg({ provider: "cloudflare", server_url: "", server_name: "NetPilot" }));
    return () => ctrl.current?.abort();
  }, []);

  useEffect(() => {
    if (!cfg) return;
    if (cfg.provider === "cloudflare") {
      setServerLabel("Nearest Cloudflare server");
      cloudflareCity().then((city) => { if (city) setServerLabel(`Cloudflare · ${city}`); });
    } else setServerLabel(cfg.server_name || "NetPilot");
  }, [cfg]);

  const OWN_SITE = "/api/v1/quality/speedtest/";

  const start = async () => {
    ctrl.current?.abort();
    const c = new AbortController();
    ctrl.current = c;
    setRunning(true); setSaved(null); setError(""); setRes({}); setMbps(0);
    try {
      const onP = (p: any) => { setPhase(p.phase); setMbps(p.mbps); setRes(p.partial); };
      let r: SpeedResult;
      if (cfg?.provider === "cloudflare") {
        // The route can change between tests (e.g. Mombasa one minute, Johannesburg the next): name today's server.
        cloudflareCity().then((city) => { if (city) setServerLabel(`Cloudflare · ${city}`); });
        try {
          r = await runSpeedTest(cloudflareTarget(), onP, c.signal);
        } catch (e: any) {
          if (e?.name === "AbortError") throw e;
          // Cloudflare blocked or unreachable on this network: test against NetPilot instead.
          setServerLabel("NetPilot"); setRes({}); setMbps(0);
          r = await runSpeedTest(netpilotTarget(OWN_SITE), onP, c.signal);
        }
      } else {
        r = await runSpeedTest(netpilotTarget(cfg?.provider === "server" && cfg.server_url ? cfg.server_url : OWN_SITE), onP, c.signal);
      }
      setRes(r); setPhase("done"); setRunning(false);
      if (mode !== "public") {
        try {
          const s = await post("/quality/speed-tests/", {
            ...r, connection_type: conn, source: "netpilot", note: note.slice(0, 255),
            ...(mode === "staff" && account.trim() ? { account_number: account.trim() } : {}),
          });
          setSaved(s); onSaved?.(s);
        } catch (x: any) { toast(`Test finished, but saving failed: ${x.message}`, "error"); }
      }
    } catch (e: any) {
      setRunning(false);
      if (e?.name === "AbortError") { setPhase("idle"); return; }
      setPhase("idle");
      setError(e instanceof SpeedTestError ? e.message : "The test was interrupted. Check your connection and try again.");
    }
  };

  const stop = () => { ctrl.current?.abort(); setRunning(false); setPhase("idle"); };
  const pct = saved?.percent_of_plan;

  return (
    <Card title={<span className="flex items-center gap-2"><GaugeIcon className="h-5 w-5 text-electric-500" />NetPilot Speed Test</span>}
      subtitle={mode === "staff" ? "Test the line you're on. At a customer's home, add their account number first so the result is saved on their record."
        : "Press GO. For the truest result, test close to your router (or with a cable) and pause downloads and videos."}>
      <div className={`grid gap-6 ${compact ? "" : "md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]"} items-center`}>
        <div>
          <SpeedGauge mbps={mbps} phase={phase} running={running} onGo={start} />
          <p className="mt-2 flex items-center justify-center gap-1.5 text-xs text-slate-500">
            <Server className="h-3.5 w-3.5" />Server: {serverLabel || "…"}
          </p>
          {running && <div className="mt-3 text-center"><Button size="sm" variant="outline" onClick={stop}><Square className="h-3.5 w-3.5" />Stop</Button></div>}
        </div>

        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3">
            <Stat label="Download" icon={<ArrowDown className="h-3.5 w-3.5 text-cyan-500" />} value={phase === "download" && running ? undefined : res.download_mbps} unit="Mbps" active={running && phase === "download"} />
            <Stat label="Upload" icon={<ArrowUp className="h-3.5 w-3.5 text-purple-500" />} value={phase === "upload" && running ? undefined : res.upload_mbps} unit="Mbps" active={running && phase === "upload"} />
            <Stat label="Ping" value={res.latency_ms} unit="ms" active={running && phase === "ping"} />
            <Stat label="Jitter" value={res.jitter_ms} unit="ms" active={running && phase === "ping"} />
          </div>

          {mode !== "public" && (
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="How is this device connected?">
                <Select value={conn} disabled={running} onChange={(e) => setConn(e.target.value)}
                  options={[{ value: "wifi", label: "Wi-Fi" }, { value: "ethernet", label: "Cable" }, { value: "unknown", label: "Not sure" }]} />
              </Field>
              {mode === "staff" && (
                <Field label="Customer account number (optional)"><Input value={account} disabled={running} onChange={(e) => setAccount(e.target.value)} placeholder="NP26…" /></Field>
              )}
              {mode === "staff" && (
                <Field label="Note (optional)" className="sm:col-span-2"><Input value={note} maxLength={255} disabled={running} onChange={(e) => setNote(e.target.value)} placeholder="e.g. At installation, next to the router" /></Field>
              )}
            </div>
          )}

          {error && <Alert tone="error">{error}</Alert>}
          {phase === "done" && mode === "public" && <Alert tone="info">NetPilot customers: sign in to your portal and test there to save your result and compare it with your plan.</Alert>}
          {saved && (
            <Alert tone={pct == null ? "info" : pct >= 85 ? "success" : pct >= 50 ? "warning" : "error"}>
              {pct != null ? <b>That's {pct}% of the plan's {saved.package_download_mbps} Mbps download. </b> : <b>Result saved. </b>}
              {saved.result_interpretation?.verdict}
              {saved.result_interpretation?.tips?.map((t: string) => <span key={t} className="mt-1 block">{t}</span>)}
              {mode === "customer" && pct != null && pct < 50 && <Button size="sm" className="mt-2" href="/portal/support?topic=slow">Report slow internet</Button>}
            </Alert>
          )}
        </div>
      </div>
    </Card>
  );
}
