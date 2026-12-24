"use client";
import clsx from "clsx";
import { AlertTriangle, CheckCircle2, ChevronLeft, ChevronRight, Copy, Eye, EyeOff, Info, Loader2, X } from "lucide-react";
import Link from "next/link";
import { createContext, isValidElement, useCallback, useContext, useEffect, useRef, useState } from "react";
import { MoneyText, date, dt, title as titleCase } from "@/lib/format";
import { useHideMoney } from "@/lib/hideMoney";
import { useSecretsShown } from "@/lib/secrets";

/* ---------------------------------------------------------------- Button */
type BtnProps = React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger" | "outline";
  size?: "sm" | "md" | "lg";
  loading?: boolean;
  href?: string;
};
export function Button({ variant = "primary", size = "md", loading, className, children, href, disabled, onClick, ...rest }: BtnProps) {
  // Async click handlers: the button waits (no double submissions) and a failure is shown instead of vanishing.
  const [running, setRunning] = useState(false);
  const toast = useContext(ToastCtx);
  const handle = onClick && ((e: React.MouseEvent<HTMLButtonElement>) => {
    const r: any = (onClick as any)(e);
    if (r && typeof r.then === "function") {
      setRunning(true);
      r.catch((x: any) => toast(x?.message || "Something went wrong — please try again.", "error")).finally(() => setRunning(false));
    }
  });
  const cls = clsx(
    "inline-flex items-center justify-center gap-2 rounded-xl font-semibold transition disabled:cursor-not-allowed disabled:opacity-50",
    { sm: "px-3 py-1.5 text-xs", md: "px-4 py-2.5 text-sm", lg: "px-6 py-3.5 text-base" }[size],
    {
      primary: "bg-electric-500 text-white shadow-sm hover:bg-electric-600",
      secondary: "bg-navy-800 text-white hover:bg-navy-700 dark:bg-white/10 dark:hover:bg-white/20",
      outline: "border border-slate-300 bg-white text-navy-800 hover:border-electric-400 hover:text-electric-600 dark:border-white/15 dark:bg-transparent dark:text-white",
      ghost: "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-white/5",
      danger: "bg-red-600 text-white hover:bg-red-700",
    }[variant],
    className,
  );
  const content = (<>{(loading || running) && <Loader2 className="h-4 w-4 animate-spin" />}{children}</>);
  if (href) return <Link href={href} className={cls}>{content}</Link>;
  return <button className={cls} disabled={disabled || loading || running} onClick={handle} {...rest}>{content}</button>;
}

/* ---------------------------------------------------------------- Card / layout */
export function Card({ className, children, title, action, subtitle }: { className?: string; children?: React.ReactNode; title?: React.ReactNode; action?: React.ReactNode; subtitle?: React.ReactNode }) {
  return (
    <section className={clsx("card np-pad", className)}>
      {(title || action) && (
        <header className="mb-4 flex items-start justify-between gap-3">
          <div>
            {title && <h3 className="text-base font-semibold">{title}</h3>}
            {subtitle && <p className="mt-0.5 text-sm text-slate-500">{subtitle}</p>}
          </div>
          {action}
        </header>
      )}
      {children}
    </section>
  );
}

export function PageHeader({ title, subtitle, actions, back }: { title: React.ReactNode; subtitle?: React.ReactNode; actions?: React.ReactNode; back?: string }) {
  return (
    <div className="mb-6 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
      <div>
        {back && <Link href={back} className="mb-2 inline-flex items-center gap-1 text-sm text-slate-500 hover:text-electric-600"><ChevronLeft className="h-4 w-4" />Back</Link>}
        <h1 className="text-2xl font-bold sm:text-3xl">{title}</h1>
        {subtitle && <p className="mt-1 text-slate-500">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

/** A figure on a tile. Money figures (shown as "KES …") get an eye: it hides or shows every amount on every page. */
export function Stat({ label, value, hint, icon: Icon, tone = "blue", eye }: { label: string; value: React.ReactNode; hint?: React.ReactNode; icon?: any; tone?: "blue" | "green" | "amber" | "red" | "slate"; eye?: boolean }) {
  const isMoney = eye ?? ((typeof value === "string" && value.startsWith("KES")) || (isValidElement(value) && value.type === MoneyText));
  const { hidden, toggle } = useHideMoney();
  return (
    <div className="card np-stat relative flex h-full items-start gap-4" data-tone={tone}>
      {Icon && <div className="np-stat-icon rounded-xl p-2.5"><Icon className="h-5 w-5" /></div>}
      <div className="min-w-0">
        <p className="np-stat-label text-sm">{label}</p>
        <p className="np-stat-value mt-1 truncate text-2xl font-bold">{value}</p>
        {hint && <p className="np-stat-hint mt-1 text-xs">{hint}</p>}
      </div>
      {isMoney && <button type="button" onClick={(e) => { e.preventDefault(); e.stopPropagation(); toggle(); }} data-money-eye
        aria-label={hidden ? `Show ${label.toLowerCase()}` : `Hide ${label.toLowerCase()}`} title={hidden ? "Show all amounts" : "Hide all amounts"}
        className="np-stat-eye absolute right-3 top-3 rounded-lg p-1.5 hover:bg-black/5 dark:hover:bg-white/10">
        {hidden ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}</button>}
    </div>
  );
}

/* ---------------------------------------------------------------- Badge */
const STATUS_TONE: Record<string, string> = {
  active: "green", online: "green", completed: "green", paid: "green", verified: "green", published: "green", resolved: "green", approved: "green", pass: "green", delivered: "green", synced: "green", ok: "green", applied: "green", succeeded: "green", hired: "green", rewarded: "green", operational: "green", live: "green",
  pending: "amber", processing: "amber", grace: "amber", degraded: "amber", warning: "amber", warn: "amber", open: "amber", assigned: "amber", in_progress: "amber", scheduled: "amber", pending_approval: "amber", pending_review: "amber", limited: "amber", awaiting_customer: "amber", pending_installation: "amber", investigating: "amber", shortlisted: "amber", shipped: "amber",
  suspended: "red", offline: "red", failed: "red", expired: "red", critical: "red", rejected: "red", fail: "red", cancelled: "red", escalated: "red", flagged: "red", error: "red", major: "red", timeout: "red", disputed: "red", rolled_back: "red",
  simulated: "violet", demo: "violet",
};
export function Badge({ children, tone, className }: { children: React.ReactNode; tone?: string; className?: string }) {
  const t = tone || STATUS_TONE[String(children).toLowerCase()] || "slate";
  const map: Record<string, string> = {
    green: "bg-emerald-50 text-emerald-700 ring-emerald-600/20 dark:bg-emerald-500/10 dark:text-emerald-300",
    amber: "bg-amber-50 text-amber-700 ring-amber-600/20 dark:bg-amber-500/10 dark:text-amber-300",
    red: "bg-red-50 text-red-700 ring-red-600/20 dark:bg-red-500/10 dark:text-red-300",
    blue: "bg-electric-50 text-electric-700 ring-electric-600/20 dark:bg-electric-500/10 dark:text-electric-300",
    violet: "bg-violet-50 text-violet-700 ring-violet-600/20 dark:bg-violet-500/10 dark:text-violet-300",
    slate: "bg-slate-100 text-slate-700 ring-slate-500/20 dark:bg-white/5 dark:text-slate-300",
  };
  return <span className={clsx("inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset", map[t], className)}>{typeof children === "string" ? titleCase(children) : children}</span>;
}

/** Shown wherever data may be simulated — the spec forbids presenting demo data as real. */
export function DemoBadge({ show = true, label = "Demo data" }: { show?: boolean; label?: string }) {
  if (!show) return null;
  return <Badge tone="violet" className="gap-1"><Info className="h-3 w-3" />{label}</Badge>;
}

/* ---------------------------------------------------------------- Forms */
export function Field({ label, error, hint, children, className }: { label?: string; error?: string; hint?: string; children: React.ReactNode; className?: string }) {
  return (
    <label className={clsx("block", className)}>
      {label && <span className="label">{label}</span>}
      {children}
      {hint && !error && <span className="mt-1 block text-xs text-slate-500">{hint}</span>}
      {error && <span className="mt-1 block text-xs text-red-600">{error}</span>}
    </label>
  );
}
export function Input(p: React.InputHTMLAttributes<HTMLInputElement>) {
  if (p.type !== "password") return <input {...p} className={clsx("input", p.className)} />;
  return <PasswordInput {...p} />;
}

/** Eye button shared by every password box and shown secret: one click shows or hides all of them. */
export function SecretEye({ className }: { className?: string }) {
  const [shown, toggle] = useSecretsShown();
  return (
    <button type="button" onClick={(e) => { e.preventDefault(); toggle(); }} data-secret-eye aria-pressed={shown}
      aria-label={shown ? "Hide passwords" : "Show passwords"} title={shown ? "Hide passwords" : "Show passwords (hides again after a minute)"}
      className={clsx("rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-white/10 dark:hover:text-white", className)}>
      {shown ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
    </button>
  );
}

function PasswordInput({ className, ...p }: React.InputHTMLAttributes<HTMLInputElement>) {
  const [shown] = useSecretsShown();
  const width = (className || "").split(/\s+/).filter((c) => /^(flex-1|w-|max-w-|min-w-|grow)/.test(c));
  return (
    <span className={clsx("relative block", width.length ? width : "w-full")}>
      <input {...p} type={shown ? "text" : "password"} autoComplete={p.autoComplete ?? "new-password"} spellCheck={false}
        className={clsx("input pr-10", className)} />
      <SecretEye className="absolute right-1.5 top-1/2 -translate-y-1/2" />
    </span>
  );
}

/** Hides the passwords and keys inside a setup script or command until the eye is clicked. Copy/Download
 *  buttons next to it still use the real text. */
const SECRET_IN_SCRIPT = /((?:password|passphrase|secret|api[-_]?key|token|psk)\s*=\s*)("(?:[^"\\]|\\.)*"|'[^']*'|[^\s"';\\]+)/gi;
export function maskScript(text: string) {
  return (text || "").replace(SECRET_IN_SCRIPT, (_m, k) => `${k}••••••••`).replace(/(\/install\/)([A-Za-z0-9_\-:.]{8,})/g, "$1••••••••");
}
export function SecretScript({ text, className }: { text?: string | null; className?: string }) {
  const [shown] = useSecretsShown();
  const masked = maskScript(text || "");
  const hasSecret = masked !== (text || "");
  return (
    <div className="relative">
      <pre className={className} data-secret-script>{shown || !hasSecret ? text : masked}</pre>
      {hasSecret && <div className="absolute right-2 top-2 flex items-center gap-1 rounded-lg bg-white/90 px-1 text-xs text-slate-600 shadow dark:bg-navy-900/90 dark:text-slate-300">
        <span className="pl-1">{shown ? "Passwords shown" : "Passwords hidden"}</span><SecretEye /></div>}
    </div>
  );
}

/** A password or key NetPilot shows you (new login details, PPPoE password, a key shown once): dots until the
 *  eye is clicked, with a Copy button that works either way. */
export function Secret({ value, className }: { value?: string | null; className?: string }) {
  const [shown] = useSecretsShown();
  const toast = useContext(ToastCtx);
  if (!value) return <span className={className}>—</span>;
  return (
    <span className={clsx("inline-flex max-w-full items-center gap-1 align-middle", className)}>
      <span className="break-all font-mono" data-secret>{shown ? value : "•".repeat(Math.min(12, Math.max(8, value.length)))}</span>
      <SecretEye />
      <button type="button" aria-label="Copy" title="Copy" onClick={(e) => { e.preventDefault(); navigator.clipboard?.writeText(value); toast?.("Copied", "success"); }}
        className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-white/10 dark:hover:text-white"><Copy className="h-4 w-4" /></button>
    </span>
  );
}
export const Textarea = (p: React.TextareaHTMLAttributes<HTMLTextAreaElement>) => <textarea rows={4} {...p} className={clsx("input", p.className)} />;
export function Select({ options, placeholder, ...p }: React.SelectHTMLAttributes<HTMLSelectElement> & { options: (string | { value: any; label: string })[]; placeholder?: string }) {
  return (
    <select {...p} className={clsx("input", p.className)}>
      {placeholder !== undefined && <option value="">{placeholder}</option>}
      {options.map((o) => typeof o === "string" ? <option key={o} value={o}>{titleCase(o)}</option> : <option key={String(o.value)} value={o.value}>{o.label}</option>)}
    </select>
  );
}

export function Alert({ tone = "info", children, className }: { tone?: "info" | "success" | "warning" | "error"; children: React.ReactNode; className?: string }) {
  const Icon = tone === "success" ? CheckCircle2 : tone === "info" ? Info : AlertTriangle;
  const cls = { info: "bg-electric-50 text-electric-800 border-electric-200 dark:bg-electric-500/10 dark:text-electric-200 dark:border-electric-500/30", success: "bg-emerald-50 text-emerald-800 border-emerald-200 dark:bg-emerald-500/10 dark:text-emerald-200", warning: "bg-amber-50 text-amber-800 border-amber-200 dark:bg-amber-500/10 dark:text-amber-200", error: "bg-red-50 text-red-800 border-red-200 dark:bg-red-500/10 dark:text-red-200" }[tone];
  return <div role={tone === "error" ? "alert" : "status"} className={clsx("flex gap-3 rounded-xl border p-3.5 text-sm", cls, className)}><Icon className="mt-0.5 h-4 w-4 shrink-0" /><div>{children}</div></div>;
}

export const Spinner = ({ className }: { className?: string }) => <Loader2 className={clsx("h-5 w-5 animate-spin text-electric-500", className)} />;
export const Loading = ({ label = "Loading…" }: { label?: string }) => <div className="flex items-center justify-center gap-2 py-16 text-sm text-slate-500"><Spinner />{label}</div>;

export function Empty({ title, children, action, icon: Icon }: { title: string; children?: React.ReactNode; action?: React.ReactNode; icon?: any }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-slate-300 px-6 py-14 text-center dark:border-white/10">
      {Icon && <Icon className="mb-3 h-8 w-8 text-slate-400" />}
      <p className="font-semibold text-navy-800 dark:text-white">{title}</p>
      {children && <p className="mt-1 max-w-md text-sm text-slate-500">{children}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function ErrorState({ error, retry }: { error: any; retry?: () => void }) {
  return <Alert tone="error">{error?.status === 403 ? "You don't have permission to view this." : error?.status === 404 ? "This item wasn't found, or it isn't part of your work." : error?.message || "Something went wrong."}{retry && <button onClick={retry} className="ml-2 underline">Retry</button>}</Alert>;
}

/* ---------------------------------------------------------------- Modal */
export function Modal({ open, onClose, title, children, wide }: { open: boolean; onClose: () => void; title: string; children: React.ReactNode; wide?: boolean }) {
  useEffect(() => {
    if (!open) return;
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [open, onClose]);
  // Put the cursor in the first box when a form opens, so typing goes straight in (not to the button behind).
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const t = setTimeout(() => {
      const el = box.current;
      if (!el || el.contains(document.activeElement)) return;
      el.querySelector<HTMLElement>("input:not([type=hidden]):not([type=checkbox]):not([type=file]):not([disabled]), textarea, select")?.focus();
    }, 30);
    return () => clearTimeout(t);
  }, [open]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-navy-950/60 p-0 backdrop-blur-sm sm:items-center sm:p-4" onClick={onClose}>
      <div ref={box} role="dialog" aria-modal="true" aria-label={title} onClick={(e) => e.stopPropagation()}
        className={clsx("card max-h-[92vh] w-full overflow-y-auto rounded-b-none p-6 sm:rounded-2xl", wide ? "sm:max-w-3xl" : "sm:max-w-lg")}>
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-lg font-semibold">{title}</h2>
          <button onClick={onClose} aria-label="Close" className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 dark:hover:bg-white/5"><X className="h-5 w-5" /></button>
        </div>
        {children}
      </div>
    </div>
  );
}

/* ---------------------------------------------------------------- Tabs */
export function Tabs({ tabs, value, onChange }: { tabs: { value: string; label: React.ReactNode }[]; value: string; onChange: (v: string) => void }) {
  return (
    <div role="tablist" className="mb-5 flex gap-1 overflow-x-auto rounded-xl bg-slate-100 p-1 dark:bg-white/5">
      {tabs.map((t) => (
        <button key={t.value} role="tab" aria-selected={value === t.value} onClick={() => onChange(t.value)}
          className={clsx("whitespace-nowrap rounded-lg px-3.5 py-2 text-sm font-medium transition", value === t.value ? "bg-white text-navy-800 shadow-sm dark:bg-charcoal-800 dark:text-white" : "text-slate-500 hover:text-navy-800 dark:hover:text-white")}>{t.label}</button>
      ))}
    </div>
  );
}

/* ---------------------------------------------------------------- Table */
export type Column<T> = { key: string; label: string; render?: (row: T) => React.ReactNode; className?: string };
const HIDDEN_KEYS = /(^id$|^pk$|_id$|^public_id$|hash|password|secret|token|^is_demo$|^_)/i;
const DATE_KEY = /(_at|_on|^date|_date|expires|starts|ends)$/i;

function plainValue(key: string, v: any): React.ReactNode {
  if (v === null || v === undefined || v === "") return <span className="text-slate-400">—</span>;
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (typeof v === "string" && DATE_KEY.test(key) && /^\d{4}-\d{2}-\d{2}/.test(v)) {
    const d = new Date(v);
    if (!isNaN(d.getTime())) return v.length > 10 ? dt(v) : date(v);
  }
  if (Array.isArray(v)) return v.length ? v.map((x) => (typeof x === "object" ? (x?.name ?? x?.label ?? JSON.stringify(x)) : String(x))).join(", ") : <span className="text-slate-400">none</span>;
  if (typeof v === "object") {
    const name = v.name ?? v.label ?? v.title ?? v.display_name;
    return name ? String(name) : <span className="font-mono text-xs">{JSON.stringify(v).slice(0, 300)}</span>;
  }
  return String(v);
}

/** Everything about one row: the table's own columns first, then the record's other details. */
export function RowDetails<T>({ row, columns, actions }: { row: T; columns: Column<T>[]; actions?: React.ReactNode }) {
  const shown = new Set(columns.map((c) => c.key));
  const rest = Object.entries(row as any).filter(([k, v]) => !shown.has(k) && !HIDDEN_KEYS.test(k) && !(v && typeof v === "object" && !Array.isArray(v) && Object.keys(v).length > 8));
  return (
    <div>
      <dl className="grid gap-x-6 gap-y-3 sm:grid-cols-2">
        {columns.filter((c) => c.label && c.key !== "_actions").map((c) => (
          <div key={c.key} className="min-w-0">
            <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">{c.label}</dt>
            <dd className="mt-0.5 break-words text-sm">{c.render ? c.render(row) : plainValue(c.key, (row as any)[c.key])}</dd>
          </div>
        ))}
        {rest.map(([k, v]) => (
          <div key={k} className="min-w-0">
            <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">{titleCase(k)}</dt>
            <dd className="mt-0.5 break-words text-sm">{plainValue(k, v)}</dd>
          </div>
        ))}
      </dl>
      {actions && <div className="mt-5 flex flex-wrap gap-2 border-t border-slate-100 pt-4 dark:border-white/10">{actions}</div>}
    </div>
  );
}

const INTERACTIVE = "a,button,input,select,textarea,label,summary,[role=button],[role=link],[contenteditable=true],[data-no-row-click]";

/** A table. Clicking a row opens it (onRowClick) or, by default, shows all its details — so every row responds.
 *  Buttons, links and form controls inside a row keep doing only their own job. */
export function Table<T extends { id?: any }>({ columns, rows, onRowClick, empty = "No records yet.", detailTitle, detailActions, noDetails }: {
  columns: Column<T>[]; rows: T[]; onRowClick?: (r: T) => void; empty?: string;
  detailTitle?: (r: T) => React.ReactNode; detailActions?: (r: T, close: () => void) => React.ReactNode; noDetails?: boolean;
}) {
  const [open, setOpen] = useState<T | null>(null);
  if (!rows.length) return <Empty title={empty} />;
  const clickable = !!onRowClick || !noDetails;
  const activate = (r: T, e: React.MouseEvent | React.KeyboardEvent) => {
    const el = e.target as HTMLElement;
    if (el !== e.currentTarget && el.closest?.(INTERACTIVE)) return; // a button/link/field in the row does its own job
    if (window.getSelection?.()?.toString()) return; // selecting text to copy, not opening
    if (onRowClick) onRowClick(r); else if (!noDetails) setOpen(r);
  };
  const first = columns.find((c) => c.label);
  const heading = (r: T) => {
    if (detailTitle) return detailTitle(r);
    const v = (r as any).name ?? (r as any).title ?? (r as any).number ?? (r as any).reference ?? (r as any).display_name ?? (first ? (r as any)[first.key] : null);
    return typeof v === "string" || typeof v === "number" ? String(v) : "Details";
  };
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full text-sm">
        <thead><tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500 dark:border-white/10">
          {columns.map((c) => <th key={c.key} className={clsx("px-3 py-2.5 font-semibold", c.className)}>{c.label}</th>)}
        </tr></thead>
        <tbody className="divide-y divide-slate-100 dark:divide-white/5">
          {rows.map((r, i) => (
            <tr key={r.id ?? i} onClick={clickable ? (e) => activate(r, e) : undefined}
              tabIndex={clickable ? 0 : undefined} onKeyDown={clickable ? (e) => { if (e.key === "Enter" && e.target === e.currentTarget) activate(r, e); } : undefined}
              title={clickable && !onRowClick ? "Click for details" : undefined}
              className={clsx(clickable && "cursor-pointer hover:bg-slate-50 focus:bg-slate-50 focus:outline-none dark:hover:bg-white/5 dark:focus:bg-white/5")}>
              {columns.map((c) => <td key={c.key} className={clsx("px-3 py-3 align-top", c.className)}>{c.render ? c.render(r) : String((r as any)[c.key] ?? "—")}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
      {open && (
        <Modal open onClose={() => setOpen(null)} title={String(heading(open) ?? "Details")} wide>
          <RowDetails row={open} columns={columns} actions={detailActions?.(open, () => setOpen(null))} />
        </Modal>
      )}
    </div>
  );
}

export function Pagination({ page, count, pageSize = 25, onPage }: { page: number; count: number; pageSize?: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(count / pageSize));
  if (pages <= 1) return null;
  return (
    <div className="mt-4 flex items-center justify-between text-sm text-slate-500">
      <span>{count.toLocaleString()} records · page {page} of {pages}</span>
      <div className="flex gap-1">
        <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => onPage(page - 1)} aria-label="Previous page"><ChevronLeft className="h-4 w-4" /></Button>
        <Button size="sm" variant="outline" disabled={page >= pages} onClick={() => onPage(page + 1)} aria-label="Next page"><ChevronRight className="h-4 w-4" /></Button>
      </div>
    </div>
  );
}

/* ---------------------------------------------------------------- Toasts */
type Toast = { id: number; tone: "success" | "error" | "info"; text: string };
const ToastCtx = createContext<(text: string, tone?: Toast["tone"]) => void>(() => {});
export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const push = useCallback((text: string, tone: Toast["tone"] = "success") => {
    const id = Date.now() + Math.random();
    setItems((x) => [...x, { id, tone, text }]);
    setTimeout(() => setItems((x) => x.filter((t) => t.id !== id)), 4500);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div aria-live="polite" className="fixed bottom-4 right-4 z-[60] flex w-80 flex-col gap-2">
        {items.map((t) => <Alert key={t.id} tone={t.tone === "info" ? "info" : t.tone} className="shadow-card">{t.text}</Alert>)}
      </div>
    </ToastCtx.Provider>
  );
}
export const useToast = () => useContext(ToastCtx);
