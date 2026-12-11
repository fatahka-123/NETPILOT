"use client";
import clsx from "clsx";
import { Check, Monitor, Moon, Palette, Sun } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { THEMES, useAppearance, type Mode } from "@/lib/theme";

const MODES: { value: Mode; label: string; icon: any }[] = [
  { value: "light", label: "Light", icon: Sun }, { value: "dark", label: "Dark", icon: Moon }, { value: "system", label: "System", icon: Monitor },
];

/** Full appearance picker (mode + colour theme). Used inline on the Account page and inside the header popover. */
export function AppearancePicker() {
  const { mode, theme, setMode, setTheme } = useAppearance();
  return (
    <div className="space-y-4">
      <div>
        <p className="label">Mode</p>
        <div role="radiogroup" aria-label="Colour mode" className="grid grid-cols-3 gap-1 rounded-xl bg-slate-100 p-1 dark:bg-white/5">
          {MODES.map((m) => (
            <button key={m.value} role="radio" aria-checked={mode === m.value} onClick={() => setMode(m.value)} data-mode={m.value}
              className={clsx("flex items-center justify-center gap-1.5 rounded-lg px-2 py-1.5 text-sm font-medium", mode === m.value ? "bg-white text-navy-800 shadow-sm dark:bg-charcoal-800 dark:text-white" : "text-slate-500 hover:text-slate-800 dark:hover:text-slate-200")}>
              <m.icon className="h-4 w-4" />{m.label}
            </button>
          ))}
        </div>
      </div>
      <div>
        <p className="label">Colour theme</p>
        <div role="radiogroup" aria-label="Colour theme" className="grid grid-cols-2 gap-2">
          {THEMES.map((t) => (
            <button key={t.id} role="radio" aria-checked={theme === t.id} onClick={() => setTheme(t.id)} data-theme-option={t.id}
              className={clsx("flex items-center gap-2 rounded-xl border px-2.5 py-2 text-left text-sm", theme === t.id ? "border-electric-500 ring-2 ring-electric-500/20" : "border-slate-200 hover:border-slate-300 dark:border-white/10")}>
              <span className="flex h-6 w-6 shrink-0 overflow-hidden rounded-full ring-1 ring-black/10" aria-hidden>
                <span className="h-full w-1/2" style={{ background: t.base }} /><span className="h-full w-1/2" style={{ background: t.accent }} />
              </span>
              <span className="flex-1 truncate">{t.label}</span>
              {theme === t.id && <Check className="h-4 w-4 text-electric-500" />}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

/** Header button: click toggles light/dark; the palette button opens the full picker. */
export default function ThemeSwitcher({ onDark = false }: { onDark?: boolean }) {
  const { dark, toggleDark } = useAppearance();
  const [open, setOpen] = useState(false);
  const pathname = usePathname();
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", close); document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", esc); };
  }, [open]);
  const btn = clsx("rounded-xl p-2", onDark ? "text-navy-100 hover:bg-white/10 hover:text-white" : "text-slate-500 hover:bg-slate-100 dark:hover:bg-white/5");
  return (
    <div ref={ref} className="relative flex items-center">
      <button onClick={toggleDark} aria-label={dark ? "Switch to light mode" : "Switch to dark mode"} title={dark ? "Light mode" : "Dark mode"} className={btn} data-testid="mode-toggle">
        {dark ? <Sun className="h-5 w-5" /> : <Moon className="h-5 w-5" />}
      </button>
      <button onClick={() => setOpen(!open)} aria-label="Appearance and colour themes" aria-expanded={open} title="Themes" className={btn} data-testid="theme-menu">
        <Palette className="h-5 w-5" />
      </button>
      {open && (
        <div role="dialog" aria-label="Appearance" className="absolute right-0 top-11 z-50 w-80 rounded-2xl border border-slate-200 bg-white p-4 text-slate-800 shadow-xl dark:border-white/10 dark:bg-charcoal-800 dark:text-slate-200">
          <AppearancePicker />
          {pathname?.startsWith("/admin") && (
            <Link href="/admin/ops/layout-settings" onClick={() => setOpen(false)} data-testid="more-layout"
              className="mt-4 block rounded-xl bg-electric-50 px-3 py-2 text-sm font-medium text-electric-700 hover:bg-electric-100 dark:bg-electric-500/10 dark:text-electric-300">
              More: card styles, backgrounds, corners →</Link>)}
        </div>
      )}
    </div>
  );
}
