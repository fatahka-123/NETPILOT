"use client";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api, post, tokens } from "./api";

export type User = {
  id: number; email: string; phone: string; first_name: string; last_name: string; full_name: string;
  role: string; role_label: string; permissions: string[]; mfa_enabled: boolean; language: string; is_demo: boolean;
};

type Ctx = {
  user: User | null; loading: boolean;
  login: (email: string, password: string, mfa_code?: string) => Promise<User>;
  register: (data: any) => Promise<User>;
  logout: () => Promise<void>;
  reload: () => Promise<void>;
  can: (code: string) => boolean;
};

const AuthContext = createContext<Ctx>(null as any);

export const STAFF_ROLES = ["super_admin", "isp_owner", "operations_manager", "network_admin", "finance_manager", "support_agent", "field_technician", "sales_agent"];

export function matches(granted: string[], code: string) {
  return granted.some((g) => g === "*" || g === code || (g.endsWith(".*") && code.startsWith(g.slice(0, -1))));
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  const reload = useCallback(async () => {
    if (!tokens.get()) { setUser(null); setLoading(false); return; }
    try { setUser(await api<User>("/accounts/me/")); } catch { tokens.set(null); setUser(null); }
    setLoading(false);
  }, []);

  useEffect(() => { reload(); }, [reload]);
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
  const can = (code: string) => !!user && matches(user.permissions, code);

  return <AuthContext.Provider value={{ user, loading, login, register, logout, reload, can }}>{children}</AuthContext.Provider>;
}

export const useAuth = () => useContext(AuthContext);

export function homeFor(user: User): string {
  if (["super_admin", "isp_owner", "operations_manager", "finance_manager"].includes(user.role)) return "/admin";
  if (user.role === "network_admin") return "/noc";
  if (user.role === "support_agent") return "/support-desk";
  if (user.role === "field_technician") return "/tech";
  if (user.role === "sales_agent") return "/admin/sales";
  if (user.role === "business_partner") return "/partner-portal";
  if (user.role === "marketplace_vendor") return "/market/vendor";
  if (user.role === "academy_instructor") return "/learn/teach";
  if (user.role === "business_customer") return "/business";
  return "/portal";
}
