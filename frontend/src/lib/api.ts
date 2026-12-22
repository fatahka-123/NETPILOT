/**
 * NetPilot API client. JWT access token in memory + localStorage, refresh token rotation,
 * automatic retry on 401, normalised error messages.
 */
export const API_BASE = process.env.NEXT_PUBLIC_API_URL || "";

export class ApiError extends Error {
  status: number;
  data: any;
  constructor(status: number, data: any) {
    super(ApiError.message(data) || `Request failed (${status})`);
    this.status = status;
    this.data = data;
  }
  static message(data: any): string {
    if (!data) return "";
    if (typeof data === "string") return /^\s*</.test(data) ? SERVER_BUSY : data.slice(0, 200);
    if (Array.isArray(data)) return String(data[0] ?? "");  // a plain message from the server: show it as is
    if (data.detail) return String(data.detail);
    if (data.message && typeof data.message === "string") return data.message;
    const first = Object.entries(data)[0];
    if (first) {
      const [k, v] = first;
      const msg = Array.isArray(v) ? v[0] : typeof v === "object" ? JSON.stringify(v) : v;
      return k === "non_field_errors" ? String(msg) : `${k.replace(/_/g, " ")}: ${msg}`;
    }
    return "";
  }
}

/* Sign-in storage, one session per browser tab, matched to the portal the tab is showing.
 *
 * Every signed-in account keeps its tokens in localStorage under SESSIONS, keyed by user id (read from the token),
 * together with its role and permissions ("who") so we know which portals it belongs to.
 * Each tab remembers which account *it* uses (sessionStorage). When a tab opens a portal its account doesn't belong
 * to (e.g. the customer portal in a tab that was the admin's), it switches to a saved account that does belong there,
 * or asks for a sign-in — it never shows one portal as another account, and never signs the other tabs out. */
const SESSIONS = "netpilot.sessions";
const LAST = "netpilot.lastUser";
const ACTIVE = "netpilot.activeUser";
const DETACHED = "netpilot.detached";
type Tokens = { access: string; refresh: string };
export type Who = { role: string; permissions: string[] };
type Entry = Tokens & { who?: Who; at?: number };
type Store = Record<string, Entry>;

export function tokenUserId(t: Tokens | null | undefined): string | null {
  try {
    const part = t?.access?.split(".")[1];
    if (!part) return null;
    const json = JSON.parse(atob(part.replace(/-/g, "+").replace(/_/g, "/")));
    return json.user_id != null ? String(json.user_id) : null;
  } catch { return null; }
}

function readStore(): Store {
  try { return JSON.parse(localStorage.getItem(SESSIONS) || "{}") || {}; } catch { return {}; }
}
function writeStore(s: Store) {
  try { localStorage.setItem(SESSIONS, JSON.stringify(s)); } catch { /* storage blocked */ }
}
function activeId(): string | null {
  try {
    const mine = sessionStorage.getItem(ACTIVE);
    if (mine) return mine;
    return sessionStorage.getItem(DETACHED) ? null : localStorage.getItem(LAST);
  } catch { return null; }
}
(function migrate() { // sessions saved by earlier versions under one shared key
  if (typeof window === "undefined") return;
  try {
    const old = JSON.parse(localStorage.getItem("netpilot.tokens") || "null");
    localStorage.removeItem("netpilot.tokens");
    const id = tokenUserId(old);
    if (old && id) { const s = readStore(); s[id] = old; writeStore(s); localStorage.setItem(LAST, id); }
  } catch { /* ignore */ }
})();

function hadSession(): boolean {
  if (typeof window === "undefined") return false;
  try { return sessionStorage.getItem("netpilot.signedIn") === "1"; } catch { return false; }
}

export const tokens = {
  /** This tab's account id (null when signed out). */
  userId(): string | null {
    if (typeof window === "undefined") return null;
    const id = activeId();
    return id && readStore()[id] ? id : null;
  },
  get(): Tokens | null {
    if (typeof window === "undefined") return null;
    const id = activeId();
    const e = id ? readStore()[id] : null;
    return e ? { access: e.access, refresh: e.refresh } : null;
  },
  /** Save tokens for this tab's account (sign-in, or a refresh). null signs this tab's account out. */
  set(t: Tokens | null) {
    if (typeof window === "undefined") return;
    const store = readStore();
    if (t) {
      const id = tokenUserId(t) ?? activeId() ?? "unknown";
      store[id] = { ...store[id], access: t.access, refresh: t.refresh, at: Date.now() };
      writeStore(store);
      try {
        sessionStorage.setItem(ACTIVE, id); sessionStorage.removeItem(DETACHED);
        localStorage.setItem(LAST, id); sessionStorage.setItem("netpilot.signedIn", "1");
      } catch { /* private mode */ }
    } else {
      const id = activeId();
      if (id) { delete store[id]; writeStore(store); }
      try {
        sessionStorage.removeItem(ACTIVE); sessionStorage.removeItem("netpilot.signedIn");
        if (localStorage.getItem(LAST) === id) localStorage.removeItem(LAST);
      } catch { /* private mode */ }
    }
  },
  /** Remember which role/permissions this tab's account has, so other tabs can pick the right account per portal. */
  remember(who: Who) {
    const id = activeId(); if (!id) return;
    const store = readStore(); if (!store[id]) return;
    store[id] = { ...store[id], who: { role: who.role, permissions: who.permissions } };
    writeStore(store);
  },
  /** The most recently used saved account (other than this tab's) that passes `fits`. */
  find(fits: (who: Who) => boolean): string | null {
    const me = activeId();
    const list = Object.entries(readStore()).filter(([id, e]) => id !== me && e.who && fits(e.who))
      .sort((a, b) => (b[1].at ?? 0) - (a[1].at ?? 0));
    return list[0]?.[0] ?? null;
  },
  /** Switch this tab to another saved account. */
  use(id: string) {
    try {
      sessionStorage.setItem(ACTIVE, id); sessionStorage.removeItem(DETACHED); sessionStorage.setItem("netpilot.signedIn", "1");
    } catch { /* private mode */ }
  },
  /** Stop using any account in this tab (others stay signed in), e.g. to sign in here as someone else. */
  detach() {
    try {
      sessionStorage.removeItem(ACTIVE); sessionStorage.setItem(DETACHED, "1"); sessionStorage.removeItem("netpilot.signedIn");
    } catch { /* private mode */ }
  },
};

let refreshing: Promise<boolean | "busy"> | null = null;

function sessionEnded() {
  tokens.set(null);
  // Session ended (expired, signed out, or the server was reset): tell the app to ask for a new sign-in.
  if (typeof window !== "undefined") window.dispatchEvent(new Event("netpilot:session-expired"));
}

/** Run fn while no other NetPilot tab is renewing the sign-in. Renewal passes are single-use: two tabs renewing with
 * the same pass at the same moment made the second one fail and signed the person out. */
function oneTabAtATime<T>(fn: () => Promise<T>): Promise<T> {
  const locks = typeof navigator !== "undefined" ? (navigator as any).locks : null;
  return locks?.request ? locks.request("netpilot-sign-in-renewal", fn) : fn();
}

async function refresh(): Promise<boolean | "busy"> {
  const t = tokens.get();
  if (!t?.refresh) return false;
  refreshing ??= oneTabAtATime(async () => {
    const cur = tokens.get();
    if (!cur?.refresh) return false;
    if (cur.refresh !== t.refresh) return true;  // another tab renewed it while this one waited: use that
    // Through the same quiet retry as everything else: while NetPilot restarts after an update the proxy answers
    // "busy" for a few seconds, and that must not sign anyone out.
    const r = await fetchWithRetry(`${API_BASE}/api/v1/accounts/refresh/`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh: cur.refresh }),
    });
    if (!r.ok && ![400, 401, 403].includes(r.status)) return "busy" as const;  // server busy, not a finished sign-in: keep it
    if (!r.ok) {
      // A tab in a browser without tab locks may have renewed at the same moment: give its new pass a moment to land.
      await sleep(1500);
      const now = tokens.get();
      if (now?.refresh && now.refresh !== cur.refresh) return true;
      sessionEnded();
      return false;
    }
    tokens.set(await r.json());
    return true;
  }).catch(() => "busy" as const).finally(() => { refreshing = null; });
  return refreshing;
}

/** Seconds until this sign-in pass (access token) expires; null if unknown. */
function secondsLeft(access?: string): number | null {
  try {
    const part = access?.split(".")[1];
    if (!part) return null;
    const exp = JSON.parse(atob(part.replace(/-/g, "+").replace(/_/g, "/"))).exp;
    return typeof exp === "number" ? exp - Date.now() / 1000 : null;
  } catch { return null; }
}

export async function api<T = any>(path: string, opts: RequestInit & { json?: any; raw?: boolean } = {}, retry = true): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json", ...(opts.headers as any) };
  // Renew the sign-in pass just before it runs out, instead of sending a request that gets refused first.
  const before = tokens.get();
  if (before?.access && before.refresh && !path.startsWith("/accounts/refresh")) {
    const left = secondsLeft(before.access);
    if (left !== null && left < 45) await refresh();
  }
  const t = tokens.get();
  if (t?.access) headers.Authorization = `Bearer ${t.access}`;
  let body = opts.body;
  if (opts.json !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(opts.json); }
  const url = path.startsWith("http") ? path : `${API_BASE}${path.startsWith("/api") ? path : `/api/v1${path}`}`;
  const res = await fetchWithRetry(url, { ...opts, headers, body });
  if (res.status === 401 && retry && t?.refresh) {
    const renewed = await refresh();
    if (renewed === true) return api<T>(path, opts, false);
    if (renewed === "busy") throw new ApiError(503, SERVER_BUSY);  // try again in a moment, still signed in
  }
  // Signed-in pages whose sign-in is gone (another tab signed out, or the server was reset) go back to sign-in
  // instead of failing quietly with "Authentication credentials were not provided".
  if (res.status === 401 && !/\/accounts\/(login|register|refresh|otp|password|mfa)/.test(url) && (t || hadSession())) sessionEnded();
  if (opts.raw) {
    if (!res.ok) throw new ApiError(res.status, await res.text());
    return res as any;
  }
  const text = await res.text();
  if (looksLikePage(res, text)) {
    // A plain "not found" page is about the link (an old or mistyped address), not a busy server.
    if (res.status === 404) throw new ApiError(404, "This record wasn't found. It may have been deleted, or the link is wrong.");
    throw new ApiError(res.status || 503, SERVER_BUSY);
  }
  const data = text ? (() => { try { return JSON.parse(text); } catch { return text; } })() : null;
  if (res.status === 403 && data?.error === "mfa_setup_required" && typeof window !== "undefined"
      && window.location.pathname !== "/setup-2fa") {
    window.location.assign(`/setup-2fa?next=${encodeURIComponent(window.location.pathname)}`);
  }
  if (!res.ok) throw new ApiError(res.status, res.status >= 500 && typeof data === "string" ? SERVER_BUSY : data);
  return data as T;
}

const SERVER_BUSY = "NetPilot's server is starting up or busy. Please wait a few seconds and try again.";

/** An HTML page where data was expected: the server (or the hosting proxy) answered instead of NetPilot. */
function looksLikePage(res: Response, text: string) {
  return /text\/html/.test(res.headers.get("content-type") || "") || /^\s*<(!doctype|html)/i.test(text);
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** While the server restarts or wakes up, the proxy answers 502/503/504 with an HTML page (or the connection
 * drops). Reading data is retried quietly for up to ~30 s. Changes (POST etc.) are retried only when the request
 * certainly never reached NetPilot (no connection, or 502/503 from the proxy), so nothing is ever done twice. */
async function fetchWithRetry(url: string, init: RequestInit): Promise<Response> {
  const safe = !init.method || ["GET", "HEAD"].includes(init.method.toUpperCase());
  const waits = [1000, 2000, 4000, 8000, 15000];
  for (let i = 0; ; i++) {
    let res: Response | null = null;
    try {
      res = await fetch(url, init);
    } catch (e) {
      if (i >= waits.length) throw new ApiError(0, "Can't reach NetPilot right now. Check your connection and try again.");
      await sleep(waits[i]);
      continue;
    }
    const retryable = safe ? [502, 503, 504].includes(res.status) : [502, 503].includes(res.status);
    if (!retryable || i >= waits.length) return res;
    await sleep(waits[i]);
  }
}

export const get = <T = any>(p: string) => api<T>(p);
export const post = <T = any>(p: string, json?: any) => api<T>(p, { method: "POST", json: json ?? {} });
export const patch = <T = any>(p: string, json: any) => api<T>(p, { method: "PATCH", json });
export const del = <T = any>(p: string) => api<T>(p, { method: "DELETE" });
export const upload = <T = any>(p: string, form: FormData) => api<T>(p, { method: "POST", body: form });

export async function download(path: string, filename: string) {
  const res: Response = await api(path, { raw: true });
  const blob = await res.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  URL.revokeObjectURL(a.href);
}

export type Paginated<T> = { count: number; next: string | null; previous: string | null; results: T[] };
export const results = <T,>(d: Paginated<T> | T[] | undefined): T[] => (Array.isArray(d) ? d : d?.results ?? []);
