"use client";
/**
 * Generic, fully-wired CRUD screen used across portals: search, filters, pagination,
 * create/edit forms with validation errors from the API, row actions and CSV/PDF export.
 * Every button calls a real backend endpoint.
 */
import { Download, Pencil, Plus, Search, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { ApiError, api, del, download, patch, post } from "@/lib/api";
import { dt, title as titleCase } from "@/lib/format";
import { REFRESH_EVENT } from "@/lib/hooks";
import { Alert, Badge, Button, Card, Column, DemoBadge, ErrorState, Field, Input, Loading, Modal, PageHeader, Pagination, Select, Table, Textarea, useToast } from "./ui";

export type FieldDef = {
  name: string; label?: string; type?: "text" | "number" | "email" | "textarea" | "select" | "checkbox" | "date" | "datetime-local" | "json" | "password" | "tel";
  options?: (string | { value: any; label: string })[]; optionsFrom?: { endpoint: string; label: string; value?: string };
  required?: boolean; hint?: string; placeholder?: string; createOnly?: boolean;
};
export type RowAction<T> = { label: string; endpoint?: (row: T) => string; method?: "post" | "patch" | "delete"; body?: (row: T) => any; confirm?: string; show?: (row: T) => boolean; onClick?: (row: T) => void; prompt?: { field: string; label: string } };

type Props<T> = {
  title: string; subtitle?: string; endpoint: string; columns: Column<T>[]; fields?: FieldDef[];
  filters?: { name: string; label: string; options?: (string | { value: any; label: string })[]; optionsFrom?: { endpoint: string; label: string; value?: string } }[];
  canCreate?: boolean; canEdit?: boolean; canDelete?: boolean; actions?: RowAction<T>[];
  exportPath?: string; onRowClick?: (row: T) => void; createLabel?: string; extraHeader?: React.ReactNode; back?: string;
  defaults?: Record<string, any>; lookup?: string; createEndpoint?: string;
};

function FilterSelect({ f, value, onChange }: { f: NonNullable<Props<any>["filters"]>[number]; value: string; onChange: (v: string) => void }) {
  const [opts, setOpts] = useState<{ value: any; label: string }[]>([]);
  useEffect(() => {
    if (!f.optionsFrom) return;
    api(f.optionsFrom.endpoint + (f.optionsFrom.endpoint.includes("?") ? "&" : "?") + "page_size=200")
      .then((d: any) => setOpts((d.results ?? d).map((o: any) => ({ value: o[f.optionsFrom!.value || "id"], label: String(o[f.optionsFrom!.label] ?? o.id) }))))
      .catch(() => setOpts([]));
  }, [f.optionsFrom?.endpoint]);  // eslint-disable-line react-hooks/exhaustive-deps
  return <Select aria-label={f.label} className="md:w-48" value={value} placeholder={`All ${f.label.toLowerCase()}`} options={f.options ?? opts} onChange={(e) => onChange(e.target.value)} />;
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

export function ResourceForm({ fields, initial, onSubmit, submitLabel = "Save" }: { fields: FieldDef[]; initial?: any; onSubmit: (data: any) => Promise<void>; submitLabel?: string }) {
  const [data, setData] = useState<any>(() => ({ ...(initial || {}) }));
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
          const wide = f.type === "textarea" || f.type === "json";
          return (
            <Field key={f.name} label={(f.label || titleCase(f.name)) + (f.required ? " *" : "")} error={errors[f.name]} hint={f.hint} className={wide ? "sm:col-span-2" : ""}>
              {f.type === "textarea" ? <Textarea value={v ?? ""} onChange={(e) => set(f.name, e.target.value)} required={f.required} placeholder={f.placeholder} />
                : f.type === "json" ? <Textarea value={typeof v === "string" ? v : v ? JSON.stringify(v, null, 2) : ""} onChange={(e) => set(f.name, e.target.value)} className="font-mono text-xs" placeholder={f.placeholder} />
                : f.type === "select" ? <OptionsSelect def={f} value={v} onChange={(x) => set(f.name, x)} />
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
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [data, setData] = useState<any>();
  const [error, setError] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [editing, setEditing] = useState<any>(null);
  const [prompting, setPrompting] = useState<{ action: RowAction<T>; row: T } | null>(null);
  const [promptValue, setPromptValue] = useState("");

  const url = useMemo(() => {
    const params = new URLSearchParams({ page: String(page) });
    if (query) params.set("search", query);
    Object.entries(filters).forEach(([k, v]) => v && params.set(k, v));
    return `${p.endpoint}${p.endpoint.includes("?") ? "&" : "?"}${params}`;
  }, [p.endpoint, page, query, filters]);

  const load = async () => {
    setLoading(true);
    try { setData(await api(url)); setError(null); } catch (e) { setError(e); }
    setLoading(false);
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
    if (a.confirm && !confirm(a.confirm)) return;
    try {
      const ep = a.endpoint!(row);
      const body = { ...(a.body ? a.body(row) : {}), ...(extra || {}) };
      if (a.method === "delete") await del(ep); else if (a.method === "patch") await patch(ep, body); else await post(ep, body);
      toast(`${a.label}: done`);
      load();
    } catch (e: any) { toast(e.message, "error"); }
  };

  const columns: Column<T>[] = [
    ...p.columns,
    ...((p.canEdit || p.canDelete || p.actions?.length) ? [{
      key: "_actions", label: "", className: "text-right whitespace-nowrap",
      render: (row: T) => (
        <div className="flex justify-end gap-1" onClick={(e) => e.stopPropagation()}>
          {p.actions?.filter((a) => !a.show || a.show(row)).map((a) => (
            <Button key={a.label} size="sm" variant="outline" onClick={() => a.prompt ? (setPromptValue(""), setPrompting({ action: a, row })) : runAction(a, row)}>{a.label}</Button>
          ))}
          {p.canEdit && <Button size="sm" variant="ghost" aria-label="Edit" onClick={() => setEditing(row)}><Pencil className="h-4 w-4" /></Button>}
          {p.canDelete && <Button size="sm" variant="ghost" aria-label="Delete" onClick={async () => {
            if (!confirm("Delete this record?")) return;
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
        {error ? <ErrorState error={error} retry={load} /> : loading && !data ? <Loading /> : (
          <>
            <Table columns={columns} rows={rows} onRowClick={p.onRowClick} />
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
        <form onSubmit={(e) => { e.preventDefault(); if (prompting) { runAction(prompting.action, prompting.row, { [prompting.action.prompt!.field]: promptValue }); setPrompting(null); } }} className="space-y-4">
          <Field label={prompting?.action.prompt?.label}><Textarea value={promptValue} onChange={(e) => setPromptValue(e.target.value)} required /></Field>
          <div className="flex justify-end"><Button type="submit">Confirm</Button></div>
        </form>
      </Modal>
    </div>
  );
}

export const statusCol = <T,>(key = "status", label = "Status"): Column<T> => ({ key, label, render: (r: any) => <Badge>{r[key] ?? "—"}</Badge> });
export const dateCol = <T,>(key: string, label: string): Column<T> => ({ key, label, render: (r: any) => <span className="whitespace-nowrap text-slate-500">{dt(r[key])}</span> });
