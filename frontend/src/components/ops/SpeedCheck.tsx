"use client";
/** Check a customer's speed from the router: live gauges against their plan, the router's speed limit, line quality
 *  and a plain-language verdict. Routers reached directly update every 3 s; routers behind Starlink about once a minute. */
import { useEffect, useRef, useState } from "react";
import { Activity, AlertTriangle, ArrowDown, ArrowUp, CheckCircle2, Gauge as GaugeIcon, Info, Pause, Play, Radio, Router as RouterIcon, XCircle } from "lucide-react";
import { Area, AreaChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Alert, Button, DemoBadge } from "@/components/ui";
import { api } from "@/lib/api";

type Reading = any;
const LIVE_SECONDS = 60;

function polar(cx: number, cy: number, r: number, deg: number) {
  const a = ((deg - 90) * Math.PI) / 180;
  return [cx + r * Math.cos(a), cy + r * Math.sin(a)];
}
function arcPath(cx: number, cy: number, r: number, from: number, to: number) {
  const [x1, y1] = polar(cx, cy, r, from); const [x2, y2] = polar(cx, cy, r, to);
  return `M ${x1} ${y1} A ${r} ${r} 0 ${to - from > 180 ? 1 : 0} 1 ${x2} ${y2}`;
}

/** Ring gauge: full sweep = the plan's speed. */
function Ring({ label, value, plan, color, icon }: { label: string; value: number | null; plan: number; color: string; icon: React.ReactNode }) {
  const frac = value == null || !plan ? 0 : Math.min(1, value / plan);
  const start = -130, sweep = 260;
  return (
    <div className="relative flex flex-col items-center" data-testid={`ring-${label.toLowerCase()}`}>
      <svg viewBox="0 0 200 170" className="w-full max-w-[220px]" role="img" aria-label={`${label} ${value ?? 0} Mbps of ${plan} Mbps plan`}>
        <defs><linearGradient id={`g-${label}`} x1="0" x2="1"><stop offset="0%" stopColor={color} stopOpacity=".55" /><stop offset="100%" stopColor={color} /></linearGradient></defs>
        <path d={arcPath(100, 100, 78, start, start + sweep)} fill="none" stroke="currentColor" className="text-slate-200 dark:text-white/10" strokeWidth="14" strokeLinecap="round" />
        {frac > 0.005 && <path d={arcPath(100, 100, 78, start, start + sweep * frac)} fill="none" stroke={`url(#g-${label})`} strokeWidth="14" strokeLinecap="round"
          style={{ transition: "all .8s cubic-bezier(.2,.8,.2,1)", filter: `drop-shadow(0 0 6px ${color}66)` }} />}
      </svg>
      <div className="pointer-events-none absolute inset-x-0 top-[34%] text-center">
        <div className="flex items-center justify-center gap-1 text-xs font-medium uppercase tracking-wide text-slate-500">{icon}{label}</div>
        <div className="text-3xl font-bold tabular-nums sm:text-4xl">{value == null ? "—" : value < 10 ? value.toFixed(1) : Math.round(value)}</div>
        <div className="text-[11px] text-slate-500 sm:text-xs">Mbps · plan {plan || "—"}</div>
      </div>
    </div>
  );
}

function Tile({ icon, title, value, hint, tone }: { icon: React.ReactNode; title: string; value: React.ReactNode; hint?: React.ReactNode; tone?: "ok" | "warn" | "bad" | "muted" }) {
  const ring = tone === "ok" ? "ring-emerald-500/30 bg-emerald-500/5" : tone === "warn" ? "ring-amber-500/30 bg-amber-500/5" : tone === "bad" ? "ring-red-500/30 bg-red-500/5" : "ring-slate-200 dark:ring-white/10";
  return (
    <div className={`rounded-2xl p-4 ring-1 ${ring}`}>
      <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-slate-500">{icon}{title}</div>
      <div className="mt-1 text-lg font-semibold">{value}</div>
      {hint && <div className="mt-0.5 text-xs text-slate-500">{hint}</div>}
    </div>
  );
}

const VERDICT = {
  ok: { icon: CheckCircle2, cls: "text-emerald-600" }, info: { icon: Info, cls: "text-electric-600" },
  warning: { icon: AlertTriangle, cls: "text-amber-600" }, error: { icon: XCircle, cls: "text-red-600" },
} as const;

export function SpeedCheck({ customerId }: { customerId: string | number }) {
  const [r, setR] = useState<Reading>(null);
  const [error, setError] = useState("");
  const [running, setRunning] = useState(false);
  const [left, setLeft] = useState(0);
  const [ran, setRan] = useState(false);
  const [pts, setPts] = useState<{ t: string; download: number; upload: number }[]>([]);
  const ticks = useRef(0);

  const read = async (withPing: boolean) => {
    try {
      const d = await api(`/network/speed-check/?customer=${customerId}&ping=${withPing ? 1 : 0}`);
      setR((old: Reading) => (withPing || !old ? d : { ...d, line: old.line, verdict: d.verdict.length ? d.verdict : old.verdict }));
      setError("");
      if (d.live && d.live.download_mbps != null) {
        setPts((x) => [...x.slice(-29), { t: new Date().toLocaleTimeString().slice(0, 8), download: d.live.download_mbps, upload: d.live.upload_mbps }]);
      }
      return d;
    } catch (e: any) { setError(e.message); setRunning(false); return null; }
  };

  useEffect(() => { read(true); /* first look as soon as the panel opens */ }, [customerId]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!running) return;
    const agent = r?.router?.mode === "agent";
    const every = agent ? 15000 : 3000;
    const total = agent ? 180 : LIVE_SECONDS;
    setLeft(total);
    ticks.current = 0;
    const started = Date.now();
    const t = setInterval(async () => {
      ticks.current += 1;
      const remaining = Math.max(0, total - Math.round((Date.now() - started) / 1000));
      setLeft(remaining);
      await read(ticks.current % 5 === 0);
      if (remaining <= 0) setRunning(false);
    }, every);
    return () => clearInterval(t);
  }, [running]); // eslint-disable-line react-hooks/exhaustive-deps

  if (error && !r) return <Alert tone="error">{error}</Alert>;
  if (!r) return <div className="h-64 animate-pulse rounded-2xl bg-slate-100 dark:bg-white/5" />;
  if (r.problem) return <Alert tone="info">{r.problem}</Alert>;

  const plan = r.plan || {}, live = r.live || {}, limit = r.limit || {}, line = r.line || {}, s = r.session || {};
  const planDown = r.plan?.fair_usage_slowed && limit.download_mbps ? limit.download_mbps : plan.download_mbps;
  const planUp = r.plan?.fair_usage_slowed && limit.upload_mbps ? limit.upload_mbps : plan.upload_mbps;
  const agent = r.router?.mode === "agent";
  const lineTone = line.loss_percent == null ? "muted" : line.loss_percent >= 20 ? "bad" : (line.avg_ms ?? 0) > 50 ? "warn" : "ok";
  const lineWord = line.loss_percent == null ? "" : line.loss_percent >= 20 ? "Poor" : (line.avg_ms ?? 0) > 50 ? "Fair" : (line.avg_ms ?? 0) > 20 ? "Good" : "Excellent";

  return (
    <div className="space-y-4" data-testid="speed-check">
      <div className="overflow-hidden rounded-3xl bg-gradient-to-br from-navy-900 via-navy-800 to-electric-700 p-5 text-white shadow-xl">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2 text-sm text-white/70"><GaugeIcon className="h-4 w-4" />Speed check · measured on your router</div>
            <div className="mt-0.5 flex flex-wrap items-center gap-2 text-lg font-semibold">
              <RouterIcon className="h-5 w-5" />{r.router?.name}
              <span className="inline-flex items-center gap-1.5 rounded-full bg-white/15 px-2.5 py-0.5 text-xs font-medium">
                <span className={`h-2 w-2 rounded-full ${running ? "animate-pulse bg-emerald-400" : "bg-white/50"}`} />
                {agent ? "Via site agent · about every minute" : running ? "Live" : "Ready"}
              </span>
              {r.simulated && <DemoBadge label="Simulated" />}
            </div>
          </div>
          <Button onClick={() => { setRan(true); setRunning(!running); }} className="!bg-white !text-navy-900 hover:!bg-white/90" data-testid="speed-start">
            {running ? <><Pause className="h-4 w-4" />Stop{left ? ` · ${left}s` : ""}</> : <><Play className="h-4 w-4" />{ran ? "Run again" : "Start live check"}</>}
          </Button>
        </div>
        <div className="mt-4 grid grid-cols-2 gap-2 rounded-2xl bg-white/95 p-3 text-slate-900 dark:bg-navy-950/80 dark:text-white">
          <Ring label="Download" value={live.pending ? null : live.download_mbps ?? null} plan={planDown} color="#1E7BFF" icon={<ArrowDown className="h-3.5 w-3.5" />} />
          <Ring label="Upload" value={live.pending ? null : live.upload_mbps ?? null} plan={planUp} color="#10B981" icon={<ArrowUp className="h-3.5 w-3.5" />} />
        </div>
        {live.pending && <p className="mt-2 text-sm text-white/80">Asked the site agent for this customer&apos;s speed. It arrives within a minute; the check keeps asking.</p>}
        {live.error && <p className="mt-2 text-sm text-amber-200">{live.error}</p>}
        {live.note && <p className="mt-2 text-sm text-white/80">{live.note}</p>}
      </div>

      {pts.length > 1 && (
        <div className="rounded-2xl p-4 ring-1 ring-slate-200 dark:ring-white/10" data-testid="speed-history">
          <div className="mb-2 flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-slate-500"><Activity className="h-4 w-4" />Last {pts.length} readings</div>
          <ResponsiveContainer width="100%" height={140}>
            <AreaChart data={pts} margin={{ left: 0, right: 4, top: 4 }}>
              <defs>
                <linearGradient id="sc-d" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#1E7BFF" stopOpacity=".35" /><stop offset="100%" stopColor="#1E7BFF" stopOpacity="0" /></linearGradient>
                <linearGradient id="sc-u" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#10B981" stopOpacity=".3" /><stop offset="100%" stopColor="#10B981" stopOpacity="0" /></linearGradient>
              </defs>
              <XAxis dataKey="t" hide /><YAxis width={34} tick={{ fontSize: 11, fill: "var(--chart-axis)" }} axisLine={false} tickLine={false} domain={[0, Math.max(planDown || 0, 1)]} />
              <Tooltip formatter={(v: any, n: any) => [`${v} Mbps`, n === "download" ? "Download" : "Upload"]} />
              <Area type="monotone" dataKey="download" stroke="#1E7BFF" strokeWidth={2} fill="url(#sc-d)" isAnimationActive={false} />
              <Area type="monotone" dataKey="upload" stroke="#10B981" strokeWidth={2} fill="url(#sc-u)" isAnimationActive={false} />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      )}

      <div className="grid gap-3 sm:grid-cols-3">
        <Tile icon={<GaugeIcon className="h-4 w-4" />} title="Speed limit on router"
          value={limit.download_mbps != null ? `${limit.download_mbps} / ${limit.upload_mbps ?? "—"} Mbps` : "—"}
          hint={limit.matches_plan === true ? "✓ Matches the plan" : limit.matches_plan === false ? `✕ Plan is ${plan.download_mbps} / ${plan.upload_mbps} Mbps` : limit.source === "saved" ? "Expected (router not read yet)" : undefined}
          tone={limit.matches_plan === true ? "ok" : limit.matches_plan === false ? "bad" : "muted"} />
        <Tile icon={<Radio className="h-4 w-4" />} title="Line quality"
          value={line.pending ? "Testing…" : line.avg_ms != null ? <span>{lineWord} <span className="text-sm font-normal text-slate-500">{line.avg_ms} ms · {line.loss_percent}% loss</span></span> : "—"}
          hint={line.skipped || line.error || (line.pending ? "The site agent pings the customer's router within a minute." : line.address ? `Ping from the router to ${line.address}` : undefined)} tone={line.pending ? "muted" : lineTone as any} />
        <Tile icon={<Activity className="h-4 w-4" />} title="Connection"
          value={s.error ? "Router unreachable" : s.online ? <span className="flex items-center gap-2"><span className="h-2 w-2 rounded-full bg-emerald-500" />Online</span> : <span className="flex items-center gap-2"><span className="h-2 w-2 rounded-full bg-slate-400" />Offline</span>}
          hint={s.online ? [s.uptime && `up ${s.uptime}`, s.address].filter(Boolean).join(" · ") : `${plan.name} · ${String(plan.status || "").replace("_", " ")}`} tone={s.online ? "ok" : "warn"} />
      </div>

      {r.verdict?.length > 0 && (
        <div className="space-y-2 rounded-2xl p-4 ring-1 ring-slate-200 dark:ring-white/10" data-testid="speed-verdict">
          {r.verdict.map((v: any, i: number) => { const V = VERDICT[v.tone as keyof typeof VERDICT] || VERDICT.info; return <div key={i} className="flex items-start gap-2 text-sm"><V.icon className={`mt-0.5 h-4 w-4 shrink-0 ${V.cls}`} /><span>{v.text}</span></div>; })}
        </div>
      )}
      <p className="text-xs text-slate-500">Shows what the customer is using right now, measured on your router, so their Wi-Fi and phone don&apos;t affect it. To see the most they can reach, ask them to start a big download or run the speed test in their portal while the live check runs.</p>
    </div>
  );
}
