"use client";
import { accountHref, canOpen, portalFor } from "@/lib/portals";
import clsx from "clsx";
import { Bell, ChevronRight, ExternalLink, LogOut, Menu, RefreshCw, Search, Star, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { useAutoRefresh } from "@/lib/hooks";
import { STAFF_ROLES, homeFor, useAuth } from "@/lib/auth";
import { Button, Loading } from "./ui";
import { Logo } from "./Logo";
import ThemeSwitcher from "./ThemeSwitcher";

/** Which area (with its own side panel) a link belongs to: a portal, or the AI Intelligence Centre. */
function areaOf(href: string) {
  const bare = href.split("?")[0];
  return portalFor(bare)?.prefix ?? (bare === "/ai" || bare.startsWith("/ai/") ? "/ai" : null);
}

export type NavItem = { href: string; label: string; icon: any; code?: string };
export type NavGroup = { title?: string; icon?: any; items: NavItem[] };

/** Big side panels (the admin one) fold into sections, like other ISP panels: menu search, favourites and sections
 *  that open and close. Small panels stay as plain lists. */
const COLLAPSE_AT = 25;
function useStored<T>(key: string, initial: T): [T, (v: T) => void] {
  const [v, setV] = useState<T>(initial);
  useEffect(() => { try { const s = localStorage.getItem(key); if (s) setV(JSON.parse(s)); } catch { /* private mode */ } }, [key]);
  const set = (nv: T) => { setV(nv); try { localStorage.setItem(key, JSON.stringify(nv)); } catch { /* private mode */ } };
  return [v, set];
}

function GlobalSearch() {
  const [q, setQ] = useState("");
  const [res, setRes] = useState<any[]>([]);
  const router = useRouter();
  useEffect(() => {
    if (q.length < 2) { setRes([]); return; }
    const t = setTimeout(() => api(`/core/search/?q=${encodeURIComponent(q)}`).then((d: any) => setRes(d.results)).catch(() => setRes([])), 250);
    return () => clearTimeout(t);
  }, [q]);
  return (
    <div className="relative hidden w-full max-w-md md:block" data-no-edit-pause>
      <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
      <input aria-label="Global search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search customers, payments, routers, tickets…" className="input pl-9" />
      {res.length > 0 && (
        <div className="card absolute left-0 right-0 top-12 z-40 max-h-80 overflow-y-auto p-1">
          {res.map((r, i) => (
            <button key={i} onClick={() => { setQ(""); router.push(r.url); }} className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-sm hover:bg-slate-50 dark:hover:bg-white/5">
              <span className="truncate">{r.label}</span><span className="ml-2 text-xs text-slate-400">{r.type}</span>
            </button>
          ))}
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

function NotificationBell() {
  const [count, setCount] = useState(0);
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<any[]>([]);
  useEffect(() => {
    const load = () => api("/notifications/inbox/unread_count/").then((d: any) => setCount(d.count)).catch(() => {});
    load();
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, []);
  const openPanel = async () => {
    setOpen(!open);
    if (!open) setItems((await api("/notifications/inbox/").catch(() => ({ results: [] }))).results);
  };
  return (
    <div className="relative">
      <button onClick={openPanel} aria-label={`Notifications (${count} unread)`} className="relative rounded-xl p-2 text-slate-500 hover:bg-slate-100 dark:hover:bg-white/5">
        <Bell className="h-5 w-5" />
        {count > 0 && <span className="absolute -right-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-red-500 px-1 text-[10px] font-bold text-white">{count}</span>}
      </button>
      {open && (
        <div className="card absolute right-0 top-12 z-40 w-80 p-2">
          <div className="flex items-center justify-between px-2 py-1">
            <p className="text-sm font-semibold">Notifications</p>
            <button className="text-xs link" onClick={async () => { await api("/notifications/inbox/mark_all_read/", { method: "POST" }); setCount(0); }}>Mark all read</button>
          </div>
          <div className="max-h-80 overflow-y-auto">
            {items.length === 0 ? <p className="p-4 text-center text-sm text-slate-500">You're all caught up.</p> : items.map((n) => (
              <div key={n.id} className={clsx("rounded-lg px-3 py-2 text-sm", !n.read_at && "bg-electric-50/60 dark:bg-electric-500/10")}>
                <p className="font-medium">{n.title}</p><p className="text-slate-500">{n.body}</p>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

export default function AppShell({ nav, children, portal, allow, favourites = [] }: { nav: NavGroup[]; children: React.ReactNode; portal: string; allow?: (can: (c: string) => boolean, role: string) => boolean; favourites?: string[] }) {
  const { user, loading, logout, switchAccount, can } = useAuth();
  const router = useRouter();
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const [menuQ, setMenuQ] = useState("");
  const [favs, setFavs] = useStored<string[]>(`np-favs-${portal}`, favourites);
  const [shut, setShut] = useStored<Record<string, boolean>>(`np-sections-${portal}`, {});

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
  const page = all.filter((i) => path === i.href || (i.href !== root && path.startsWith(i.href + "/")))
    .sort((a, b) => b.href.length - a.href.length)[0];
  const blocked = !!page?.code && !allowed(page.code);
  const firstAllowed = visible[0]?.items[0];
  const isActive = (href: string) => path === href || (href.split("/").length > 2 && path.startsWith(href + "/"));
  const collapsible = all.length > COLLAPSE_AT;
  const allVisible = visible.flatMap((g) => g.items);
  const favGroup: NavGroup[] = collapsible && favs.length ? [{ title: "Favourites", icon: Star,
    items: favs.map((h) => allVisible.find((i) => i.href === h)).filter(Boolean) as NavItem[] }].filter((g) => g.items.length) : [];
  const q = menuQ.trim().toLowerCase();
  const shown: NavGroup[] = q
    ? [{ title: "Results", items: allVisible.filter((i, idx, arr) => i.label.toLowerCase().includes(q) && arr.findIndex((x) => x.href === i.href) === idx) }]
    : [...(visible[0] && !visible[0].title ? [visible[0]] : []), ...favGroup, ...visible.filter((g, gi) => !(gi === 0 && !g.title))];
  const Sidebar = (
    <nav aria-label={`${portal} navigation`} className="flex h-full flex-col">
      <div className="flex h-16 items-center gap-2 px-5"><Link href="/" aria-label="NetPilot home"><Logo /></Link></div>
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
          const folded = collapsible && !!g.title && !menuQ && (shut[key] ?? !hasActive) && g.title !== "Favourites";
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
                {collapsible && <button type="button" aria-label={fav ? `Remove ${i.label} from favourites` : `Add ${i.label} to favourites`}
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

  return (
    <div className="min-h-screen lg:pl-64">
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 bg-navy-800 lg:block dark:bg-navy-900">{Sidebar}</aside>
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-navy-950/60" onClick={() => setOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-72 bg-navy-800">{Sidebar}<button aria-label="Close menu" onClick={() => setOpen(false)} className="absolute right-3 top-4 text-white"><X /></button></aside>
        </div>
      )}
      <header className="sticky top-0 z-20 flex h-16 items-center gap-3 border-b border-slate-200 bg-white/85 px-4 backdrop-blur dark:border-white/10 dark:bg-navy-950/85 sm:px-6">
        <button aria-label="Open menu" className="rounded-lg p-2 lg:hidden" onClick={() => setOpen(true)}><Menu className="h-5 w-5" /></button>
        {user.permissions.length > 0 ? <GlobalSearch /> : <div className="flex-1" />}
        <div className="ml-auto flex items-center gap-1">
          {user.is_demo && <span className="mr-2 hidden rounded-full bg-violet-100 px-2.5 py-1 text-xs font-medium text-violet-700 sm:inline dark:bg-violet-500/15 dark:text-violet-300">Demo account</span>}
          <LiveIndicator />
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
      }}>{blocked ? (
            <div className="mx-auto max-w-md py-16 text-center">
              <h1 className="text-xl font-bold">{page!.label} isn't part of your role</h1>
              <p className="mt-2 text-sm text-slate-500">You're signed in as <b>{user.full_name || user.email}</b> ({user.role_label}). Ask an administrator if you need access.</p>
              {firstAllowed && <Button className="mt-6" href={firstAllowed.href}>Go to {firstAllowed.label}</Button>}
            </div>) : children}</main>
    </div>
  );
}
