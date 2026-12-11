"use client";
/**
 * Look & layout: card theme, page canvas, corners, depth, spacing and text size.
 * Each choice is a data-attribute on <html> (data-cards, data-canvas …); globals.css turns them into CSS variables
 * that every card, stat tile and page background reads — so the whole system restyles instantly, without a reload.
 * Saved in this browser (applied before first paint) and on the person's account (follows them to other devices).
 */
import { useCallback, useEffect, useState } from "react";

export type LayoutSettings = {
  cards: string; canvas: string; radius: string; depth: string; density: string; text: string; auto_canvas: boolean;
};
export const DEFAULT_LAYOUT: LayoutSettings = { cards: "nordic", canvas: "clean", radius: "smooth", depth: "soft", density: "comfortable", text: "normal", auto_canvas: true };

export const CARD_THEMES = [
  { id: "nordic", label: "Nordic Minimal", note: "Clean white cards with crisp coloured accent bars", swatch: ["#ffffff", "#e2e8f0", "#059669", "#2563eb"], canvas: "clean" },
  { id: "classic", label: "NetPilot Classic", note: "Bold, vibrant multi-colour tiles", swatch: ["#16a34a", "#2563eb", "#0891b2", "#d97706"], canvas: "clean" },
  { id: "pearl", label: "Pearl Neumorphism", note: "Soft raised pearl-white tiles you almost want to press", swatch: ["#eef2f7", "#ffffff", "#10b981", "#3b82f6"], canvas: "pearl" },
  { id: "ocean", label: "Indian Ocean", note: "Deep marine, lagoon teal, aqua and sky-blue gradients", swatch: ["#0e7490", "#0891b2", "#0d9488", "#0284c7"], canvas: "ocean" },
  { id: "warm", label: "Maasai Sunset", note: "Coral, mango gold, tangerine and rose gradients", swatch: ["#f97316", "#f43f5e", "#f59e0b", "#ec4899"], canvas: "cream" },
  { id: "emerald", label: "Savanna Emerald", note: "Rich pine, emerald, jade and moss greens", swatch: ["#047857", "#15803d", "#0f766e", "#65a30d"], canvas: "forest" },
  { id: "midnight", label: "Midnight Glass", note: "Sleek obsidian tiles with frosted edges", swatch: ["#0f172a", "#1e293b", "#38bdf8", "#34d399"], canvas: "midnight" },
  { id: "velvet", label: "Royal Velvet", note: "Indigo, violet, amethyst and plum", swatch: ["#4338ca", "#7c3aed", "#9333ea", "#be185d"], canvas: "clean" },
  { id: "pastel", label: "Soft Pastel Cloud", note: "Airy tinted pastels, easy on the eyes", swatch: ["#d1fae5", "#dbeafe", "#ede9fe", "#fef3c7"], canvas: "clean" },
  { id: "neon", label: "Cyber Neon", note: "Dark carbon lit with electric cyan, emerald and magenta", swatch: ["#09090b", "#06b6d4", "#22c55e", "#e879f9"], canvas: "midnight" },
] as const;

export const CANVASES = [
  { id: "clean", label: "Clean Light", note: "Crisp standard workspace", bg: "#f8fafc" },
  { id: "pearl", label: "Neumorphic Pearl", note: "Soft matte surface for raised tiles", bg: "#eef2f7" },
  { id: "ocean", label: "Ocean Mist", note: "Calm sky-to-cyan tint", bg: "linear-gradient(160deg,#f0f9ff,#ecfeff)" },
  { id: "cream", label: "Warm Cream", note: "Sunlit amber and sandstone", bg: "linear-gradient(160deg,#fffbeb,#fff7ed)" },
  { id: "forest", label: "Forest Mist", note: "Fresh botanical sage green", bg: "linear-gradient(160deg,#f0fdf4,#ecfdf5)" },
  { id: "aurora", label: "Aurora", note: "Gentle blue-violet glow in the corners", bg: "radial-gradient(at 0% 0%,#dbeafe,transparent 50%),radial-gradient(at 100% 0%,#ede9fe,transparent 45%),#f8fafc" },
  { id: "midnight", label: "Midnight Slate", note: "Deep dark canvas (turns on dark mode)", bg: "#0b1220" },
] as const;

export const SHAPE = {
  radius: [{ id: "standard", label: "Standard" }, { id: "smooth", label: "Smooth" }, { id: "soft", label: "Extra soft" }],
  depth: [{ id: "flat", label: "Flat" }, { id: "soft", label: "Soft" }, { id: "elevated", label: "Elevated 3D" }],
  density: [{ id: "compact", label: "Compact" }, { id: "comfortable", label: "Comfortable" }, { id: "spacious", label: "Spacious" }],
  text: [{ id: "normal", label: "Normal" }, { id: "large", label: "Larger" }],
} as const;

const KEY = "netpilot.layout";
const EVENT = "netpilot:layout";
const ATTRS: (keyof LayoutSettings)[] = ["cards", "canvas", "radius", "depth", "density", "text"];

export function readLayout(): LayoutSettings {
  try { return { ...DEFAULT_LAYOUT, ...JSON.parse(localStorage.getItem(KEY) || "{}") }; } catch { return DEFAULT_LAYOUT; }
}

/** Data attributes for a settings object — used on <html> and on the live preview box. */
export function layoutAttrs(s: LayoutSettings): Record<string, string> {
  return Object.fromEntries(ATTRS.map((k) => [`data-${k}`, String(s[k])]));
}

export function applyLayout(s: LayoutSettings, el: HTMLElement = document.documentElement) {
  for (const [k, v] of Object.entries(layoutAttrs(s))) el.setAttribute(k, v);
}

/** Save in this browser and apply now. (The caller also stores it on the account.) */
export function saveLayout(s: LayoutSettings) {
  try { localStorage.setItem(KEY, JSON.stringify(s)); } catch { /* private mode */ }
  applyLayout(s);
  window.dispatchEvent(new Event(EVENT));
}

/** Adopt the look saved on the account (another device) if this browser has none or a different one. */
export function adoptAccountLayout(server: Partial<LayoutSettings> | null | undefined) {
  if (!server || !Object.keys(server).length) return;
  const merged = { ...DEFAULT_LAYOUT, ...server };
  if (JSON.stringify(merged) !== JSON.stringify(readLayout())) saveLayout(merged);
}

export function useLayout() {
  const [s, setS] = useState<LayoutSettings>(DEFAULT_LAYOUT);
  const sync = useCallback(() => setS(readLayout()), []);
  useEffect(() => {
    sync();
    window.addEventListener(EVENT, sync);
    const st = (e: StorageEvent) => { if (e.key === KEY) { applyLayout(readLayout()); sync(); } };
    window.addEventListener("storage", st);
    return () => { window.removeEventListener(EVENT, sync); window.removeEventListener("storage", st); };
  }, [sync]);
  return s;
}
