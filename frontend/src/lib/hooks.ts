"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";

export function useApi<T = any>(path: string | null, deps: any[] = []) {
  const [data, setData] = useState<T | undefined>();
  const [error, setError] = useState<Error | null>(null);
  const [loading, setLoading] = useState(!!path);
  const load = useCallback(async () => {
    if (!path) return;
    setLoading(true);
    try { setData(await api<T>(path)); setError(null); } catch (e: any) { setError(e); }
    setLoading(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, ...deps]);
  useEffect(() => { load(); }, [load]);
  return { data, error, loading, reload: load, setData };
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
    const raw = typeof window !== "undefined" ? localStorage.getItem("netpilot.tokens") : null;
    if (!raw) return;
    const { access } = JSON.parse(raw);
    const proto = location.protocol === "https:" ? "wss" : "ws";
    // Dev: Next on :3000, Django/Channels on :8000. Production: the reverse proxy routes /ws/ on the same origin.
    const base = process.env.NEXT_PUBLIC_WS_URL || (location.port === "3000" ? `${proto}://${location.hostname}:8000` : `${proto}://${location.host}`);
    let ws: WebSocket | null = null;
    try {
      ws = new WebSocket(`${base}${path}?token=${access}`);
      ws.onmessage = (e) => { try { onMessage(JSON.parse(e.data)); } catch { /* ignore */ } };
    } catch { /* websockets optional */ }
    return () => ws?.close();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path]);
}
