"use client";
/**
 * Appearance: light / dark / system mode + colour themes.
 * Themes are CSS-variable palettes defined in globals.css ([data-theme="…"]); Tailwind's navy/electric/charcoal
 * colours read those variables, so every page re-colours instantly without a reload.
 * The choice is stored in localStorage and applied before first paint by the script in app/layout.tsx.
 */
import { useCallback, useEffect, useState } from "react";

export type Mode = "light" | "dark" | "system";
export const THEMES = [
  { id: "netpilot", label: "NetPilot Blue", accent: "#1e7bff", base: "#0b1f4d" },
  { id: "savanna", label: "Savanna Green", accent: "#059669", base: "#134530" },
  { id: "sunset", label: "Maasai Sunset", accent: "#ea580c", base: "#431b15" },
  { id: "violet", label: "Jacaranda", accent: "#7c3aed", base: "#251246" },
  { id: "ocean", label: "Indian Ocean", accent: "#0d9488", base: "#123e46" },
  { id: "rose", label: "Rose", accent: "#e11d48", base: "#401825" },
] as const;
export type ThemeId = (typeof THEMES)[number]["id"];

const MODE_KEY = "netpilot.theme"; // kept from the earlier light/dark toggle so existing choices survive
const PALETTE_KEY = "netpilot.palette";
const EVENT = "netpilot:appearance";

/** Inline script for <head>: applies the stored appearance before React hydrates (no flash). */
export const appearanceScript = `try{var d=document.documentElement,m=localStorage.getItem('${MODE_KEY}')||'system',p=localStorage.getItem('${PALETTE_KEY}')||'netpilot';if(m==='dark'||(m==='system'&&matchMedia('(prefers-color-scheme: dark)').matches))d.classList.add('dark');d.setAttribute('data-theme',p)}catch(e){}`;

function read(): { mode: Mode; theme: ThemeId } {
  try {
    const m = localStorage.getItem(MODE_KEY) as Mode | null;
    const t = localStorage.getItem(PALETTE_KEY) as ThemeId | null;
    return { mode: m === "light" || m === "dark" ? m : "system", theme: THEMES.some((x) => x.id === t) ? (t as ThemeId) : "netpilot" };
  } catch { return { mode: "system", theme: "netpilot" }; }
}

function apply(mode: Mode, theme: ThemeId) {
  const d = document.documentElement;
  const dark = mode === "dark" || (mode === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
  d.classList.toggle("dark", dark);
  d.setAttribute("data-theme", theme);
  const meta = document.querySelector('meta[name="theme-color"]');
  const t = THEMES.find((x) => x.id === theme)!;
  if (meta) meta.setAttribute("content", t.base);
}

export function useAppearance() {
  const [state, setState] = useState<{ mode: Mode; theme: ThemeId; dark: boolean }>({ mode: "system", theme: "netpilot", dark: false });
  const sync = useCallback(() => { const r = read(); setState({ ...r, dark: document.documentElement.classList.contains("dark") }); }, []);
  useEffect(() => {
    sync();
    const mq = matchMedia("(prefers-color-scheme: dark)");
    const onSystem = () => { const r = read(); if (r.mode === "system") { apply(r.mode, r.theme); sync(); } };
    mq.addEventListener("change", onSystem);
    window.addEventListener(EVENT, sync);
    window.addEventListener("storage", (e) => { if (e.key === MODE_KEY || e.key === PALETTE_KEY) { const r = read(); apply(r.mode, r.theme); sync(); } });
    return () => { mq.removeEventListener("change", onSystem); window.removeEventListener(EVENT, sync); };
  }, [sync]);
  const set = (next: { mode?: Mode; theme?: ThemeId }) => {
    const cur = read();
    const mode = next.mode ?? cur.mode, theme = next.theme ?? cur.theme;
    try { localStorage.setItem(MODE_KEY, mode); localStorage.setItem(PALETTE_KEY, theme); } catch { /* private mode */ }
    apply(mode, theme);
    window.dispatchEvent(new Event(EVENT));
  };
  return { ...state, setMode: (mode: Mode) => set({ mode }), setTheme: (theme: ThemeId) => set({ theme }), toggleDark: () => set({ mode: state.dark ? "light" : "dark" }) };
}
