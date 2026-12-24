"use client";
import { confirmAction } from "@/components/Dialogs";
/**
 * Generic, fully-wired CRUD screen used across portals: search, filters, pagination,
 * create/edit forms with validation errors from the API, row actions and CSV/PDF export.
 * Every button calls a real backend endpoint.
 */
import { Download, Pencil, Plus, Search, Trash2 } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { ApiError, api, del, download, patch, post } from "@/lib/api";
import { dt, title as titleCase, toInput } from "@/lib/format";
import { REFRESH_EVENT } from "@/lib/hooks";
import { Alert, Badge, Button, Card, Column, DemoBadge, ErrorState, Field, Input, Loading, Modal, PageHeader, Pagination, Select, Table, Textarea, useToast } from "./ui";

export type FieldDef = {
  name: string; label?: string; type?: "text" | "number" | "email" | "textarea" | "select" | "checkbox" | "date" | "datetime-local" | "json" | "password" | "tel" | "customer" | "lines" | "payment" | "subscription" | "multi";
  options?: (string | { value: any; label: string })[]; optionsFrom?: { endpoint: string; label: string; value?: string };
  required?: boolean; hint?: string; placeholder?: string; createOnly?: boolean;
  tax?: boolean;  // "lines": also ask for a tax rate per line
};
export type RowAction<T> = { label: string; endpoint?: (row: T) => string; method?: "post" | "patch" | "delete"; body?: (row: T) => any; confirm?: string; show?: (row: T) => boolean; onClick?: (row: T) => void; prompt?: { field: string; label: string; optionsFrom?: { endpoint: string; label: string; value?: string }; when?: { field: string; label: string } } };

/** The small form a row action asks for: free text, or a pick-list loaded from the API, plus an optional date & time. */
function ActionPrompt({ prompt, onSubmit }: { prompt: NonNullable<RowAction<any>["prompt"]>; onSubmit: (values: Record<string, string>) => void }) {
  const [value, setValue] = useState("");
  const [when, setWhen] = useState(() => `${toInput(Date.now() + 864e5).slice(0, 10)}T09:00`);
  const [opts, setOpts] = useState<{ value: any; label: string }[] | null>(prompt.optionsFrom ? null : []);
  useEffect(() => {
    const src = prompt.optionsFrom;
    if (!src) return;
    api(src.endpoint).then((d: any) => setOpts((d.results ?? d).map((o: any) => ({ value: o[src.value || "id"], label: String(o[src.label] ?? o.id) }))))
      .catch(() => setOpts([]));
  }, [prompt.optionsFrom]);
  return (
    <form onSubmit={(e) => { e.preventDefault(); onSubmit({ [prompt.field]: value, ...(prompt.when ? { [prompt.when.field]: when } : {}) }); }} className="space-y-4">
      <Field label={prompt.label}>
        {prompt.optionsFrom
          ? (opts === null ? <Loading /> : opts.length
            ? <Select value={value} onChange={(e) => setValue(e.target.value)} required options={opts} placeholder="Choose…" />
            : <Alert tone="warning">Nothing to choose from yet.</Alert>)
          : <Textarea value={value} onChange={(e) => setValue(e.target.value)} required />}
      </Field>
      {prompt.when && <Field label={prompt.when.label}><Input type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} required /></Field>}
      <div className="flex justify-end"><Button type="submit" disabled={!value}>Confirm</Button></div>
    </form>
  );
}

type Props<T> = {
  title: string; subtitle?: string; endpoint: string; columns: Column<T>[]; fields?: FieldDef[];
  filters?: { name: string; label: string; options?: (string | { value: any; label: string })[]; optionsFrom?: { endpoint: string; label: string; value?: string } }[];
  canCreate?: boolean; canEdit?: boolean; canDelete?: boolean; actions?: RowAction<T>[];
  exportPath?: string; onRowClick?: (row: T) => void; createLabel?: string; extraHeader?: React.ReactNode; back?: string;
  defaults?: Record<string, any>; lookup?: string; createEndpoint?: string;
  /** Tick rows to act on several at once: renders the bar shown while some are ticked. */
  bulk?: (ids: any[], done: () => void) => React.ReactNode;
};

function FilterSelect({ f, value, onChange }: { f: NonNullable<Props<any>["filters"]>[number]; value: string; onChange: (v: string) => void }) {
  const [opts, setOpts] = useState<{ value: any; label: string }[]>([]);
  useEffect(() => {
    if (!f.optionsFrom) return;
    api(f.optionsFrom.endpoint + (f.optionsFrom.endpoint.includes("?") ? "&" : "?") + "page_size=200")
      .then((d: any) => setOpts((d.results ?? d).map((o: any) => ({ value: o[f.optionsFrom!.value || "id"], label: String(o[f.optionsFrom!.label] ?? o.id) }))))
      .catch(() => setOpts([]));
  }, [f.optionsFrom?.endpoint]);  // eslint-disable-line react-hooks/exhaustive-deps
  return <Select aria-label={f.label} className="md:w-48" value={value} placeholder={`${f.label}: all`} options={f.options ?? opts} onChange={(e) => onChange(e.target.value)} />;
}

/** "More ▾" menu for row buttons. Drawn with fixed position so a scrolling table can't cut it off. */
function RowMenu({ items }: { items: { label: string; onClick: () => void }[] }) {
  const [at, setAt] = useState<{ top: number; right: number } | null>(null);
  useEffect(() => {
    if (!at) return;
    const opened = Date.now();
    const close = () => { if (Date.now() - opened > 400) setAt(null); };  // the tap itself can scroll the button into view
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    return () => { window.removeEventListener("scroll", close, true); window.removeEventListener("resize", close); };
  }, [at]);
  return (<>
    <Button size="sm" variant="outline" aria-haspopup="menu" aria-expanded={!!at}
      onClick={(e) => { const r = (e.currentTarget as HTMLElement).getBoundingClientRect(); setAt(at ? null : { top: r.bottom + 4, right: window.innerWidth - r.right }); }}>More ▾</Button>
    {at && <>
      <div className="fixed inset-0 z-40" onClick={() => setAt(null)} />
      <div role="menu" className="fixed z-50 min-w-[11rem] rounded-xl border border-slate-200 bg-white py-1 text-left shadow-lg dark:border-white/10 dark:bg-slate-900" style={{ top: at.top, right: at.right }}>
        {items.map((it) => <button key={it.label} role="menuitem" type="button" className="block w-full px-3 py-2 text-left text-sm hover:bg-slate-100 dark:hover:bg-white/5"
          onClick={() => { setAt(null); it.onClick(); }}>{it.label}</button>)}
      </div></>}
  </>);
}

/** Tick boxes: several choices from a fixed list or from the server (e.g. routers). Stores a list of values. */
function MultiPick({ def, value, onChange }: { def: FieldDef; value: any; onChange: (v: any[]) => void }) {
  const [opts, setOpts] = useState<{ value: any; label: string }[] | null>(def.optionsFrom ? null : []);
  useEffect(() => {
    if (!def.optionsFrom) return;
    api(def.optionsFrom.endpoint + (def.optionsFrom.endpoint.includes("?") ? "&" : "?") + "page_size=200")
      .then((d: any) => setOpts((d.results ?? d).map((o: any) => ({ value: o[def.optionsFrom!.value || "id"], label: String(o[def.optionsFrom!.label] ?? o.id) }))))
      .catch(() => setOpts([]));
  }, [def.optionsFrom?.endpoint]);  // eslint-disable-line react-hooks/exhaustive-deps
  const list = def.options ? def.options.map((o) => (typeof o === "string" ? { value: o, label: titleCase(o) } : o)) : opts;
  const cur: any[] = Array.isArray(value) ? value : [];
  if (list === null) return <p className="py-1 text-sm text-slate-400">Loading…</p>;
  if (!list.length) return <p className="py-1 text-sm text-slate-400">Nothing to choose yet.</p>;
  return (
    <div className="flex max-h-40 flex-wrap gap-x-4 gap-y-2 overflow-y-auto py-1" role="group" aria-label={def.label || titleCase(def.name)}>
      {list.map((o) => <label key={String(o.value)} className="flex items-center gap-2 text-sm"><input type="checkbox" className="h-4 w-4" checked={cur.includes(o.value)}
        onChange={(e) => onChange(e.target.checked ? [...cur, o.value] : cur.filter((x) => x !== o.value))} />{o.label}</label>)}
    </div>);
}

function OptionsSelect({ def, value, onChange }: { def: FieldDef; value: any; onChange: (v: any) => void }) {
  const [opts, setOpts] = useState<{ value: any; label: string }[]>([]);
  useEffect(() => {
    if (!def.optionsFrom) return;
    api(def.optionsFrom.endpoint + (def.optionsFrom.endpoint.includes("?") ? "&" : "?") + "page_size=200")
      .then((d: any) => setOpts((d.results ?? d).map((o: any) => ({ value: o[def.optionsFrom!.value || "id"], label: String(o[def.optionsFrom!.label] ?? o.id) }))))
      .catch(() => setOpts([]));
  }, [def.optionsFrom]);
  return <Select value={value ?? ""} onChange={(e) => onChange(e.target.value || null)} options={def.options ?? opts} placeholder="Select…" required={def.required} />;
}

/** Find a customer by account number, name or phone instead of typing an internal ID. */
/** Items of a quote or invoice: one row each (description, quantity, price, optional tax), with the total. */
function LinesEditor({ value, onChange, tax }: { value: any; onChange: (v: any[]) => void; tax?: boolean }) {
  const rows: any[] = Array.isArray(value) && value.length ? value : [{ description: "", quantity: 1, unit_price: "", ...(tax ? { tax_rate: 0 } : {}) }];
  const put = (i: number, k: string, v: any) => onChange(rows.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  const n = (v: any) => Number(v) || 0;
  const total = rows.reduce((t, r) => t + n(r.quantity) * n(r.unit_price) * (1 + (tax ? n(r.tax_rate) / 100 : 0)), 0);
  useEffect(() => { if (!Array.isArray(value) || !value.length) onChange(rows); }, []);  // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="space-y-2" data-testid="lines-editor">
      <div className={`grid gap-2 text-xs font-semibold text-slate-500 ${tax ? "grid-cols-[1fr_70px_110px_70px_32px]" : "grid-cols-[1fr_70px_110px_32px]"}`}>
        <span>Item</span><span>Qty</span><span>Price (KES)</span>{tax && <span>Tax %</span>}<span /></div>
      {rows.map((r, i) => (
        <div key={i} className={`grid items-center gap-2 ${tax ? "grid-cols-[1fr_70px_110px_70px_32px]" : "grid-cols-[1fr_70px_110px_32px]"}`}>
          <Input aria-label={`Item ${i + 1}`} placeholder="e.g. Installation" value={r.description ?? ""} onChange={(e) => put(i, "description", e.target.value)} required />
          <Input aria-label={`Quantity ${i + 1}`} type="number" min={1} step="any" value={r.quantity ?? 1} onChange={(e) => put(i, "quantity", e.target.value)} required />
          <Input aria-label={`Price ${i + 1}`} type="number" min={0} step="any" value={r.unit_price ?? ""} onChange={(e) => put(i, "unit_price", e.target.value)} required />
          {tax && <Input aria-label={`Tax ${i + 1}`} type="number" min={0} max={100} step="any" value={r.tax_rate ?? 0} onChange={(e) => put(i, "tax_rate", e.target.value)} />}
          <button type="button" aria-label={`Remove item ${i + 1}`} disabled={rows.length === 1} onClick={() => onChange(rows.filter((_, j) => j !== i))}
            className="rounded-lg px-2 py-1 text-slate-400 hover:bg-red-50 hover:text-red-600 disabled:opacity-30">✕</button>
        </div>))}
      <div className="flex items-center justify-between">
        <Button type="button" size="sm" variant="outline" onClick={() => onChange([...rows, { description: "", quantity: 1, unit_price: "", ...(tax ? { tax_rate: 0 } : {}) }])}>+ Add item</Button>
        <span className="text-sm">Total <b data-testid="lines-total">KES {total.toLocaleString("en-KE", { maximumFractionDigits: 2 })}</b></span>
      </div>
    </div>
  );
}

/** Find a completed payment by M-Pesa receipt, reference, phone or account (instead of typing its number). */
function PaymentPicker({ value, onChange, required }: { value: any; onChange: (v: any) => void; required?: boolean }) {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<any[]>([]);
  const [chosen, setChosen] = useState("");
  const label = (p: any) => `${p.mpesa_receipt || p.reference} · KES ${Number(p.amount).toLocaleString()} · ${p.customer_account || p.phone || ""}`;
  useEffect(() => { if (value && !chosen) api(`/payments/payments/${value}/`).then((p: any) => setChosen(label(p))).catch(() => setChosen(`Payment #${value}`)); }, [value]);  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (q.trim().length < 3) { setRows([]); return; }
    const t = setTimeout(() => api(`/payments/payments/?status=completed&search=${encodeURIComponent(q.trim())}&page_size=8`).then((d: any) => setRows(d.results ?? d)).catch(() => setRows([])), 300);
    return () => clearTimeout(t);
  }, [q]);
  if (value && chosen) return (
    <div className="flex items-center justify-between gap-2 rounded-xl border border-slate-200 px-3 py-2 text-sm dark:border-white/10">
      <span className="truncate">{chosen}</span><Button type="button" size="sm" variant="outline" onClick={() => { onChange(null); setChosen(""); setQ(""); }}>Change</Button></div>);
  return (
    <div className="relative">
      <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="M-Pesa receipt, reference, phone or account" required={required && !value} aria-label="Find payment" />
      {rows.length > 0 && <ul className="absolute z-20 mt-1 max-h-64 w-full overflow-auto rounded-xl border border-slate-200 bg-white shadow-lg dark:border-white/10 dark:bg-slate-900">
        {rows.map((p) => <li key={p.id}><button type="button" className="w-full px-3 py-2 text-left text-sm hover:bg-slate-100 dark:hover:bg-white/5" onClick={() => { onChange(p.id); setChosen(label(p)); setRows([]); }}>{label(p)} · {p.purpose_label}</button></li>)}
      </ul>}
      {q.trim().length >= 3 && !rows.length && <p className="mt-1 text-xs text-slate-500">No completed payment matches.</p>}
    </div>);
}

/** The chosen customer's plans, so cash can renew a specific one. Empty = money goes to the customer's balance. */
function SubscriptionPicker({ customer, value, onChange }: { customer: any; value: any; onChange: (v: any) => void }) {
  const [rows, setRows] = useState<any[] | null>(null);
  useEffect(() => {
    if (!customer) { setRows(null); if (value) onChange(null); return; }
    api(`/subscriptions/subscriptions/?customer=${customer}&page_size=50`).then((d: any) => setRows(d.results ?? d)).catch(() => setRows([]));
  }, [customer]);  // eslint-disable-line react-hooks/exhaustive-deps
  if (!customer) return <p className="py-2 text-sm text-slate-500">Choose the customer first.</p>;
  return (
    <select data-testid="subscription-picker" value={value ?? ""} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}
      className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm dark:border-white/10 dark:bg-slate-900">
      <option value="">Add to balance (renews the home plan when enough)</option>
      {(rows || []).filter((r) => r.status !== "cancelled").map((r) => <option key={r.id} value={r.id}>Renew {r.package_name} · KES {Number(r.package_price).toLocaleString()} · {r.status}</option>)}
    </select>);
}

export function CustomerPicker({ value, onChange, required }: { value: any; onChange: (v: any) => void; required?: boolean }) {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<any[]>([]);
  const [chosen, setChosen] = useState<string>("");
  useEffect(() => {
    if (!value || chosen) return;
    api(`/customers/customers/${value}/`).then((c: any) => setChosen(`${c.account_number} · ${c.name || ""}`)).catch(() => setChosen(`Customer #${value}`));
  }, [value]);  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (q.trim().length < 2) { setRows([]); return; }
    const t = setTimeout(() => api(`/customers/customers/?search=${encodeURIComponent(q.trim())}&page_size=8`)
      .then((d: any) => setRows(d.results ?? d)).catch(() => setRows([])), 250);
    return () => clearTimeout(t);
  }, [q]);
  if (value && chosen) return (
    <div className="flex items-center justify-between gap-2 rounded-xl border border-slate-200 px-3 py-2 text-sm dark:border-white/10">
      <span className="truncate">{chosen}</span>
      <Button type="button" size="sm" variant="outline" onClick={() => { onChange(null); setChosen(""); setQ(""); }}>Change</Button>
    </div>);
  return (
    <div className="relative">
      <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Account number, name or phone" required={required && !value} aria-label="Find customer" />
      {rows.length > 0 && (
        <ul className="absolute z-20 mt-1 max-h-64 w-full overflow-auto rounded-xl border border-slate-200 bg-white shadow-lg dark:border-white/10 dark:bg-slate-900">
          {rows.map((c) => (
            <li key={c.id}><button type="button" className="w-full px-3 py-2 text-left text-sm hover:bg-slate-100 dark:hover:bg-white/5"
              onClick={() => { onChange(c.id); setChosen(`${c.account_number} · ${c.name || ""}`); setRows([]); }}>
              <span className="font-mono">{c.account_number}</span> · {c.name}</button></li>))}
        </ul>)}
    </div>);
}

export function ResourceForm({ fields, initial, onSubmit, submitLabel = "Save" }: { fields: FieldDef[]; initial?: any; onSubmit: (data: any) => Promise<void>; submitLabel?: string }) {
  // Date-and-time boxes can't show a stored time with its zone ("…+03:00"): turn it into the business's local time,
  // otherwise the box opens empty and saving would wipe the date.
  const [data, setData] = useState<any>(() => {
    const d = { ...(initial || {}) };
    for (const f of fields) if (f.type === "datetime-local" && d[f.name] && !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(String(d[f.name]))) d[f.name] = toInput(d[f.name]);
    return d;
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [general, setGeneral] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k: string, v: any) => setData((d: any) => ({ ...d, [k]: v }));

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErrors({}); setGeneral("");
    try {
      const payload: any = {};
      for (const f of fields) {
        if (initial?.id && f.createOnly) continue;
        let v = data[f.name];
        if (f.type === "json" && typeof v === "string") {
          try { v = v.trim() ? JSON.parse(v) : (f.name.endsWith("s") ? [] : {}); } catch { setErrors({ [f.name]: "Invalid JSON" }); setBusy(false); return; }
        }
        if (f.type === "number" && v !== "" && v !== undefined && v !== null) v = Number(v);
        if (f.type === "lines") {
          v = (Array.isArray(v) ? v : []).filter((l: any) => String(l.description || "").trim() || Number(l.unit_price))
            .map((l: any) => ({ ...l, description: String(l.description || "").trim(), quantity: Number(l.quantity) || 1, unit_price: Number(l.unit_price) || 0, ...(f.tax ? { tax_rate: Number(l.tax_rate) || 0 } : {}) }));
          if (f.required && !v.length) { setErrors({ [f.name]: "Add at least one item." }); setBusy(false); return; }
        }
        if (v === "" && !f.required) v = null;
        if (v !== undefined) payload[f.name] = v;
      }
      await onSubmit(payload);
    } catch (err: any) {
      if (err instanceof ApiError && err.data && typeof err.data === "object" && !err.data.detail) {
        const fe: Record<string, string> = {};
        for (const [k, v] of Object.entries(err.data)) fe[k] = Array.isArray(v) ? String(v[0]) : String(v);
        setErrors(fe);
        if (fe.non_field_errors) setGeneral(fe.non_field_errors);
      } else setGeneral(err.message);
    }
    setBusy(false);
  };

  return (
    <form onSubmit={submit} className="space-y-4" noValidate>
      {general && <Alert tone="error">{general}</Alert>}
      <div className="grid gap-4 sm:grid-cols-2">
        {fields.filter((f) => !(initial?.id && f.createOnly)).map((f) => {
          const v = data[f.name];
          const wide = f.type === "textarea" || f.type === "json" || f.type === "lines" || f.type === "multi";
          return (
            <Field key={f.name} label={(f.label || titleCase(f.name)) + (f.required ? " *" : "")} error={errors[f.name]} hint={f.hint} className={wide ? "sm:col-span-2" : ""}>
              {f.type === "textarea" ? <Textarea value={v ?? ""} onChange={(e) => set(f.name, e.target.value)} required={f.required} placeholder={f.placeholder} />
                : f.type === "json" ? <Textarea value={typeof v === "string" ? v : v ? JSON.stringify(v, null, 2) : ""} onChange={(e) => set(f.name, e.target.value)} className="font-mono text-xs" placeholder={f.placeholder} />
                : f.type === "select" ? <OptionsSelect def={f} value={v} onChange={(x) => set(f.name, x)} />
                : f.type === "customer" ? <CustomerPicker value={v} onChange={(x) => set(f.name, x)} required={f.required} />
                : f.type === "lines" ? <LinesEditor value={v} onChange={(x) => set(f.name, x)} tax={f.tax} />
                : f.type === "multi" ? <MultiPick def={f} value={v} onChange={(x) => set(f.name, x)} />
                : f.type === "subscription" ? <SubscriptionPicker customer={data.customer} value={v} onChange={(x) => set(f.name, x)} />
                : f.type === "payment" ? <PaymentPicker value={v} onChange={(x) => set(f.name, x)} required={f.required} />
                : f.type === "checkbox" ? <input type="checkbox" checked={!!v} onChange={(e) => set(f.name, e.target.checked)} className="h-5 w-5 rounded border-slate-300 text-electric-500" />
                : <Input type={f.type || "text"} value={v ?? ""} onChange={(e) => set(f.name, e.target.value)} required={f.required} placeholder={f.placeholder} />}
            </Field>
          );
        })}
      </div>
      <div className="flex justify-end gap-2 pt-2"><Button type="submit" loading={busy}>{submitLabel}</Button></div>
    </form>
  );
}

export default function ResourcePage<T extends { id?: any; is_demo?: boolean }>(p: Props<T>) {
  const toast = useToast();
  const [page, setPage] = useState(1);
  // A search link (?q=…, e.g. from the top search box) opens the list already filtered.
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  useEffect(() => {
    const sp = new URLSearchParams(window.location.search);
    const linked = (sp.get("q") || "").slice(0, 100);
    // ?in=<list> picks which list on a page with several (e.g. "listings" on the marketplace tab).
    const target = sp.get("in");
    const mine = typeof p.title === "string" ? p.title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") : "";
    if (linked && (!target || target === mine)) { setQ(linked); setQuery(linked); }
  }, []);
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [data, setData] = useState<any>();
  const [error, setError] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [editing, setEditing] = useState<any>(null);
  const [prompting, setPrompting] = useState<{ action: RowAction<T>; row: T } | null>(null);
  const [ticked, setTicked] = useState<Set<any>>(new Set());

  const url = useMemo(() => {
    const params = new URLSearchParams({ page: String(page) });
    if (query) params.set("search", query);
    Object.entries(filters).forEach(([k, v]) => v && params.set(k, v));
    return `${p.endpoint}${p.endpoint.includes("?") ? "&" : "?"}${params}`;
  }, [p.endpoint, page, query, filters]);

  const latest = useRef("");
  const load = async () => {
    latest.current = url;
    setLoading(true);
    // Only the newest request may fill the table (typing fast, or a search link opening the page).
    try { const d = await api(url); if (latest.current === url) { setData(d); setError(null); } } catch (e) { if (latest.current === url) setError(e); }
    if (latest.current === url) setLoading(false);
  };
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [url]);
  // Portal auto-refresh: update the rows quietly; keep what's shown if a refresh fails; pause while editing.
  useEffect(() => {
    const on = async () => {
      if (editing || prompting) return;
      try { setData(await api(url)); setError(null); } catch { /* keep current rows */ }
    };
    window.addEventListener(REFRESH_EVENT, on);
    return () => window.removeEventListener(REFRESH_EVENT, on);
  }, [url, editing, prompting]);

  const rows: T[] = data?.results ?? (Array.isArray(data) ? data : []);
  const lookup = p.lookup || "id";

  const runAction = async (a: RowAction<T>, row: T, extra?: any) => {
    if (a.onClick) return a.onClick(row);
    if (a.confirm && !(await confirmAction(a.confirm))) return;
    try {
      const ep = a.endpoint!(row);
      const body = { ...(a.body ? a.body(row) : {}), ...(extra || {}) };
      if (a.method === "delete") await del(ep); else if (a.method === "patch") await patch(ep, body); else await post(ep, body);
      toast(`${a.label}: done`);
      load();
    } catch (e: any) { toast(e.message, "error"); }
  };

  const pageIds = rows.map((r) => r.id);
  const allTicked = pageIds.length > 0 && pageIds.every((id) => ticked.has(id));
  const tick = (id: any, on: boolean) => setTicked((t) => { const n = new Set(t); if (on) n.add(id); else n.delete(id); return n; });
  const columns: Column<T>[] = [
    ...(p.bulk ? [{
      key: "_tick", label: (<input type="checkbox" aria-label="Tick all on this page" checked={allTicked} className="h-4 w-4"
        onChange={(e) => setTicked((t) => { const n = new Set(t); pageIds.forEach((id) => (e.target.checked ? n.add(id) : n.delete(id))); return n; })} />) as any,
      className: "w-8",
      render: (row: T) => <input type="checkbox" aria-label="Tick" className="h-4 w-4" checked={ticked.has(row.id)}
        onClick={(e) => e.stopPropagation()} onChange={(e) => tick(row.id, e.target.checked)} />,
    } as Column<T>] : []),
    ...p.columns,
    ...((p.canEdit || p.canDelete || p.actions?.length) ? [{
      key: "_actions", label: "", className: "text-right whitespace-nowrap",
      render: (row: T) => (
        <div className="flex justify-end gap-1" onClick={(e) => e.stopPropagation()}>
          {(() => {
            const vis = p.actions?.filter((a) => !a.show || a.show(row)) || [];
            const go = (a: RowAction<T>) => (a.prompt ? setPrompting({ action: a, row }) : runAction(a, row));
            const shown = vis.length > 2 ? vis.slice(0, 1) : vis;  // more than two: the first stays a button, the rest go under "More"
            return <>{shown.map((a) => <Button key={a.label} size="sm" variant="outline" onClick={() => go(a)}>{a.label}</Button>)}
              {vis.length > 2 && <RowMenu items={vis.slice(1).map((a) => ({ label: a.label, onClick: () => go(a) }))} />}</>;
          })()}
          {p.canEdit && <Button size="sm" variant="ghost" aria-label="Edit" onClick={() => setEditing(row)}><Pencil className="h-4 w-4" /></Button>}
          {p.canDelete && <Button size="sm" variant="ghost" aria-label="Delete" onClick={async () => {
            if (!(await confirmAction("Delete this record? This can't be undone.", { danger: true, okLabel: "Delete" }))) return;
            try { await del(`${p.endpoint.split("?")[0]}${(row as any)[lookup]}/`); toast("Deleted"); load(); } catch (e: any) { toast(e.message, "error"); }
          }}><Trash2 className="h-4 w-4 text-red-500" /></Button>}
        </div>
      ),
    } as Column<T>] : []),
  ];

  return (
    <div>
      <PageHeader title={<span className="flex items-center gap-3">{p.title}<DemoBadge show={rows.some((r) => r.is_demo)} /></span>} subtitle={p.subtitle} back={p.back}
        actions={<>
          {p.extraHeader}
          {p.exportPath && <><Button variant="outline" onClick={() => download(p.exportPath!, `${p.title}.csv`).catch((e) => toast(e.message, "error"))}><Download className="h-4 w-4" />CSV</Button>
            <Button variant="outline" onClick={() => download(p.exportPath + (p.exportPath!.includes("?") ? "&" : "?") + "format_type=pdf", `${p.title}.pdf`).catch((e) => toast(e.message, "error"))}>PDF</Button></>}
          {p.canCreate && p.fields && <Button onClick={() => setEditing(p.defaults || {})}><Plus className="h-4 w-4" />{p.createLabel || "New"}</Button>}
        </>} />
      <Card>
        <div className="mb-4 flex flex-col gap-3 md:flex-row md:items-center">
          <form className="relative flex-1" onSubmit={(e) => { e.preventDefault(); setPage(1); setQuery(q); }}>
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <Input aria-label="Search" placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} className="pl-9" />
          </form>
          {p.filters?.map((f) => (
            <FilterSelect key={f.name} f={f} value={filters[f.name] || ""} onChange={(v) => { setPage(1); setFilters((x) => ({ ...x, [f.name]: v })); }} />
          ))}
        </div>
        {p.bulk && ticked.size > 0 && (
          <div className="mb-3 flex flex-wrap items-center gap-2 rounded-xl border border-electric-200 bg-electric-50 px-3 py-2 text-sm dark:border-white/10 dark:bg-white/5" data-testid="bulk-bar">
            <b>{ticked.size} ticked</b>
            {p.bulk(Array.from(ticked), () => { setTicked(new Set()); load(); })}
            <Button size="sm" variant="ghost" onClick={() => setTicked(new Set())}>Clear</Button>
          </div>
        )}
        {error ? <ErrorState error={error} retry={load} /> : loading && !data ? <Loading /> : (
          <>
            <Table columns={columns} rows={rows} onRowClick={p.onRowClick}
              detailActions={(row, close) => (p.actions?.length || p.canEdit) ? <>
                {p.actions?.filter((a) => !a.show || a.show(row)).map((a) => (
                  <Button key={a.label} size="sm" variant="outline" onClick={async () => { if (a.prompt) { close(); setPrompting({ action: a, row }); } else { await runAction(a, row); } }}>{a.label}</Button>
                ))}
                {p.canEdit && p.fields && <Button size="sm" onClick={() => { close(); setEditing(row); }}><Pencil className="h-4 w-4" />Edit</Button>}
              </> : null} />
            <Pagination page={page} count={data?.count ?? rows.length} onPage={setPage} />
          </>
        )}
      </Card>

      <Modal open={!!editing} onClose={() => setEditing(null)} title={editing?.id ? `Edit ${p.title.replace(/s$/, "")}` : p.createLabel || `New ${p.title.replace(/s$/, "")}`} wide>
        {editing && p.fields && <ResourceForm fields={p.fields} initial={editing} onSubmit={async (payload) => {
          if (editing.id) await patch(`${p.endpoint.split("?")[0]}${editing[lookup]}/`, payload); else await post(p.createEndpoint || p.endpoint.split("?")[0], payload);
          toast("Saved"); setEditing(null); load();
        }} />}
      </Modal>

      <Modal open={!!prompting} onClose={() => setPrompting(null)} title={prompting?.action.label || ""}>
        {prompting?.action.prompt && <ActionPrompt prompt={prompting.action.prompt} onSubmit={(values) => { runAction(prompting.action, prompting.row, values); setPrompting(null); }} />}
      </Modal>
    </div>
  );
}

export const statusCol = <T,>(key = "status", label = "Status"): Column<T> => ({ key, label, render: (r: any) => <Badge>{r[key] ?? "—"}</Badge> });
export const dateCol = <T,>(key: string, label: string): Column<T> => ({ key, label, render: (r: any) => <span className="whitespace-nowrap text-slate-500">{dt(r[key])}</span> });
