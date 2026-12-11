"use client";
/** Look & layout settings: card theme, page canvas, shape/depth/spacing, text size, brand colour and mode —
 *  with a live preview that changes as you click, and Save to apply everywhere (and on your other devices). */
import clsx from "clsx";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Activity, Check, LayoutDashboard, RotateCcw, Router as RouterIcon, Save, Server, TimerOff, TrendingUp, UserCheck, Users, Wallet, Wifi, WifiOff } from "lucide-react";
import { AppearancePicker } from "@/components/ThemeSwitcher";
import { Badge, Button, Card, PageHeader, Stat, useToast } from "@/components/ui";
import { patch } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { CANVASES, CARD_THEMES, DEFAULT_LAYOUT, type LayoutSettings as LS, SHAPE, layoutAttrs, saveLayout, useLayout } from "@/lib/layout";
import { useAppearance } from "@/lib/theme";

const SAMPLE: [string, string, any, "blue" | "green" | "amber" | "red" | "slate"][] = [
  ["Today's earnings", "KES 18,450", Wallet, "green"], ["This month's earnings", "KES 412,900", TrendingUp, "blue"],
  ["Hotspot online", "142", Wifi, "green"], ["PPPoE online", "64", RouterIcon, "blue"], ["Static online", "19", Server, "slate"],
  ["Static offline / expired", "3 / 2", TimerOff, "amber"], ["Total subscribers", "1,284", Users, "slate"], ["Active users", "225", UserCheck, "green"],
  ["Hotspot offline", "38", WifiOff, "red"], ["Hotspot expired", "89", TimerOff, "amber"], ["PPPoE offline", "7", Activity, "red"], ["PPPoE expired", "4", TimerOff, "amber"],
];

function Segment<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: readonly { id: string; label: string }[]; onChange: (v: T) => void }) {
  return (
    <div>
      <p className="label">{label}</p>
      <div role="radiogroup" aria-label={label} className="grid gap-1 rounded-xl bg-slate-100 p-1 dark:bg-white/5" style={{ gridTemplateColumns: `repeat(${options.length}, minmax(0,1fr))` }}>
        {options.map((o) => (
          <button key={o.id} type="button" role="radio" aria-checked={value === o.id} onClick={() => onChange(o.id as T)}
            className={clsx("rounded-lg px-2 py-2 text-sm font-medium transition", value === o.id ? "bg-white text-navy-800 shadow-sm dark:bg-charcoal-800 dark:text-white" : "text-slate-500 hover:text-slate-800 dark:hover:text-white")}>
            {o.label}
          </button>
        ))}
      </div>
    </div>
  );
}

export function LayoutSettings() {
  const saved = useLayout();
  const { user } = useAuth();
  const { setMode, mode } = useAppearance();
  const toast = useToast();
  const [d, setD] = useState<LS>(saved);
  const [busy, setBusy] = useState(false);
  useEffect(() => setD(saved), [saved]);
  const dirty = JSON.stringify(d) !== JSON.stringify(saved);
  const set = (p: Partial<LS>) => setD((x) => ({ ...x, ...p }));
  const pickCards = (id: string) => {
    const t = CARD_THEMES.find((c) => c.id === id)!;
    set(d.auto_canvas ? { cards: id, canvas: t.canvas } : { cards: id });
  };
  const save = async (next: LS = d) => {
    setBusy(true);
    saveLayout(next);
    if (next.canvas === "midnight" && mode !== "dark") setMode("dark");
    if (saved.canvas === "midnight" && next.canvas !== "midnight" && mode === "dark") setMode("light");
    try { if (user) await patch("/accounts/me/", { ui_settings: next }); toast("Look saved — it now applies across NetPilot, on all your devices", "success"); }
    catch { toast("Saved on this device. Couldn't save to your account right now.", "error"); }
    setBusy(false);
  };
  const reset = async () => { setD(DEFAULT_LAYOUT); await save(DEFAULT_LAYOUT); };
  const theme = CARD_THEMES.find((c) => c.id === d.cards)!;
  const canvas = CANVASES.find((c) => c.id === d.canvas)!;

  return (
    <div className="space-y-6">
      <PageHeader title="Look & layout" subtitle="Make NetPilot yours: card style, page background, corners, depth and spacing. Applies to your account only, on every device you sign in on."
        actions={<div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={reset} data-testid="layout-reset"><RotateCcw className="h-4 w-4" />Reset default</Button>
          <Button onClick={() => save()} loading={busy} disabled={!dirty} data-testid="layout-save"><Save className="h-4 w-4" />Save look</Button>
          <Button variant="outline" href="/admin"><LayoutDashboard className="h-4 w-4" />Open dashboard</Button>
        </div>} />

      {/* Live preview — wears the draft choices, the rest of the page keeps the saved ones until you save */}
      <div {...layoutAttrs(d)} className={clsx("np-canvas rounded-2xl border border-slate-200 p-4 sm:p-5 dark:border-white/10", d.canvas === "midnight" && "dark")} data-testid="layout-preview">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <p className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">Live preview</p>
          <p className="text-xs text-slate-500 dark:text-slate-400">Theme: <b>{theme.label}</b> · Canvas: <b>{canvas.label}</b>{dirty && <Badge tone="amber">Not saved yet</Badge>}</p>
        </div>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {SAMPLE.map(([l, v, i, t]) => <Stat key={l} label={l} value={v} icon={i} tone={t} eye={false} />)}
        </div>
        <div className="mt-3 grid gap-3 lg:grid-cols-3">
          <Card title="Routers" subtitle="How ordinary cards look">
            <ul className="space-y-1.5 text-sm">{[["KTG-CORE", "online"], ["MALL-HOTSPOT", "online"], ["SYK-DIST", "offline"]].map(([n, s]) => (
              <li key={n} className="flex justify-between"><span>{n}</span><Badge>{s}</Badge></li>))}</ul>
          </Card>
          <Card title="Best sellers" className="lg:col-span-2">
            <div className="grid grid-cols-3 gap-2 text-center text-sm">{[["1 Hour", "312 sold"], ["Daily", "188 sold"], ["Home 10 Mbps", "74 sold"]].map(([a, b]) => (
              <div key={a} className="rounded-lg bg-slate-50 p-2 dark:bg-white/5"><p className="font-semibold">{a}</p><p className="text-xs text-slate-500">{b}</p></div>))}</div>
          </Card>
        </div>
      </div>

      <Card title="1. Card theme" subtitle="Applies to every stat tile across NetPilot (earnings, online, subscribers, offline & expired)."
        action={<label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={d.auto_canvas} onChange={(e) => set({ auto_canvas: e.target.checked })} />Auto-match recommended page canvas</label>}>
        <div role="radiogroup" aria-label="Card theme" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3" data-testid="card-themes">
          {CARD_THEMES.map((t) => (
            <button key={t.id} type="button" role="radio" aria-checked={d.cards === t.id} onClick={() => pickCards(t.id)} data-card-theme={t.id}
              className={clsx("relative rounded-xl border p-4 text-left transition hover:-translate-y-0.5 hover:shadow-md",
                d.cards === t.id ? "border-electric-500 bg-electric-50/60 ring-2 ring-electric-500/25 dark:bg-electric-500/10" : "border-slate-200 bg-white dark:border-white/10 dark:bg-white/5")}>
              {d.cards === t.id && <span className="absolute right-3 top-3 rounded-full bg-electric-500 p-1 text-white"><Check className="h-3 w-3" /></span>}
              <p className="pr-6 font-semibold">{t.label}{t.id === "nordic" && <span className="ml-1 text-xs font-normal text-slate-500">(default)</span>}</p>
              <p className="mt-0.5 text-xs text-slate-500">{t.note}</p>
              <div className="mt-3 flex gap-1.5">{t.swatch.map((c, i) => <span key={i} className="h-5 w-8 rounded-md ring-1 ring-black/10" style={{ background: c }} />)}</div>
            </button>))}
        </div>
      </Card>

      <Card title="2. Page canvas" subtitle="The background behind every page.">
        <div role="radiogroup" aria-label="Page canvas" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4" data-testid="canvases">
          {CANVASES.map((c) => (
            <button key={c.id} type="button" role="radio" aria-checked={d.canvas === c.id} onClick={() => set({ canvas: c.id })} data-canvas-option={c.id}
              className={clsx("overflow-hidden rounded-xl border text-left transition hover:shadow-md", d.canvas === c.id ? "border-electric-500 ring-2 ring-electric-500/25" : "border-slate-200 dark:border-white/10")}>
              <div className="flex h-14 items-end gap-1 p-2" style={{ background: c.bg }}>
                <span className={clsx("h-6 w-10 rounded", c.id === "midnight" ? "bg-slate-700" : "bg-white shadow-sm")} /><span className={clsx("h-8 w-10 rounded", c.id === "midnight" ? "bg-slate-700" : "bg-white shadow-sm")} />
              </div>
              <div className="flex items-start justify-between gap-2 p-3">
                <div><p className="text-sm font-semibold">{c.label}</p><p className="text-xs text-slate-500">{c.note}</p></div>
                {d.canvas === c.id && <Check className="h-4 w-4 shrink-0 text-electric-500" />}
              </div>
            </button>))}
        </div>
      </Card>

      <Card title="3. Card shape, depth & spacing" subtitle="Fine-tune corners, shadow depth, padding and text size.">
        <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-4">
          <Segment label="Corner roundness" value={d.radius} options={SHAPE.radius} onChange={(v) => set({ radius: v })} />
          <Segment label="Card depth / shadow" value={d.depth} options={SHAPE.depth} onChange={(v) => set({ depth: v })} />
          <Segment label="Padding density" value={d.density} options={SHAPE.density} onChange={(v) => set({ density: v })} />
          <Segment label="Text size" value={d.text} options={SHAPE.text} onChange={(v) => set({ text: v })} />
        </div>
      </Card>

      <Card title="4. Brand colour & light / dark" subtitle="Changes the menu, buttons and links straight away (no need to save).">
        <div className="max-w-xl"><AppearancePicker /></div>
      </Card>

      {dirty && (
        <div className="sticky bottom-4 z-10 flex items-center justify-between gap-3 rounded-2xl border border-electric-200 bg-white/95 p-3 shadow-lg backdrop-blur dark:border-electric-500/30 dark:bg-charcoal-800/95">
          <p className="text-sm">You have unsaved changes. The preview shows how it will look.</p>
          <div className="flex gap-2"><Button variant="outline" size="sm" onClick={() => setD(saved)}>Discard</Button><Button size="sm" onClick={() => save()} loading={busy}><Save className="h-4 w-4" />Save look</Button></div>
        </div>)}
      <p className="text-center text-xs text-slate-500">Tip: the <Link className="link" href="/admin">dashboard</Link>, reports and every portal use these choices once saved.</p>
    </div>
  );
}
