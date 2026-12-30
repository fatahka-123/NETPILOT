"use client";
import { accountHref, canOpen, portalFor } from "@/lib/portals";
import clsx from "clsx";
import { Bell, ChevronDown, Eye, EyeOff, PanelLeftClose, PanelLeftOpen, ChevronRight, ExternalLink, LogOut, Menu, RefreshCw, Search, Settings2, Star, X, Zap } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useRef, useState } from "react";
import { useHideMoney } from "@/lib/hideMoney";
import { HotspotPauseBanner } from "./ops/Activation";
import { api } from "@/lib/api";
import { useAutoRefresh } from "@/lib/hooks";
import { STAFF_ROLES, homeFor, useAuth } from "@/lib/auth";
import { Button, Loading, Modal } from "./ui";
import { Logo } from "./Logo";
import ThemeSwitcher from "./ThemeSwitcher";

/** Which area (with its own side panel) a link belongs to: a portal, or the AI Intelligence Centre. */
function areaOf(href: string) {
  const bare = href.split("?")[0];
  return portalFor(bare)?.prefix ?? (bare === "/ai" || bare.startsWith("/ai/") ? "/ai" : null);
}

export type NavItem = { href: string; label: string; icon: any; code?: string };
export type NavGroup = { title?: string; icon?: any; items: NavItem[] };

/** Big side panels (the admin one) fold into sections, like other ISP panels: menu search, Quick Access and sections
 *  that open and close. Small panels stay as plain lists. */
const COLLAPSE_AT = 25;
function useStored<T>(key: string, initial: T): [T, (v: T) => void] {
  const [v, setV] = useState<T>(initial);
  useEffect(() => { try { const s = localStorage.getItem(key); if (s) setV(JSON.parse(s)); } catch { /* private mode */ } }, [key]);
  const set = (nv: T) => { setV(nv); try { localStorage.setItem(key, JSON.stringify(nv)); } catch { /* private mode */ } };
  return [v, set];
}

/** Top search: menu pages that match, then records (customers, routers, payments…). Every result opens inside the
 *  portal you are in, so the side panel never switches to another portal. */
function GlobalSearch({ pages }: { pages: NavItem[] }) {
  const [q, setQ] = useState("");
  const [res, setRes] = useState<any[]>([]);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const [sel, setSel] = useState(0);
  const router = useRouter();
  const path = usePathname() || "";
  const box = useRef<HTMLDivElement>(null);
  const term = q.trim();
  useEffect(() => {
    if (term.length < 2) { setRes([]); setBusy(false); return; }
    setBusy(true);
    let live = true;
    const t = setTimeout(() => api(`/core/search/?q=${encodeURIComponent(term)}`)
      .then((d: any) => { if (live) setRes(Array.isArray(d?.results) ? d.results : []); })
      .catch(() => { if (live) setRes([]); })
      .finally(() => { if (live) setBusy(false); }), 250);
    return () => { live = false; clearTimeout(t); };
  }, [term]);
  useEffect(() => {
    const out = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", out);
    return () => document.removeEventListener("mousedown", out);
  }, []);
  useEffect(() => { setOpen(false); setQ(""); }, [path]);
  const portal = ["/noc", "/support-desk", "/tech", "/partner-portal", "/business", "/portal"].find((p) => path === p || path.startsWith(p + "/"));
  const words = term.toLowerCase().split(/\s+/).filter(Boolean);
  const pageHits = term.length >= 2 ? pages.filter((p, i, arr) => arr.findIndex((x) => x.href === p.href) === i && words.every((w) => p.label.toLowerCase().includes(w))).slice(0, 6) : [];
  const items = [
    ...pageHits.map((p) => ({ label: p.label, type: "Page", url: p.href })),
    // Outside the Admin Command Centre a record is only offered when it opens inside the same portal: a link into
    // another portal would swap the whole side panel (or land on a page this role can't use).
    ...res.filter((r) => !portal || r.alt?.[portal]).map((r) => ({ label: r.label, type: r.type, url: portal ? r.alt[portal] : r.url })),
  ];
  const go = (url: string) => { setOpen(false); setQ(""); router.push(url); };
  return (
    <div ref={box} className="relative hidden w-full max-w-md md:block" data-no-edit-pause data-testid="global-search">
      <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
      <input aria-label="Global search" value={q} onFocus={() => setOpen(true)}
        onChange={(e) => { setQ(e.target.value); setOpen(true); setSel(0); }}
        onKeyDown={(e) => {
          if (e.key === "Escape") { setOpen(false); (e.target as HTMLInputElement).blur(); }
          else if (e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(items.length - 1, s + 1)); }
          else if (e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(0, s - 1)); }
          else if (e.key === "Enter" && items[sel]) { e.preventDefault(); go(items[sel].url); }
        }}
        placeholder="Search pages, customers, payments, routers, tickets…" className="input pl-9" />
      {open && term.length >= 2 && (
        <div className="card absolute left-0 right-0 top-12 z-40 max-h-96 overflow-y-auto p-1" role="listbox" data-testid="global-search-results">
          {items.map((r, i) => (
            <button key={`${r.type}-${r.url}-${i}`} role="option" aria-selected={i === sel} onMouseEnter={() => setSel(i)} onClick={() => go(r.url)}
              className={clsx("flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-sm", i === sel ? "bg-slate-100 dark:bg-white/10" : "hover:bg-slate-50 dark:hover:bg-white/5")}>
              <span className="truncate">{r.label}</span><span className="ml-2 shrink-0 text-xs text-slate-400">{r.type}</span>
            </button>
          ))}
          {!items.length && <p className="px-3 py-2 text-sm text-slate-500">{busy ? "Searching…" : `Nothing found for “${term}”.`}</p>}
          {items.length > 0 && busy && <p className="px-3 py-1 text-xs text-slate-400">Searching records…</p>}
        </div>
      )}
    </div>
  );
}


/** Runs the portal's 15-second auto-refresh and shows when the page was last updated; click to pause/resume. */
function LiveIndicator() {
  const path = usePathname();
  const { enabled, editing, toggle, resume, last } = useAutoRefresh(15000, path);
  const [, tick] = useState(0);
  useEffect(() => { const t = setInterval(() => tick((n) => n + 1), 1000); return () => clearInterval(t); }, []);
  const secs = Math.max(0, Math.round((Date.now() - last) / 1000));
  const paused = enabled && editing;
  return (
    <button type="button" onClick={paused ? resume : toggle} data-testid="auto-refresh"
      title={paused ? "Updates are paused so nothing you're typing is lost. They resume when you save or leave this page — click to resume now (unsaved typing may be replaced)."
        : enabled ? "This page updates itself every 15 seconds. Click to switch off." : "Auto-refresh is off. Click to switch on."}
      className={clsx("mr-1 hidden items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium md:flex",
        paused ? "bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300"
          : enabled ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300" : "bg-slate-100 text-slate-500 dark:bg-white/5")}>
      <RefreshCw className={clsx("h-3 w-3", enabled && !paused && secs < 2 && "animate-spin")} />
      {paused ? "Paused while you edit" : enabled ? `Live · ${secs < 5 ? "just now" : `${secs}s ago`}` : "Auto-refresh off"}
    </button>
  );
}

/** The bell: a panel that closes when you click anywhere else, press Escape or change page. Long messages fold to
 *  two lines (tap "Show more"); tapping one marks it read and opens what it is about. */
function NotificationBell() {
  const [count, setCount] = useState(0);
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<any[]>([]);
  const [busy, setBusy] = useState(false);
  const [expanded, setExpanded] = useState<Record<number, boolean>>({});
  const [onlyUnread, setOnlyUnread] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const path = usePathname();
  const router = useRouter();
  const loadCount = () => api("/notifications/inbox/unread_count/").then((d: any) => setCount(d.count)).catch(() => {});
  const loadItems = async () => { setBusy(true); setItems((await api("/notifications/inbox/").catch(() => ({ results: [] }))).results || []); setBusy(false); };
  useEffect(() => { loadCount(); const t = setInterval(loadCount, 30000); return () => clearInterval(t); }, []);
  useEffect(() => { setOpen(false); }, [path]);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent | TouchEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", away); document.addEventListener("touchstart", away); document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("touchstart", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  const toggle = () => { const next = !open; setOpen(next); if (next) { setExpanded({}); loadItems(); loadCount(); } };
  const markRead = async (n: any) => {
    if (n.read_at) return;
    setItems((xs) => xs.map((x) => x.id === n.id ? { ...x, read_at: new Date().toISOString() } : x));
    setCount((c) => Math.max(0, c - 1));
    await api(`/notifications/inbox/${n.id}/mark_read/`, { method: "POST" }).catch(() => {});
  };
  const markAll = async () => {
    await api("/notifications/inbox/mark_all_read/", { method: "POST" }).catch(() => {});
    setCount(0); setItems((xs) => xs.map((x) => ({ ...x, read_at: x.read_at || new Date().toISOString() })));
  };
  const shown = onlyUnread ? items.filter((n) => !n.read_at) : items;
  return (
    <div className="relative" ref={box}>
      <button onClick={toggle} aria-label={`Notifications (${count} unread)`} aria-expanded={open} className="relative rounded-xl p-2 text-slate-500 hover:bg-slate-100 dark:hover:bg-white/5">
        <Bell className="h-5 w-5" />
        {count > 0 && <span className="absolute -right-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-red-500 px-1 text-[10px] font-bold text-white">{count > 99 ? "99+" : count}</span>}
      </button>
      {open && (
        <div role="dialog" aria-label="Notifications" className="card fixed inset-x-3 top-16 z-40 p-2 sm:absolute sm:inset-x-auto sm:right-0 sm:top-12 sm:w-96">
          <div className="flex items-center justify-between gap-2 px-2 py-1">
            <p className="text-sm font-semibold">Notifications {count > 0 && <span className="text-xs font-normal text-slate-500">· {count} unread</span>}</p>
            <div className="flex items-center gap-3">
              <button className="text-xs link" onClick={() => setOnlyUnread(!onlyUnread)}>{onlyUnread ? "Show all" : "Unread only"}</button>
              {count > 0 && <button className="text-xs link" onClick={markAll}>Mark all read</button>}
              <button aria-label="Close notifications" onClick={() => setOpen(false)} className="rounded p-1 text-slate-400 hover:bg-slate-100 dark:hover:bg-white/5"><X className="h-4 w-4" /></button>
            </div>
          </div>
          <div className="max-h-[70vh] overflow-y-auto sm:max-h-96">
            {busy && !items.length ? <p className="p-4 text-center text-sm text-slate-500">Loading…</p>
              : shown.length === 0 ? <p className="p-4 text-center text-sm text-slate-500">{onlyUnread ? "No unread notifications." : "You're all caught up."}</p>
              : shown.map((n) => {
                const long = (n.body || "").length > 110;
                const isOpen = !!expanded[n.id];
                return (
                  <div key={n.id} data-testid="notification" className={clsx("group rounded-lg px-3 py-2 text-sm", !n.read_at ? "bg-electric-50/60 dark:bg-electric-500/10" : "hover:bg-slate-50 dark:hover:bg-white/5")}>
                    <button className="block w-full text-left" onClick={() => { markRead(n); if (n.link && n.link.startsWith("/")) { setOpen(false); router.push(n.link); } else if (long) setExpanded({ ...expanded, [n.id]: !isOpen }); }}>
                      <span className="flex items-start justify-between gap-2"><span className="font-medium">{!n.read_at && <span className="mr-1.5 inline-block h-2 w-2 rounded-full bg-electric-500" />}{n.title}</span>
                        {n.created_at && <span className="shrink-0 text-[11px] text-slate-400">{ago(n.created_at)}</span>}</span>
                      <span className={clsx("mt-0.5 block whitespace-pre-line text-slate-500", long && !isOpen && "line-clamp-2")}>{n.body}</span>
                    </button>
                    {long && <button className="mt-0.5 text-xs link" onClick={() => { setExpanded({ ...expanded, [n.id]: !isOpen }); markRead(n); }}>{isOpen ? "Show less" : "Show more"}</button>}
                  </div>
                );
              })}
          </div>
        </div>
      )}
    </div>
  );
}

function ago(iso: string) {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "now";
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  return `${Math.floor(s / 86400)}d`;
}

/** Top-bar eye in every portal: hides or shows every money amount (income, payments, balances…) everywhere. */
function MoneyEye() {
  const { hidden, toggle } = useHideMoney();
  return (
    <button type="button" onClick={toggle} data-testid="money-eye" aria-pressed={hidden} aria-label={hidden ? "Show amounts" : "Hide amounts"}
      title={hidden ? "Amounts are hidden — click to show them" : "Hide all money amounts (for when someone can see your screen)"}
      className={clsx("rounded-xl p-2 hover:bg-slate-100 dark:hover:bg-white/5", hidden ? "text-amber-500" : "text-slate-500")}>
      {hidden ? <EyeOff className="h-5 w-5" /> : <Eye className="h-5 w-5" />}
    </button>
  );
}

/* ---------------------------------------------------------------- Quick actions (up to 6 shortcuts you choose) */
export const MAX_QUICK = 6;
type QuickCtx = { items: NavItem[]; quick: NavItem[]; manage: () => void };
const QuickContext = createContext<QuickCtx>({ items: [], quick: [], manage: () => {} });
/** The quick actions of the portal you're in (shown in the top bar and on the dashboard). */
export function useQuickActions() { return useContext(QuickContext); }

function QuickActionsMenu() {
  const { quick, manage } = useQuickActions();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const path = usePathname();
  useEffect(() => { setOpen(false); }, [path]);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", away); document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  return (
    <div className="relative" ref={box}>
      <button onClick={() => setOpen(!open)} aria-expanded={open} className="flex items-center gap-1.5 rounded-xl px-2.5 py-2 text-sm font-medium text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-white/5">
        <Zap className="h-4 w-4 text-amber-500" /><span className="hidden whitespace-nowrap lg:inline">Quick actions</span><ChevronDown className="h-3.5 w-3.5" />
      </button>
      {open && (
        <div className="card absolute right-0 top-12 z-40 w-64 p-1.5">
          {quick.length === 0 ? <p className="px-3 py-3 text-sm text-slate-500">No quick actions yet</p> : quick.map((q) => {
            const Icon = q.icon || Zap;
            return <Link key={q.href} href={q.href} className="flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm hover:bg-slate-50 dark:hover:bg-white/5"><Icon className="h-4 w-4 text-electric-500" />{q.label}</Link>;
          })}
          <div className="my-1 border-t border-slate-100 dark:border-white/10" />
          <button onClick={() => { setOpen(false); manage(); }} className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm text-slate-600 hover:bg-slate-50 dark:text-slate-300 dark:hover:bg-white/5"><Settings2 className="h-4 w-4" />Manage quick actions</button>
        </div>
      )}
    </div>
  );
}

function QuickActionsManager({ open, onClose, items, hrefs, setHrefs, defaults, groups }: { open: boolean; onClose: () => void; items: NavItem[]; hrefs: string[]; setHrefs: (v: string[]) => void; defaults: string[]; groups: NavGroup[] }) {
  const [pick, setPick] = useState("");
  const chosen = hrefs.map((h) => items.find((i) => i.href === h)).filter(Boolean) as NavItem[];
  const move = (i: number, d: number) => { const xs = [...hrefs]; const j = i + d; if (j < 0 || j >= xs.length) return; [xs[i], xs[j]] = [xs[j], xs[i]]; setHrefs(xs); };
  return (
    <Modal open={open} onClose={onClose} title="Manage quick actions">
      <div className="space-y-4">
        <p className="text-sm text-slate-500">Up to {MAX_QUICK} shortcuts, chosen from the side menu. They show in the top bar and on the dashboard. We prefilled common ones — change them any time.</p>
        <div className="space-y-1.5">
          {chosen.length === 0 && <p className="text-sm text-slate-500">No quick actions yet.</p>}
          {chosen.map((q, i) => (
            <div key={q.href} className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-white/10">
              <span className="flex-1">{q.label}</span>
              <button aria-label={`Move ${q.label} up`} disabled={i === 0} onClick={() => move(i, -1)} className="rounded px-1.5 text-slate-500 disabled:opacity-30">↑</button>
              <button aria-label={`Move ${q.label} down`} disabled={i === chosen.length - 1} onClick={() => move(i, 1)} className="rounded px-1.5 text-slate-500 disabled:opacity-30">↓</button>
              <button aria-label={`Remove ${q.label}`} onClick={() => setHrefs(hrefs.filter((h) => h !== q.href))} className="rounded p-1 text-red-500 hover:bg-red-50 dark:hover:bg-red-500/10"><X className="h-4 w-4" /></button>
            </div>
          ))}
        </div>
        <div className="flex gap-2">
          <select aria-label="Select a page" className="input flex-1" value={pick} onChange={(e) => setPick(e.target.value)}>
            <option value="">— Choose from the side menu —</option>
            {groups.map((g, gi) => (
              <optgroup key={gi} label={g.title || "Menu"}>
                {g.items.filter((i) => !hrefs.includes(i.href)).map((i) => <option key={i.href} value={i.href}>{i.label}</option>)}
              </optgroup>
            ))}
          </select>
          <Button disabled={!pick || hrefs.length >= MAX_QUICK} onClick={() => { setHrefs([...hrefs, pick]); setPick(""); }}>Add quick action</Button>
        </div>
        {hrefs.length >= MAX_QUICK && <p className="text-xs text-amber-600">That's the maximum of {MAX_QUICK}. Remove one to add another.</p>}
        <div className="flex justify-between">
          <button className="text-sm link" onClick={() => setHrefs(defaults)}>Reset to suggested</button>
          <Button variant="outline" onClick={onClose}>Done</Button>
        </div>
      </div>
    </Modal>
  );
}

export default function AppShell({ nav, children, portal, allow, favourites = [], quickActions = [] }: { nav: NavGroup[]; children: React.ReactNode; portal: string; allow?: (can: (c: string) => boolean, role: string) => boolean; favourites?: string[]; quickActions?: string[] }) {
  const { user, loading, logout, switchAccount, can } = useAuth();
  const router = useRouter();
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const [menuQ, setMenuQ] = useState("");
  const [favs, setFavs] = useStored<string[]>(`np-favs-${portal}`, favourites);
  const [shut, setShut] = useStored<Record<string, boolean>>(`np-sections-${portal}`, {});
  const [quickHrefs, setQuickHrefs] = useStored<string[]>(`np-quick-${portal}`, quickActions.slice(0, MAX_QUICK));
  const [managing, setManaging] = useState(false);
  const [panelHidden, setPanelHidden] = useStored<boolean>("np-panel-hidden", false);

  useEffect(() => { if (!loading && !user) router.replace(`/login?next=${encodeURIComponent(path)}`); }, [loading, user, router, path]);
  useEffect(() => { setOpen(false); }, [path]);
  // Keep the page you're on visible in the side panel (it's taller than most screens).
  const navRef = useRef<HTMLDivElement>(null);
  const fromPanel = useRef(false); // the page was chosen in the panel itself: leave the panel exactly where it is
  const [moreBelow, setMoreBelow] = useState(false);
  const measure = () => { const el = navRef.current; if (el) setMoreBelow(el.scrollTop + el.clientHeight < el.scrollHeight - 8); };
  useEffect(() => {
    const el = navRef.current;
    const item = el?.querySelector<HTMLElement>('[aria-current="page"]');
    if (el && item && !fromPanel.current) {
      // Opened some other way (directly, from a link or the back button): bring the current page's item fully into view.
      const box = el.getBoundingClientRect(), r = item.getBoundingClientRect();
      if (r.bottom <= box.top || r.top >= box.bottom) el.scrollTop += r.top - box.top - (box.height - r.height) / 2;
      else if (r.top < box.top) el.scrollTop -= box.top - r.top + 8;
      else if (r.bottom > box.bottom - 40) el.scrollTop += r.bottom - box.bottom + 48;
    }
    fromPanel.current = false;
    measure();
  }, [path, !!user]); // eslint-disable-line react-hooks/exhaustive-deps

  // Re-checking the sign-in in the background never takes the side panel away; only a first load waits here.
  if (!user) return <Loading label="Checking your session…" />;
  if ((allow && !allow(can, user.role)) || !canOpen(path, user)) {
    // This tab's account doesn't belong in this portal. Never show another portal's pages or slip into a
    // different portal: offer this account's own portal, or signing in here with the right account.
    return (
      <div className="mx-auto max-w-md px-4 py-24 text-center">
        <h1 className="text-2xl font-bold">This is the {portal}</h1>
        <p className="mt-2 text-slate-500">You're signed in here as <b>{user.full_name || user.email}</b> ({user.role_label}), which doesn't have access to it.</p>
        <div className="mt-6 flex flex-wrap justify-center gap-2">
          <Button onClick={() => { switchAccount(); router.replace(`/login?next=${encodeURIComponent(path)}`); }}>Sign in with a different account</Button>
          <Button variant="outline" href={homeFor(user)}>Go to my portal</Button>
        </div>
      </div>
    );
  }

  const allowed = (code?: string) => !code || code.split("|").some((c) => can(c));  // "a|b" = either permission
  const visible = nav.map((g) => ({ ...g, items: g.items.filter((i) => allowed(i.code)) })).filter((g) => g.items.length);
  // A page this account's role doesn't cover (typed address, old bookmark): say so clearly instead of showing errors.
  const all = nav.flatMap((g) => g.items);
  const root = all.reduce((r, i) => (i.href.length < r.length ? i.href : r), all[0]?.href ?? "/");
  // Menu links can carry ?period=… etc.: compare the page part only (otherwise a broader page's rule applied).
  const bare = (h: string) => h.split("?")[0];
  const page = all.filter((i) => path === bare(i.href) || (i.href !== root && path.startsWith(bare(i.href) + "/")))
    .sort((a, b) => bare(b.href).length - bare(a.href).length)[0];
  const blocked = !!page?.code && !allowed(page.code);
  const firstAllowed = visible[0]?.items[0];
  const collapsible = all.length > COLLAPSE_AT;
  const allVisible = visible.flatMap((g) => g.items);
  // Highlight only the closest menu item: on /admin/hotspot/routers/1, "Hotspot routers" and not also "Hotspot overview".
  const matches = (href: string) => path === href || (href.split("/").length > 2 && path.startsWith(href + "/"));
  const activeHref = allVisible.filter((i) => matches(i.href)).sort((a, b) => b.href.length - a.href.length)[0]?.href;
  const isActive = (href: string) => href === activeHref;
  const favGroup: NavGroup[] = collapsible && favs.length ? [{ title: "Quick Access", icon: Star,
    items: favs.map((h) => allVisible.find((i) => i.href === h)).filter(Boolean) as NavItem[] }].filter((g) => g.items.length) : [];
  const q = menuQ.trim().toLowerCase();
  const shown: NavGroup[] = q
    ? [{ title: "Results", items: allVisible.filter((i, idx, arr) => i.label.toLowerCase().includes(q) && arr.findIndex((x) => x.href === i.href) === idx) }]
    : [...(visible[0] && !visible[0].title ? [visible[0]] : []), ...favGroup, ...visible.filter((g, gi) => !(gi === 0 && !g.title))];
  const Sidebar = (
    <nav aria-label={`${portal} navigation`} className="flex h-full flex-col">
      <div className="flex h-16 items-center gap-2 px-5"><Link href="/" aria-label="NetPilot home"><Logo /></Link>
        <button type="button" onClick={() => setPanelHidden(true)} aria-label="Hide side panel" title="Hide side panel"
          className="ml-auto hidden rounded-lg p-1.5 text-navy-200 hover:bg-white/10 hover:text-white lg:block"><PanelLeftClose className="h-4 w-4" /></button></div>
      <p className="px-5 pb-2 text-xs font-semibold uppercase tracking-wider text-navy-200/70">{portal}</p>
      <div className="relative min-h-0 flex-1">
      <div ref={navRef} onScroll={measure} className={clsx("np-sidebar-scroll h-full overflow-y-auto px-3 pb-6", collapsible ? "space-y-1" : "space-y-5")}>
        {collapsible && (
          <div className="relative mb-2 px-1" data-no-edit-pause>
            <Search className="pointer-events-none absolute left-3.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-navy-300" />
            <input aria-label="Search menu" value={menuQ} onChange={(e) => setMenuQ(e.target.value)} placeholder="Search menu…"
              className="w-full rounded-lg border border-white/10 bg-white/5 py-1.5 pl-8 pr-2 text-sm text-white placeholder:text-navy-300 focus:border-electric-400 focus:outline-none" />
          </div>
        )}
        {shown.map((g, gi) => {
          const key = g.title || `g${gi}`;
          const hasActive = g.items.some((i) => isActive(i.href));
          // Quick Access starts open; every section (Quick Access included) folds and unfolds with its arrow.
          const folded = collapsible && !!g.title && !menuQ && (shut[key] ?? (g.title === "Quick Access" ? false : !hasActive));
          const GIcon = g.icon;
          return (
          <div key={key}>
            {g.title && (collapsible ? (
              <button type="button" onClick={() => setShut({ ...shut, [key]: !folded })} aria-expanded={!folded}
                className={clsx("flex w-full items-center gap-3 rounded-xl px-3 py-2 text-left text-sm font-medium transition hover:bg-white/10",
                  hasActive ? "text-white" : "text-navy-100")}>
                {GIcon ? <GIcon className="h-4 w-4 shrink-0" /> : <span className="h-4 w-4" />}
                <span className="flex-1">{g.title}</span>
                <span className="text-[10px] text-navy-300">{g.items.length}</span>
                <ChevronRight className={clsx("h-3.5 w-3.5 shrink-0 transition-transform", !folded && "rotate-90")} />
              </button>
            ) : <p className="mb-1 px-3 text-[11px] font-semibold uppercase tracking-wider text-navy-300/60">{g.title}</p>)}
            {!folded && <div className={clsx(collapsible && g.title && "ml-3 border-l border-white/10 pl-2")}>
            {g.items.map((i) => {
              const active = isActive(i.href);
              // A link into a different portal opens in a new tab, so this portal (and its side panel) stays put.
              const elsewhere = STAFF_ROLES.includes(user.role) && !!areaOf(i.href) && areaOf(i.href) !== areaOf(path);
              const fav = favs.includes(i.href);
              return (
                <div key={`${key}-${i.href}-${i.label}`} className="group relative">
                <Link href={i.href} aria-current={active ? "page" : undefined} onClick={() => { fromPanel.current = true; setOpen(false); }}
                  target={elsewhere ? "_blank" : undefined} rel={elsewhere ? "noopener" : undefined}
                  title={elsewhere ? `Opens the ${portalFor(i.href)?.name ?? "AI Intelligence Centre"} in a new tab` : undefined}
                  className={clsx("flex items-center gap-3 rounded-xl px-3 font-medium transition", collapsible && g.title ? "py-1.5 text-[13px]" : "py-2 text-sm",
                    active ? "bg-electric-500 text-white shadow" : "text-navy-100 hover:bg-white/10 hover:text-white")}>
                  <i.icon className="h-4 w-4 shrink-0" /><span className="flex-1 pr-4">{i.label}</span>
                  {elsewhere && <ExternalLink aria-label="opens in a new tab" className="h-3.5 w-3.5 shrink-0 opacity-60" />}
                </Link>
                {collapsible && <button type="button" aria-label={fav ? `Remove ${i.label} from Quick Access` : `Add ${i.label} to Quick Access`}
                  onClick={() => setFavs(fav ? favs.filter((f) => f !== i.href) : [...favs, i.href])}
                  className={clsx("absolute right-1.5 top-1/2 -translate-y-1/2 rounded p-0.5", fav ? "text-amber-300" : "text-navy-300 opacity-0 group-hover:opacity-100 focus:opacity-100")}>
                  <Star className="h-3 w-3" fill={fav ? "currentColor" : "none"} />
                </button>}
                </div>
              );
            })}
            </div>}
          </div>
          );
        })}
      </div>
      {moreBelow && <div aria-hidden className="pointer-events-none absolute inset-x-0 bottom-0 h-10 bg-gradient-to-t from-navy-800 to-transparent dark:from-navy-900" />}
      </div>
    </nav>
  );

  const navItems = visible.flatMap((g) => g.items);
  const quick = quickHrefs.map((h) => navItems.find((i) => i.href === h)).filter(Boolean).slice(0, MAX_QUICK) as NavItem[];
  return (
    <QuickContext.Provider value={{ items: navItems, quick, manage: () => setManaging(true) }}>
    <QuickActionsManager open={managing} onClose={() => setManaging(false)} items={navItems} hrefs={quickHrefs.filter((h) => navItems.some((i) => i.href === h))}
      setHrefs={(v) => setQuickHrefs(v.slice(0, MAX_QUICK))} defaults={quickActions.filter((h) => navItems.some((i) => i.href === h)).slice(0, MAX_QUICK)} groups={visible} />
    <div className={clsx("min-h-screen transition-[padding] duration-200", panelHidden ? "lg:pl-0" : "lg:pl-64")}>
      <aside aria-hidden={panelHidden} className={clsx("fixed inset-y-0 left-0 z-30 hidden w-64 bg-navy-800 transition-transform duration-200 lg:block dark:bg-navy-900",
        panelHidden && "-translate-x-full")} {...(panelHidden ? { inert: "" as any } : {})}>{Sidebar}</aside>
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-navy-950/60" onClick={() => setOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-72 bg-navy-800">{Sidebar}<button aria-label="Close menu" onClick={() => setOpen(false)} className="absolute right-3 top-4 text-white"><X /></button></aside>
        </div>
      )}
      <header className="sticky top-0 z-20 flex h-16 items-center gap-3 border-b border-slate-200 bg-white/85 px-4 backdrop-blur dark:border-white/10 dark:bg-navy-950/85 sm:px-6">
        <button aria-label="Open menu" className="rounded-lg p-2 lg:hidden" onClick={() => setOpen(true)}><Menu className="h-5 w-5" /></button>
        <button type="button" onClick={() => setPanelHidden(!panelHidden)} aria-label={panelHidden ? "Show side panel" : "Hide side panel"} aria-pressed={!panelHidden}
          title={panelHidden ? "Show side panel" : "Hide side panel"} data-testid="panel-toggle"
          className="hidden rounded-lg p-2 text-slate-500 hover:bg-slate-100 lg:block dark:hover:bg-white/5">
          {panelHidden ? <PanelLeftOpen className="h-5 w-5" /> : <PanelLeftClose className="h-5 w-5" />}</button>
        {user.permissions.length > 0 ? <GlobalSearch pages={allVisible} /> : <div className="flex-1" />}
        <div className="ml-auto flex items-center gap-1">
          {user.is_demo && <span className="mr-2 hidden rounded-full bg-violet-100 px-2.5 py-1 text-xs font-medium text-violet-700 sm:inline dark:bg-violet-500/15 dark:text-violet-300">Demo account</span>}
          {quickActions.length > 0 && <QuickActionsMenu />}
          <LiveIndicator />
          <MoneyEye />
          <ThemeSwitcher />
          <NotificationBell />
          <Link href={accountHref(path)} className="ml-1 hidden items-center gap-2 rounded-xl px-2 py-1.5 hover:bg-slate-100 sm:flex dark:hover:bg-white/5">
            <span className="flex h-8 w-8 items-center justify-center rounded-full bg-electric-500 text-sm font-bold text-white">{(user.first_name || user.email)[0].toUpperCase()}</span>
            <span className="text-left leading-tight"><span className="block text-sm font-semibold">{user.full_name || user.email}</span><span className="block text-xs text-slate-500">{user.role_label}</span></span>
          </Link>
          <button onClick={async () => { await logout(); router.push("/login"); }} aria-label="Sign out" className="rounded-xl p-2 text-slate-500 hover:bg-slate-100 dark:hover:bg-white/5"><LogOut className="h-5 w-5" /></button>
        </div>
      </header>
      <main className="mx-auto max-w-7xl p-4 sm:p-6 lg:p-8" onClickCapture={(e) => {
        // A link inside a page that leads into another portal opens in a new tab (staff), so this portal and its side
        // panel stay where they are — the same rule as the side panel.
        if (!STAFF_ROLES.includes(user.role) || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        const a = (e.target as HTMLElement).closest?.("a[href]") as HTMLAnchorElement | null;
        const href = a?.getAttribute("href") || "";
        if (!a || a.target === "_blank" || !href.startsWith("/") || href.startsWith("//")) return;
        const to = areaOf(href);
        if (to && to !== areaOf(path)) { e.preventDefault(); e.stopPropagation(); window.open(href, "_blank", "noopener"); }
      }}>{STAFF_ROLES.includes(user.role) && <HotspotPauseBanner />}{blocked ? (
            <div className="mx-auto max-w-md py-16 text-center">
              <h1 className="text-xl font-bold">{page!.label} isn't part of your role</h1>
              <p className="mt-2 text-sm text-slate-500">You're signed in as <b>{user.full_name || user.email}</b> ({user.role_label}). Ask an administrator if you need access.</p>
              {firstAllowed && <Button className="mt-6" href={firstAllowed.href}>Go to {firstAllowed.label}</Button>}
            </div>) : children}</main>
    </div>
    </QuickContext.Provider>
  );
}
