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

const KEY = "netpilot.tokens";
type Tokens = { access: string; refresh: string };

export const tokens = {
  get(): Tokens | null {
    if (typeof window === "undefined") return null;
    try { return JSON.parse(localStorage.getItem(KEY) || "null"); } catch { return null; }
  },
  set(t: Tokens | null) {
    if (typeof window === "undefined") return;
    if (t) localStorage.setItem(KEY, JSON.stringify(t)); else localStorage.removeItem(KEY);
  },
};

let refreshing: Promise<boolean> | null = null;

async function refresh(): Promise<boolean> {
  const t = tokens.get();
  if (!t?.refresh) return false;
  refreshing ??= fetch(`${API_BASE}/api/v1/accounts/refresh/`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh: t.refresh }),
  }).then(async (r) => {
    if (!r.ok) {
      tokens.set(null);
      // Session ended (expired, signed out elsewhere, or the server was reset): tell the app to ask for a new sign-in.
      if (typeof window !== "undefined") window.dispatchEvent(new Event("netpilot:session-expired"));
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
