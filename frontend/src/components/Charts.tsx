"use client";
import { EyeOff } from "lucide-react";
import { useHideMoney } from "@/lib/hideMoney";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

const AXIS = { fontSize: 11, fill: "var(--chart-axis)" };
export const CHART_1 = "var(--chart-1)";
export const CHART_2 = "var(--chart-2)";

export function AreaSeries({ data, x, y, height = 240, color = CHART_1, format }: { data: any[]; x: string; y: string | string[]; height?: number; color?: string; format?: (v: any) => string }) {
  const keys = Array.isArray(y) ? y : [y];
  const colors = [color, CHART_2, "#10B981", "#F59E0B"];
  if (!data?.length) return <p className="py-10 text-center text-sm text-slate-500">No data yet.</p>;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={data} margin={{ left: 0, right: 8, top: 8 }}>
        <defs>{keys.map((k, i) => <linearGradient key={k} id={`g-${k}`} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={colors[i]} stopOpacity={0.35} /><stop offset="1" stopColor={colors[i]} stopOpacity={0} /></linearGradient>)}</defs>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--chart-grid)" vertical={false} />
        <XAxis dataKey={x} tick={AXIS} tickLine={false} axisLine={false} minTickGap={24} />
        <YAxis tick={AXIS} tickLine={false} axisLine={false} width={48} tickFormatter={format} />
        <Tooltip formatter={(v: any) => (format ? format(v) : v)} />
        {keys.map((k, i) => <Area key={k} type="monotone" dataKey={k} stroke={colors[i]} fill={`url(#g-${k})`} strokeWidth={2} />)}
      </AreaChart>
    </ResponsiveContainer>
  );
}

export function Bars({ data, x, y, height = 240, color = CHART_1, format }: { data: any[]; x: string; y: string; height?: number; color?: string; format?: (v: any) => string }) {
  if (!data?.length) return <p className="py-10 text-center text-sm text-slate-500">No data yet.</p>;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ left: 0, right: 8, top: 8 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--chart-grid)" vertical={false} />
        <XAxis dataKey={x} tick={AXIS} tickLine={false} axisLine={false} interval={0} angle={data.length > 6 ? -25 : 0} textAnchor={data.length > 6 ? "end" : "middle"} height={data.length > 6 ? 60 : 30} />
        <YAxis tick={AXIS} tickLine={false} axisLine={false} width={56} tickFormatter={format} />
        <Tooltip formatter={(v: any) => (format ? format(v) : v)} />
        <Bar dataKey={y} fill={color} radius={[6, 6, 0, 0]} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function Lines({ data, x, ys, height = 240, format }: { data: any[]; x: string; ys: { key: string; color: string; name?: string }[]; height?: number; format?: (v: any) => string }) {
  if (!data?.length) return <p className="py-10 text-center text-sm text-slate-500">No data yet.</p>;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ left: 0, right: 8, top: 8 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--chart-grid)" vertical={false} />
        <XAxis dataKey={x} tick={AXIS} tickLine={false} axisLine={false} minTickGap={24} />
        <YAxis tick={AXIS} tickLine={false} axisLine={false} width={48} tickFormatter={format} />
        <Tooltip formatter={(v: any) => (format ? format(v) : v)} />
        {ys.map((s) => <Line key={s.key} type="monotone" dataKey={s.key} name={s.name || s.key} stroke={s.color} strokeWidth={2} dot={false} />)}
      </LineChart>
    </ResponsiveContainer>
  );
}

export function Gauge({ value, label, max = 100 }: { value: number | null; label?: string; max?: number }) {
  const v = value ?? 0;
  const pct = Math.min(1, v / max);
  const color = v >= 85 ? "#10B981" : v >= 70 ? CHART_1 : v >= 50 ? "#F59E0B" : "#EF4444";
  const r = 52, c = Math.PI * r;
  return (
    <div className="flex flex-col items-center">
      <svg width="140" height="84" viewBox="0 0 140 84" role="img" aria-label={`${label || "Score"} ${value ?? "unavailable"}`}>
        <path d="M18 76 A52 52 0 0 1 122 76" fill="none" stroke="var(--chart-grid)" strokeWidth="12" strokeLinecap="round" />
        <path d="M18 76 A52 52 0 0 1 122 76" fill="none" stroke={color} strokeWidth="12" strokeLinecap="round" strokeDasharray={`${c * pct} ${c}`} />
        <text x="70" y="70" textAnchor="middle" className="fill-navy-800 dark:fill-white" style={{ fontSize: 26, fontWeight: 800 }}>{value ?? "—"}</text>
      </svg>
      {label && <p className="text-sm font-medium text-slate-500">{label}</p>}
    </div>
  );
}

/** Side-by-side bars for several values per label (e.g. download and upload per day), with a legend. */
export function GroupBars({ data, x, ys, height = 240, format, stacked }: { data: any[]; x: string; ys: { key: string; color: string; name?: string }[]; height?: number; format?: (v: any) => string; stacked?: boolean }) {
  if (!data?.length) return <p className="py-10 text-center text-sm text-slate-500">No data yet.</p>;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ left: 0, right: 8, top: 8 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--chart-grid)" vertical={false} />
        <XAxis dataKey={x} tick={AXIS} tickLine={false} axisLine={false} minTickGap={12} />
        <YAxis tick={AXIS} tickLine={false} axisLine={false} width={56} tickFormatter={format} />
        <Tooltip formatter={(v: any) => (format ? format(v) : v)} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        {ys.map((s, i) => <Bar key={s.key} dataKey={s.key} name={s.name || s.key} fill={s.color} stackId={stacked ? "a" : undefined} radius={stacked && i < ys.length - 1 ? [0, 0, 0, 0] : [4, 4, 0, 0]} />)}
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Wrap a chart of money: while amounts are hidden its bars, axis and tooltips are covered too. */
export function MoneyChart({ children, height = 240 }: { children: React.ReactNode; height?: number }) {
  const { hidden, toggle } = useHideMoney();
  if (!hidden) return <>{children}</>;
  return (
    <div style={{ height }} className="flex flex-col items-center justify-center gap-2 rounded-xl bg-slate-50 text-sm text-slate-500 dark:bg-white/5" data-testid="money-chart-hidden">
      <EyeOff className="h-5 w-5" />Amounts hidden<button type="button" className="link text-xs" onClick={toggle}>Show amounts</button>
    </div>
  );
}
