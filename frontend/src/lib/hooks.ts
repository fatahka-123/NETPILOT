"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, tokens } from "./api";

/** Fired by the portal shell every 15 seconds (when auto-refresh is on and the tab is visible). */
export const REFRESH_EVENT = "netpilot:refresh";

export function useApi<T = any>(path: string | null, deps: any[] = []) {
  const [data, setData] = useState<T | undefined>();
  const [error, setError] = useState<Error | null>(null);
  const [loading, setLoading] = useState(!!path);
  const hasData = useRef(false);
  const load = useCallback(async () => {
    if (!path) return;
    setLoading(true);
    try { setData(await api<T>(path)); hasData.current = true; setError(null); } catch (e: any) { setError(e); }
    setLoading(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, ...deps]);
  // Background refresh: no spinner, and a failed refresh keeps the data already on screen.
  const silent = useCallback(async () => {
    if (!path) return;
    try { setData(await api<T>(path)); hasData.current = true; setError(null); } catch (e: any) { if (!hasData.current) setError(e); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, ...deps]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    const on = () => { silent(); };
    window.addEventListener(REFRESH_EVENT, on);
    return () => window.removeEventListener(REFRESH_EVENT, on);
  }, [silent]);
  return { data, error, loading, reload: load, setData };
}

/** Portal-wide auto-refresh: every `ms` while the tab is visible, and right away when the tab comes back into view.
 *  It pauses as soon as the user types in any form on the page (so nothing they've entered is ever overwritten)
 *  and resumes after they save, leave the page, or click "resume". Users can also switch it off entirely. */
/** A page with changes the user hasn't saved yet (ticked boxes, picked days…) tells the auto-refresh to wait, so a
 *  background refresh never wipes them. Clicks on buttons aren't "typing", so pages say it themselves. */
export const EDITING_EVENT = "netpilot:unsaved-edits";
export function useUnsavedEdits(dirty: boolean) {
  useEffect(() => {
    window.dispatchEvent(new CustomEvent(EDITING_EVENT, { detail: dirty }));
    return () => { if (dirty) window.dispatchEvent(new CustomEvent(EDITING_EVENT, { detail: false })); };
  }, [dirty]);
}

export function useAutoRefresh(ms = 15000, path = "") {
  const [enabled, setEnabled] = useState(true);
  const [editing, setEditing] = useState(false);
  const [last, setLast] = useState(() => Date.now());
  useEffect(() => {
    try { setEnabled(localStorage.getItem("netpilot.autoRefresh") !== "off"); } catch { /* storage blocked */ }
  }, []);
  const toggle = () => setEnabled((v) => {
    try { localStorage.setItem("netpilot.autoRefresh", v ? "off" : "on"); } catch { /* storage blocked */ }
    return !v;
  });
  // Typing in a form marks the page as being edited; saving (submit) or moving to another page clears it.
  useEffect(() => { setEditing(false); }, [path]);
  useEffect(() => {
    const typed = (e: Event) => {
      const el = e.target as HTMLElement | null;
      if (el && (["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName) || el.isContentEditable)
          && !el.closest("[data-no-edit-pause]")) setEditing(true);
    };
    const saved = () => setTimeout(() => setEditing(false), 1500);
    const unsaved = (e: Event) => setEditing(!!(e as CustomEvent).detail);
    document.addEventListener("input", typed, true);
    document.addEventListener("submit", saved, true);
    window.addEventListener(EDITING_EVENT, unsaved);
    return () => { document.removeEventListener("input", typed, true); document.removeEventListener("submit", saved, true); window.removeEventListener(EDITING_EVENT, unsaved); };
  }, []);
  useEffect(() => {
    if (!enabled || editing) return;
    const focused = () => {
      const el = document.activeElement as HTMLElement | null;
      return !!el && (["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName) || el.isContentEditable);
    };
    const fire = () => { window.dispatchEvent(new Event(REFRESH_EVENT)); setLast(Date.now()); };
    const timer = setInterval(() => { if (document.visibilityState === "visible" && !focused()) fire(); }, ms);
    const back = () => { if (document.visibilityState === "visible") fire(); };
    document.addEventListener("visibilitychange", back);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", back); };
  }, [enabled, editing, ms]);
  return { enabled, editing, toggle, resume: () => setEditing(false), last };
}

export function usePoll(fn: () => Promise<boolean | void>, ms: number, active: boolean) {
  const saved = useRef(fn);
  saved.current = fn;
  useEffect(() => {
    if (!active) return;
    let stop = false;
    const tick = async () => {
      if (stop) return;
      const done = await saved.current();
      if (!done && !stop) setTimeout(tick, ms);
    };
    const t = setTimeout(tick, ms);
    return () => { stop = true; clearTimeout(t); };
  }, [ms, active]);
}

export function useLiveSocket(path: string, onMessage: (data: any) => void) {
  useEffect(() => {
    const access = tokens.get()?.access;  // this tab's own account
    if (!access) return;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    // Dev: Next on :3000, Django/Channels on :8000. Production: the reverse proxy routes /ws/ on the same origin.
    const base = process.env.NEXT_PUBLIC_WS_URL || (location.port === "3000" ? `${proto}://${location.hostname}:8000` : `${proto}://${location.host}`);
    let ws: WebSocket | null = null;
    try {
      // The sign-in key travels in the WebSocket protocol header, not the address: addresses end up in server logs.
      ws = new WebSocket(`${base}${path}`, ["netpilot.jwt", access]);
      ws.onmessage = (e) => { try { onMessage(JSON.parse(e.data)); } catch { /* ignore */ } };
    } catch { /* websockets optional */ }
    return () => ws?.close();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path]);
}
