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
    if (typeof data === "string") return data.slice(0, 200);
    if (data.detail) return String(data.detail);
    const first = Object.entries(data)[0];
    if (first) {
      const [k, v] = first;
      const msg = Array.isArray(v) ? v[0] : typeof v === "object" ? JSON.stringify(v) : v;
      return k === "non_field_errors" ? String(msg) : `${k.replace(/_/g, " ")}: ${msg}`;
    }
    return "";
  }
}

/* Sign-in storage, one session per browser tab.
 *
 * Every signed-in account keeps its tokens in localStorage under SESSIONS, keyed by user id (read from the token).
 * Each tab remembers which account *it* uses (sessionStorage), so signing in as someone else in another tab never
 * switches this tab to a different person or portal. A new tab starts with the most recently used account. */
const SESSIONS = "netpilot.sessions";
const LAST = "netpilot.lastUser";
const ACTIVE = "netpilot.activeUser";
type Tokens = { access: string; refresh: string };
type Store = Record<string, Tokens>;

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
  try { return sessionStorage.getItem(ACTIVE) || localStorage.getItem(LAST); } catch { return null; }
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
    return id ? readStore()[id] ?? null : null;
  },
  /** Save tokens for this tab's account (sign-in, or a refresh). null signs this tab's account out. */
  set(t: Tokens | null) {
    if (typeof window === "undefined") return;
    const store = readStore();
    if (t) {
      const id = tokenUserId(t) ?? activeId() ?? "unknown";
      store[id] = t;
      writeStore(store);
      try { sessionStorage.setItem(ACTIVE, id); localStorage.setItem(LAST, id); sessionStorage.setItem("netpilot.signedIn", "1"); } catch { /* private mode */ }
    } else {
      const id = activeId();
      if (id) { delete store[id]; writeStore(store); }
      try {
        sessionStorage.removeItem(ACTIVE); sessionStorage.removeItem("netpilot.signedIn");
        if (localStorage.getItem(LAST) === id) localStorage.removeItem(LAST);
      } catch { /* private mode */ }
    }
  },
};

let refreshing: Promise<boolean> | null = null;

function sessionEnded() {
  tokens.set(null);
  // Session ended (expired, signed out, or the server was reset): tell the app to ask for a new sign-in.
  if (typeof window !== "undefined") window.dispatchEvent(new Event("netpilot:session-expired"));
}

async function refresh(): Promise<boolean> {
  const t = tokens.get();
  if (!t?.refresh) return false;
  refreshing ??= fetch(`${API_BASE}/api/v1/accounts/refresh/`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh: t.refresh }),
  }).then(async (r) => {
    if (!r.ok) {
      // Another tab on the same account may have just renewed the session (refresh tokens are single-use):
      // use its new tokens rather than signing out.
      const now = tokens.get();
      if (now?.refresh && now.refresh !== t.refresh) return true;
      sessionEnded();
      return false;
    }
    tokens.set(await r.json());
    return true;
  }).finally(() => { refreshing = null; });
  return refreshing;
}

export async function api<T = any>(path: string, opts: RequestInit & { json?: any; raw?: boolean } = {}, retry = true): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json", ...(opts.headers as any) };
  const t = tokens.get();
  if (t?.access) headers.Authorization = `Bearer ${t.access}`;
  let body = opts.body;
  if (opts.json !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(opts.json); }
  const url = path.startsWith("http") ? path : `${API_BASE}${path.startsWith("/api") ? path : `/api/v1${path}`}`;
  const res = await fetch(url, { ...opts, headers, body });
  if (res.status === 401 && retry && t?.refresh) {
    if (await refresh()) return api<T>(path, opts, false);
  }
  // Signed-in pages whose sign-in is gone (another tab signed out, or the server was reset) go back to sign-in
  // instead of failing quietly with "Authentication credentials were not provided".
  if (res.status === 401 && !/\/accounts\/(login|register|refresh|otp|password|mfa)/.test(url) && (t || hadSession())) sessionEnded();
  if (opts.raw) {
    if (!res.ok) throw new ApiError(res.status, await res.text());
    return res as any;
  }
  const text = await res.text();
  const data = text ? (() => { try { return JSON.parse(text); } catch { return text; } })() : null;
  if (!res.ok) throw new ApiError(res.status, data);
  return data as T;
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
