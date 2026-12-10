import { Fragment, createElement, useSyncExternalStore } from "react";

export const kes = (v: any) => (v === null || v === undefined || v === "" ? "—" : `KES ${Number(v).toLocaleString("en-KE", { maximumFractionDigits: 2 })}`);
/** The one "hide amounts" switch (see lib/hideMoney). money() is for earnings and money records; kes() is for
 *  prices people choose from (plans in a form, the Wi-Fi page), which always stay visible.
 *  money() gives a tiny self-updating element, so switching the eye changes the figures in place — the page is
 *  never reloaded or rebuilt. moneyText() is the plain-text form for toasts and window titles. */
const listeners = new Set<() => void>();
export const moneyState = {
  hidden: false,
  set(h: boolean) { if (h !== this.hidden) { this.hidden = h; listeners.forEach((l) => l()); } },
  subscribe(l: () => void) { listeners.add(l); return () => { listeners.delete(l); }; },
};
export const moneyText = (v: any) => (v === null || v === undefined || v === "" ? "—" : moneyState.hidden ? "KES ••••" : kes(v));
export function MoneyText({ v }: { v: any }) {
  useSyncExternalStore(moneyState.subscribe.bind(moneyState), () => moneyState.hidden, () => false);
  return createElement(Fragment, null, moneyText(v));
}
export const money = (v: any) => createElement(MoneyText, { v });
export const num = (v: any, d = 0) => (v === null || v === undefined ? "—" : Number(v).toLocaleString("en-KE", { maximumFractionDigits: d }));
export const dt = (v: any) => (v ? new Date(v).toLocaleString("en-KE", { dateStyle: "medium", timeStyle: "short" }) : "—");
export const date = (v: any) => (v ? new Date(v).toLocaleDateString("en-KE", { dateStyle: "medium" }) : "—");
export const mbps = (bps: any) => (bps ? `${(Number(bps) / 1e6).toFixed(1)} Mbps` : "—");
export const title = (s: string) => (s || "").replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
export function remaining(seconds: number) {
  if (!seconds || seconds <= 0) return "Expired";
  const d = Math.floor(seconds / 86400), h = Math.floor((seconds % 86400) / 3600), m = Math.floor((seconds % 3600) / 60);
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`;
}
export function normalizePhone(p: string) {
  const d = p.replace(/\D/g, "");
  if (d.startsWith("0") && d.length === 10) return "254" + d.slice(1);
  if (d.length === 9) return "254" + d;
  return d;
}
export const validKePhone = (p: string) => /^254(7|1)\d{8}$/.test(normalizePhone(p));
