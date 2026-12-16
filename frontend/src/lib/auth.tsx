"use client";
import { usePathname } from "next/navigation";
import { adoptAccountLayout } from "./layout";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { ApiError, api, post, tokens } from "./api";
import { canOpen, portalFor } from "./portals";

export type User = {
  id: number; email: string; phone: string; first_name: string; last_name: string; full_name: string;
  role: string; role_label: string; permissions: string[]; mfa_enabled: boolean; mfa_setup_required?: boolean; language: string; is_demo: boolean;
  ui_settings?: Record<string, any>;
};

type Ctx = {
  user: User | null; loading: boolean;
  login: (email: string, password: string, mfa_code?: string) => Promise<User>;
  register: (data: any) => Promise<User>;
  logout: () => Promise<void>;
  /** Leave this tab's account signed in elsewhere, but stop using it here (to sign in here as someone else). */
  switchAccount: () => void;
  reload: () => Promise<void>;
  can: (code: string) => boolean;
};

const AuthContext = createContext<Ctx>(null as any);

export const STAFF_ROLES = ["super_admin", "isp_owner", "operations_manager", "network_admin", "finance_manager", "support_agent", "field_technician", "sales_agent", "cashier", "accountant"];

export function matches(granted: string[], code: string) {
  return granted.some((g) => g === "*" || g === code || (g.endsWith(".*") && code.startsWith(g.slice(0, -1))));
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  const path = usePathname();

  /** Make sure this tab uses an account that belongs to the portal at `where`: switch to a saved one that does,
   *  or (if none) stop using an account here so the portal asks for a sign-in. Returns true if it changed accounts. */
  const fitTo = useCallback((where: string, current: User | null): boolean => {
    if (!portalFor(where)) return false;            // public pages, sign-in page, etc.
    if (current && canOpen(where, current)) return false;
    const other = tokens.find((who) => canOpen(where, who as User));
    if (other) { tokens.use(other); return true; }
    if (current || tokens.get()) { tokens.detach(); return true; }
    return false;
  }, []);

  const reload = useCallback(async () => {
    const where = typeof window !== "undefined" ? window.location.pathname : "/";
    for (let attempt = 0; attempt < 5; attempt++) {
      if (!tokens.get()) { setUser(null); setLoading(false); return; }
      let me: User;
      try { me = await api<User>("/accounts/me/"); } catch (e) {
        // Only a refused sign-in ends the session; if the server is just waking up, wait and try again.
        if (e instanceof ApiError && (e.status === 401 || e.status === 403)) tokens.set(null);
        else await new Promise((r) => setTimeout(r, 3000));
        continue;
      }
      tokens.remember(me);
      if (fitTo(where, me)) continue;               // this tab now uses another account (or none): load that
      adoptAccountLayout(me.ui_settings);
      setUser(me); setLoading(false); return;
    }
    setUser(null); setLoading(false);
  }, [fitTo]);

  useEffect(() => { reload(); }, [reload]);
  // Staff who must turn on 2-step sign-in see only the setup page until they do.
  useEffect(() => {
    if (user?.mfa_setup_required && path !== "/setup-2fa" && portalFor(path)) {
      window.location.assign(`/setup-2fa?next=${encodeURIComponent(path)}`);
    }
  }, [user, path]);
  // Moving to another portal inside this tab: use the account that belongs there.
  useEffect(() => {
    if (loading || !user || !portalFor(path) || canOpen(path, user)) return;
    setLoading(true);
    reload();
  }, [path]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const expired = () => { // AppShell then redirects to the login page, which explains why
      try { sessionStorage.setItem("netpilot.expired", "1"); } catch { /* storage blocked */ }
      setUser(null);
    };
    // Another tab signed this tab's account out: follow it. A sign-in as someone else in another tab is ignored —
    // this tab keeps its own account and portal.
    const mine = tokens.userId();
    const otherTab = (e: StorageEvent) => {
      if (e.key !== "netpilot.sessions" || !mine) return;
      let store: Record<string, unknown> = {};
      try { store = JSON.parse(e.newValue || "{}") || {}; } catch { /* ignore */ }
      if (!store[mine]) expired();
    };
    window.addEventListener("netpilot:session-expired", expired);
    window.addEventListener("storage", otherTab);
    return () => { window.removeEventListener("netpilot:session-expired", expired); window.removeEventListener("storage", otherTab); };
  }, [reload, user?.id]);

  const login = async (email: string, password: string, mfa_code?: string) => {
    const r = await post("/accounts/login/", { email, password, mfa_code });
    tokens.set({ access: r.access, refresh: r.refresh });
    tokens.remember(r.user);
    setUser(r.user);
    return r.user;
  };
  const register = async (data: any) => {
    const r = await post("/accounts/register/", data);
    tokens.set({ access: r.access, refresh: r.refresh });
    setUser(r.user);
    return r.user;
  };
  const logout = async () => {
    const t = tokens.get();
    try { if (t) await post("/accounts/logout/", { refresh: t.refresh }); } catch { /* ignore */ }
    tokens.set(null);
    setUser(null);
  };
  const switchAccount = () => { tokens.detach(); setUser(null); };
  const can = (code: string) => !!user && matches(user.permissions, code);

  return <AuthContext.Provider value={{ user, loading, login, register, logout, switchAccount, reload, can }}>{children}</AuthContext.Provider>;
}

export const useAuth = () => useContext(AuthContext);

export function homeFor(user: User): string {
  if (["super_admin", "isp_owner", "operations_manager", "finance_manager"].includes(user.role)) return "/admin";
  if (user.role === "network_admin") return "/noc";
  if (user.role === "support_agent") return "/support-desk";
  if (user.role === "field_technician") return "/tech";
  if (user.role === "sales_agent") return "/admin/sales";
  if (user.role === "cashier") return "/admin/ops/vouchers-unused";
  if (user.role === "accountant") return "/admin/finance";
  if (user.role === "business_partner") return "/partner-portal";
  if (user.role === "marketplace_vendor") return "/market/vendor";
  if (user.role === "academy_instructor") return "/learn/teach";
  if (user.role === "business_customer") return "/business";
  return "/portal";
}
