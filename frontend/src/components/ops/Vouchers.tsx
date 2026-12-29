"use client";
/** Hotspot vouchers: Add vouchers (format, prefix, length, strength), automatic voucher stock that follows demand,
 *  and the detailed agent sales report. */
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { Bot, Play, ShieldCheck, Sparkles } from "lucide-react";
import ResourcePage from "@/components/ResourcePage";
import { Alert, Badge, Button, Card, Field, Input, Loading, PageHeader, Select, Stat, Table, useToast } from "@/components/ui";
import { api, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt, kes, money, moneyText, num } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const err = (e: any) => e?.message || "Something went wrong";
const ALPHA: Record<string, string> = { numbers: "23456789", upper: "ABCDEFGHJKMNPQRSTUVWXYZ23456789", lower: "abcdefghjkmnpqrstuvwxyz23456789", mixed: "ABCDEFGHJKMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789" };
const MIN: Record<string, number> = { numbers: 12, upper: 8, lower: 8, mixed: 8 };
const FORMATS = [{ value: "upper", label: "UPPERCASE" }, { value: "numbers", label: "Numbers" }, { value: "lower", label: "lowercase" }, { value: "mixed", label: "RaNdoM" }];

function sample(fmt: string, len: number) {
  const a = ALPHA[fmt] || ALPHA.upper;
  const buf = new Uint32Array(len);
  crypto.getRandomValues(buf);
  return Array.from(buf, (n) => a[n % a.length]).join("");
}
/** How hard a code is to guess: combinations, and how long guessing would take at the sign-in page's limit. */
export function Strength({ fmt, len }: { fmt: string; len: number }) {
  const combos = Math.pow((ALPHA[fmt] || ALPHA.upper).length, len);
  const ok = len >= (MIN[fmt] || 8);
  const exp = Math.floor(Math.log10(combos));
  // a device is locked after 5 wrong codes for 15 min → at most 20 tries an hour per device
  const years = combos / 2 / (20 * 24 * 365);
  return (
    <div className={`flex items-start gap-2 rounded-lg p-2 text-xs ${ok ? "bg-emerald-50 text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-200" : "bg-red-50 text-red-700 dark:bg-red-500/10 dark:text-red-200"}`}>
      <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" />
      <span>{ok ? <>Strong: about 10<sup>{exp}</sup> possible codes. With the wrong-code lockout, guessing one would take about {years > 1e6 ? "millions of" : num(Math.round(years))} years.</>
        : <>Too short to be safe — {FORMATS.find((f) => f.value === fmt)?.label} codes need at least {MIN[fmt]} characters.</>}</span>
    </div>
  );
}

/* ================================================================= Add vouchers */
export function AddVouchers() {
  const toast = useToast();
  const routers = useApi<any>("/network/router-choices/");
  const locs = useApi<any>("/hotspot/locations/?page_size=200");
  const plans = useApi<any>("/catalog/products/?category=hotspot&page_size=200");
  const [f, setF] = useState<any>({ type: "hotspot", router: "", location: "", product: "", quantity: 10, name: "", code_format: "upper", prefix: "", length: 10, valid_days: 90 });
  const [done, setDone] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [ex, setEx] = useState("");
  useEffect(() => { setEx(sample(f.code_format, Math.max(+f.length || 0, 1))); }, [f.code_format, f.length]);
  const venues = (locs.data?.results || []).filter((l: any) => !f.router || String(l.router) === String(f.router));
  const allowed = useMemo(() => {
    const vs = f.location ? venues.filter((v: any) => String(v.id) === String(f.location)) : venues;
    const ids = new Set(vs.flatMap((v: any) => v.packages || []));
    return (plans.data?.results || []).filter((p: any) => !f.router || ids.size === 0 || ids.has(p.id));
  }, [venues, plans.data, f.location, f.router]); // eslint-disable-line
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  const prefixClean = f.code_format === "numbers" ? f.prefix.replace(/[^0-9]/g, "") : f.code_format === "upper" ? f.prefix.toUpperCase().replace(/[^A-Z0-9]/g, "") : f.code_format === "lower" ? f.prefix.toLowerCase().replace(/[^a-z0-9]/g, "") : f.prefix.replace(/[^A-Za-z0-9]/g, "");
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <PageHeader title="Add vouchers" subtitle="Make printed Wi-Fi codes. Every code comes from a secure random generator — no pattern, no sequence — so customers can't guess one." />
      {done ? <Card>
        <Alert tone={done.approved_at ? "success" : "info"}>{done.quantity} codes made in "{done.name}". {done.approved_at ? "They work straight away." : "They start working once the owner or finance releases them (they've been told)."}</Alert>
        <div className="mt-3 flex flex-wrap gap-2"><Button href={`/admin/ops/print-vouchers`}>Print them</Button><Button variant="outline" href="/admin/ops/vouchers-unused">See unused vouchers</Button>
          <Button variant="outline" onClick={() => setDone(null)}>Make more</Button></div>
      </Card> : <form className="space-y-6" onSubmit={async (e) => {
        e.preventDefault(); setBusy(true);
        try { setDone(await post("/hotspot/voucher-batches/", { product: f.product, location: f.location || null, quantity: +f.quantity, name: f.name, code_format: f.code_format, prefix: prefixClean, length: +f.length, valid_days: +f.valid_days })); toast("Vouchers made", "success"); }
        catch (x) { toast(err(x), "error"); }
        setBusy(false);
      }}>
        <Card title="What">
          <div className="mb-3 flex flex-wrap gap-4 text-sm">{[["hotspot", "Hotspot plans"], ["pppoe", "PPPoE plans"], ["static", "Static IP plans"]].map(([v, l]) => (
            <label key={v} className="flex items-center gap-1.5"><input type="radio" name="vtype" checked={f.type === v} onChange={() => setF({ ...f, type: v })} />{l}</label>))}</div>
          {f.type !== "hotspot" ? <Alert tone="info">PPPoE and Static customers don't use printed codes: they pay by M-Pesa to their account number, or you recharge them from their page. <Link className="link" href="/admin/ops/users-directory">Open users</Link></Alert> :
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Router"><Select value={f.router} onChange={(e) => setF({ ...f, router: e.target.value, location: "", product: "" })} placeholder="Any router" options={(routers.data?.results || []).map((r: any) => ({ value: String(r.id), label: r.name }))} /></Field>
            <Field label="Location" hint="Blank = works at any of your venues"><Select value={f.location} onChange={(e) => setF({ ...f, location: e.target.value })} placeholder="Any location" options={venues.map((v: any) => ({ value: String(v.id), label: v.name }))} /></Field>
            <Field label="Service plan *"><Select required value={f.product} onChange={set("product")} placeholder="Select plan" options={allowed.map((p: any) => ({ value: String(p.id), label: `${p.name} — ${kes(p.price)}` }))} /></Field>
            <Field label="Number of vouchers *" hint="1 – 5000"><Input required type="number" min="1" max="5000" value={f.quantity} onChange={set("quantity")} /></Field>
            <Field label="Batch name" hint="Optional label so you can find this batch on the print page"><Input value={f.name} onChange={set("name")} placeholder="e.g. Shop reload June" /></Field>
            <Field label="Unused codes stop working after (days)"><Input type="number" min="1" max="365" value={f.valid_days} onChange={set("valid_days")} /></Field>
          </div>}
        </Card>
        {f.type === "hotspot" && <Card title="Code style">
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Voucher format"><Select value={f.code_format} onChange={(e) => setF({ ...f, code_format: e.target.value, length: Math.max(+f.length, MIN[e.target.value]) })} options={FORMATS} /></Field>
            <Field label="Voucher prefix" hint="Up to 6, optional"><Input maxLength={6} value={f.prefix} onChange={set("prefix")} placeholder={f.code_format === "numbers" ? "e.g. 254" : "e.g. ISP"} /></Field>
            <Field label="Length code" hint={`At least ${MIN[f.code_format]}`}><Input type="number" min={MIN[f.code_format]} max={16 - prefixClean.length} value={f.length} onChange={set("length")} /></Field>
          </div>
          <p className="mt-3 text-sm">Example: <span className="rounded bg-slate-100 px-2 py-1 font-mono dark:bg-white/10" data-testid="example">{prefixClean}{ex}</span> <button type="button" className="ml-2 text-xs link" onClick={() => setEx(sample(f.code_format, +f.length))}>another</button></p>
          <div className="mt-2"><Strength fmt={f.code_format} len={+f.length} /></div>
          <p className="mt-2 text-xs text-slate-500">Look-alike characters (0/O, 1/I/L) are never used, and codes can be typed in upper or lower case.</p>
        </Card>}
        {f.type === "hotspot" && <div className="flex gap-2"><Button type="submit" loading={busy} disabled={+f.length < MIN[f.code_format]}>Generate</Button><Button type="button" variant="outline" href="/admin/ops/voucher-stock"><Bot className="h-4 w-4" />Or let NetPilot keep stock automatically</Button></div>}
      </form>}
    </div>
  );
}

/* ================================================================= Automatic voucher stock */
export function VoucherStock() {
  const toast = useToast();
  const { user, can } = useAuth();
  const owner = ["super_admin", "isp_owner"].includes(user?.role || "");
  const [k, setK] = useState(0);
  const rules = useApi<any>("/hotspot/voucher-stock/?page_size=200", [k]);
  const [fc, setFc] = useState<Record<number, any>>({});
  // Each rule's live numbers load on their own, so a rule added or edited on this page fills in straight away
  // (they used to stay "…" until the page was reloaded).
  const asked = useRef<Set<number>>(new Set());
  const want = (id: number) => {
    if (asked.current.has(id)) return;
    asked.current.add(id);
    api(`/hotspot/voucher-stock/${id}/preview/`).then((d: any) => setFc((x) => ({ ...x, [id]: d })))
      .catch(() => setFc((x) => ({ ...x, [id]: { failed: true } })));
  };
  const nums = (r: any) => { const v = fc[r.id]; if (!v) { setTimeout(() => want(r.id)); return null; } return v.failed ? undefined : v; };
  useEffect(() => { asked.current = new Set(); setFc({}); }, [rules.data]);
  return (
    <div className="space-y-6">
      <PageHeader title="Automatic voucher stock" subtitle="NetPilot keeps enough unused printed codes for each package, all the time. Used codes and unsold codes past their sell-by date are replaced with brand-new random codes — more when sales are busy, fewer when they're slow." />
      <div className="grid gap-4 md:grid-cols-3">
        <Card><div className="flex items-start gap-3"><Sparkles className="h-5 w-5 text-electric-500" /><div><p className="font-semibold">Follows demand</p><p className="text-sm text-slate-500">Stock wanted = codes sold per day (last 7 days) × days of stock, between your minimum and maximum. Checked every 5 minutes.</p></div></div></Card>
        <Card><div className="flex items-start gap-3"><ShieldCheck className="h-5 w-5 text-emerald-500" /><div><p className="font-semibold">Impossible to guess</p><p className="text-sm text-slate-500">Secure random codes, no sequence. A device typing 5 wrong codes is locked out for 15 minutes, and you're alerted if a venue sees many wrong codes.</p></div></div></Card>
        <Card><div className="flex items-start gap-3"><Bot className="h-5 w-5 text-amber-500" /><div><p className="font-semibold">Still no free internet</p><p className="text-sm text-slate-500">New codes wait for finance to release them, unless the owner turns on auto-release for a rule. Agents' paid codes are never touched.</p></div></div></Card>
      </div>
      <ResourcePage key={k} title="Stock rules" endpoint="/hotspot/voucher-stock/" canCreate={can("hotspot.manage")} canEdit={can("hotspot.manage")} createLabel="Add stock rule"
        columns={[{ key: "product_name", label: "Package" }, { key: "location_name", label: "Location" },
          { key: "stock", label: "Unused now", render: (r: any) => { const v = nums(r); return v === null ? "…" : !v ? "—" : <span title={`${v.ready} ready · ${v.waiting_release} waiting for release`}>{v.ready}{v.waiting_release ? <span className="text-amber-600"> +{v.waiting_release} to release</span> : ""}</span>; } },
          { key: "demand", label: "Sold / day", render: (r: any) => { const v = nums(r); return v === null ? "…" : !v ? "—" : v.sold_per_day; } },
          { key: "wanted", label: "Keeps", render: (r: any) => { const v = nums(r); return v === null ? "…" : !v ? "—" : <span>{v.wanted} <span className="text-xs text-slate-500">({r.min_stock}–{r.max_stock})</span></span>; } },
          { key: "code_format", label: "Codes", render: (r: any) => `${FORMATS.find((f) => f.value === r.code_format)?.label} · ${r.prefix || ""}${r.length}` },
          { key: "auto_release", label: "Release", render: (r: any) => r.auto_release ? <Badge tone="amber">automatic</Badge> : <Badge>finance</Badge> },
          { key: "last", label: "Last check", render: (r: any) => r.last_run_at ? <span title={JSON.stringify(r.last_result)}>{dt(r.last_run_at)}{r.last_result?.made ? ` · made ${r.last_result.made}` : ""}{r.last_result?.retired ? ` · retired ${r.last_result.retired}` : ""}</span> : "Not yet" },
          { key: "is_active", label: "On", render: (r: any) => r.is_active ? <Badge tone="green">on</Badge> : <Badge>off</Badge> }]}
        actions={can("hotspot.manage") ? [{ label: "Check now", onClick: async (r: any) => { try { const d = await post(`/hotspot/voucher-stock/${r.id}/run/`); toast(`Made ${d.made}, retired ${d.retired} · keeps ${d.wanted}`, "success"); setK(k + 1); } catch (e) { toast(err(e), "error"); } } }] : []}
        defaults={{ min_stock: 20, max_stock: 500, cover_days: 3, sell_by_days: 30, code_format: "upper", length: 10, is_active: true }}
        fields={[{ name: "product", type: "select", required: true, label: "Package", optionsFrom: { endpoint: "/catalog/products/?category=hotspot&page_size=200", label: "name" } },
          { name: "location", type: "select", label: "Location (blank = any)", optionsFrom: { endpoint: "/hotspot/locations/?page_size=200", label: "name" } },
          { name: "min_stock", type: "number", label: "Minimum unused codes", required: true }, { name: "max_stock", type: "number", label: "Maximum unused codes", required: true },
          { name: "cover_days", type: "number", label: "Days of sales to keep in stock (0 = just the minimum)" }, { name: "sell_by_days", type: "number", label: "Retire unsold codes after (days)" },
          { name: "code_format", type: "select", label: "Voucher format", options: FORMATS }, { name: "length", type: "number", label: "Code length (Numbers ≥ 12, letters ≥ 8)" },
          { name: "prefix", label: "Prefix (optional, up to 6)" },
          ...(owner ? [{ name: "auto_release", type: "checkbox" as const, label: "Owner: new codes work straight away (no finance release)" }] : []),
          { name: "is_active", type: "checkbox", label: "Rule on" }]} />
      <p className="text-xs text-slate-500">Tip: print the newest refill from <Link className="link" href="/admin/ops/print-vouchers">Print vouchers</Link> (refills are named "Auto-refill · package · time"). <Link className="link" href="/admin/ops/add-vouchers">Make a one-off batch</Link>.</p>
    </div>
  );
}

/* ================================================================= Agent sales report */
export function AgentSalesReport() {
  const agents = useApi<any>("/ops/agents/?page_size=200");
  const plans = useApi<any>("/catalog/products/?category=hotspot&page_size=200");
  const [f, setF] = useState<any>({ agent: "", status: "", date: "issued", from: "", to: "", plan: "", batch: "", q: "" });
  const [applied, setApplied] = useState(f);
  const [size, setSize] = useState(25);
  const qs = new URLSearchParams(Object.entries(applied).filter(([, v]) => v) as any).toString();
  const { data, loading } = useApi<any>(`/ops/agent-sales/?${qs}`, [qs]);
  const t = data?.tiles || {};
  const rows = data?.results || [];
  const csv = () => {
    const head = ["agent", "code", "plan", "price", "status", "customer", "issued", "sold", "router", "batch", "issued_by"];
    const body = rows.map((r: any) => [r.agent, r.code, r.plan, r.price, r.status, r.customer, r.issued_at, r.sold_at || "", r.router, r.batch, r.issued_by].map((v) => `"${String(v ?? "").replace(/"/g, '""')}"`).join(","));
    const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([[head.join(","), ...body].join("\n")], { type: "text/csv" })); a.download = "agent-sales.csv"; a.click();
  };
  return (
    <div className="space-y-4">
      <PageHeader back="/admin/ops/agents" title="Agent sales report" subtitle="Every code issued to an agent, and whether a customer has used it. Sold means the code has been redeemed by a customer." actions={<Button variant="outline" onClick={csv}>Export CSV</Button>} />
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Vouchers issued" value={num(t.issued)} hint={data?.money_visible ? <>Face value: {money(t.issued_value)}</> : undefined} />
        <Stat label="Vouchers sold" value={num(t.sold)} tone="green" hint={data?.money_visible ? <>Sold value: {money(t.sold_value)}</> : undefined} />
        <Stat label="Unsold vouchers" value={num(t.unsold)} tone="amber" hint={data?.money_visible ? <>Stock value: {money(t.unsold_value)}</> : undefined} />
        <Stat label="Float balance" value={money(t.float_balance)} tone="slate" hint={data?.money_visible ? <>Float spent: {money(t.float_spent)} · Commission: {money(t.commission)}</> : undefined} />
      </div>
      <Card>
        <div className="grid gap-3 sm:grid-cols-4">
          <Field label="Agent"><Select value={f.agent} onChange={(e) => setF({ ...f, agent: e.target.value })} options={[{ value: "", label: "All agents" }, ...(agents.data?.results || []).map((a: any) => ({ value: String(a.id), label: a.name }))]} /></Field>
          <Field label="Status"><Select value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })} options={[{ value: "", label: "All" }, { value: "sold", label: "Sold" }, { value: "unsold", label: "Unsold" }]} /></Field>
          <Field label="Date"><Select value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} options={[{ value: "issued", label: "Date issued" }, { value: "sold", label: "Date sold" }]} /></Field>
          <Field label="Plan"><Select value={f.plan} onChange={(e) => setF({ ...f, plan: e.target.value })} options={[{ value: "", label: "All plans" }, ...(plans.data?.results || []).map((p: any) => ({ value: String(p.id), label: p.name }))]} /></Field>
          <Field label="From"><Input type="date" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} /></Field>
          <Field label="To"><Input type="date" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} /></Field>
          <Field label="Batch"><Select value={f.batch} onChange={(e) => setF({ ...f, batch: e.target.value })} options={[{ value: "", label: "All batches" }, ...(data?.batches || []).map((b: any) => ({ value: String(b.id), label: b.name }))]} /></Field>
          <Field label="Search"><Input value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} placeholder="Code, phone, agent" /></Field>
        </div>
        <div className="mt-3 flex items-center gap-2"><Button onClick={() => setApplied(f)}>Apply</Button><Button variant="outline" onClick={() => { const z = { agent: "", status: "", date: "issued", from: "", to: "", plan: "", batch: "", q: "" }; setF(z); setApplied(z); }}>Reset</Button>
          <div className="ml-auto w-28"><Select aria-label="Rows" value={String(size)} onChange={(e) => setSize(+e.target.value)} options={["25", "50", "100", "200"].map((n) => ({ value: n, label: `Show ${n}` }))} /></div></div>
      </Card>
      {loading && !data ? <Loading /> : <Card title={`Showing ${Math.min(size, rows.length)} of ${rows.length} vouchers`}>
        <Table rows={rows.slice(0, size)} noDetails empty="No vouchers match these filters." columns={[
          { key: "agent", label: "Agent" }, { key: "code", label: "Code voucher", render: (r: any) => <span className="font-mono">{r.code}</span> }, { key: "plan", label: "Plan name" },
          { key: "price", label: "Price", render: (r: any) => money(r.price) },
          { key: "status", label: "Status", render: (r: any) => <Badge tone={r.status === "sold" ? "green" : r.status === "expired" ? "red" : "amber"}>{r.status}</Badge> },
          { key: "customer", label: "Customer", render: (r: any) => r.customer || "—" }, { key: "issued_at", label: "Date issued", render: (r: any) => dt(r.issued_at) },
          { key: "sold_at", label: "Date sold", render: (r: any) => r.sold_at ? dt(r.sold_at) : "—" }, { key: "router", label: "Router" }, { key: "batch", label: "Batch" }, { key: "issued_by", label: "Issued by" }]} />
      </Card>}
    </div>
  );
}

/* ================================================================= Daily voucher report */
const CHANNEL_LABELS: Record<string, string> = { in_app: "In NetPilot", email: "Email", sms: "SMS", whatsapp: "WhatsApp", telegram: "Telegram" };

export function VoucherReport() {
  const toast = useToast();
  const { can } = useAuth();
  const yesterday = (() => { const d = new Date(Date.now() - 864e5); return new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Nairobi" }).format(d); })();
  const [day, setDay] = useState(yesterday);
  const { data, loading, error } = useApi<any>(`/hotspot/voucher-report/?date=${day}`, [day]);
  const conf = useApi<any>("/hotspot/voucher-report/settings/");
  const [c, setC] = useState<any>(null);
  useEffect(() => { if (conf.data) setC(conf.data); }, [conf.data]);
  const [busy, setBusy] = useState(false);
  const manage = can("permissions.manage") || can("hotspot.manage");
  // Ticks change at once; the save happens behind, and is undone only if it fails.
  const saveConf = async (body: any) => {
    const before = c;
    setC({ ...c, ...body });
    try { setC(await post("/hotspot/voucher-report/settings/", body)); } catch (e: any) { setC(before); toast(e?.message || "Couldn't save", "error"); }
  };
  const sendNow = async () => {
    setBusy(true);
    try { const r = await post("/hotspot/voucher-report/", { date: day }); toast(`Sent to you (${r.channels.map((c: string) => CHANNEL_LABELS[c] || c).join(", ")})`, "success"); }
    catch (e: any) { toast(e?.message || "Couldn't send", "error"); }
    setBusy(false);
  };
  const r = data || {};
  return (
    <div className="space-y-4">
      <PageHeader title="Daily voucher report" subtitle={can("finance.view") ? "What sold, where the money came from, what each agent did, and how much stock still works. Sent to the owner every morning for the day before." : "What sold, what each agent did, and how much stock still works."}
        actions={<div className="flex items-end gap-2"><div className="w-44"><Input type="date" aria-label="Day" value={day} max={new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Nairobi" }).format(new Date())} onChange={(e) => e.target.value && setDay(e.target.value)} /></div>
          {can("finance.view") && <Button variant="outline" onClick={sendNow} loading={busy} data-testid="report-send">Send to me now</Button>}</div>} />
      {error ? <Alert tone="warning">{String((error as any)?.message || error)}</Alert> : loading && !data ? <Loading /> : <>
        <div className="grid gap-4 sm:grid-cols-4" data-testid="report-stats">
          {r.money_visible && <Stat label="Money in" value={kes(r.money_in)} tone="green" hint={`M-Pesa ${kes(r.mpesa_in)} · agents' float ${kes(r.agent_float_in)}`} />}
          <Stat label="Codes used" value={r.codes_used ?? 0} tone="blue" hint={r.money_visible ? `Worth ${kes(r.value_used)}` : undefined} />
          <Stat label="M-Pesa Wi-Fi sales" value={r.mpesa_sales ?? 0} tone="amber" />
          <Stat label="Batches waiting for release" value={r.batches_waiting_release ?? 0} tone={r.batches_waiting_release ? "red" : "slate"} hint={r.batches_waiting_release ? "Those codes don't work yet" : "All released"} />
        </div>
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title="Codes used per package">
            {!r.packages?.length ? <p className="text-sm text-slate-500">No codes were used this day.</p> :
              <Table rows={r.packages} noDetails columns={[{ key: "package", label: "Package" }, { key: "total", label: "Used" },
                { key: "printed", label: "Printed" }, { key: "agent", label: "Agents" }, { key: "mpesa", label: "M-Pesa" }, { key: "free", label: "Free" },
                ...(r.money_visible ? [{ key: "value", label: "Worth", render: (p: any) => kes(p.value) }] : [])]} />}
          </Card>
          <Card title="Stock that still works (now)">
            {!r.stock?.length ? <p className="text-sm text-slate-500">No unused printed codes.</p> :
              <Table rows={r.stock} noDetails columns={[{ key: "package", label: "Package" },
                { key: "working", label: "Working", render: (s: any) => s.working < 10 ? <span className="font-semibold text-amber-600">{s.working} · low</span> : s.working },
                { key: "waiting_release", label: "Waiting for release", render: (s: any) => s.waiting_release ? <span className="text-amber-600">{s.waiting_release}</span> : "—" }]} />}
          </Card>
        </div>
        <Card title="Agents">
          {!r.agents?.length ? <p className="text-sm text-slate-500">No agent activity this day.</p> :
            <Table rows={r.agents} noDetails columns={[{ key: "agent", label: "Agent" }, { key: "codes_taken", label: "Codes taken" }, { key: "codes_used", label: "Codes used" },
              ...(r.money_visible ? [{ key: "float_paid_in", label: "Float paid in", render: (a: any) => kes(a.float_paid_in) }] : []), { key: "float_balance", label: "Float left now", render: (a: any) => kes(a.float_balance) }]} />}
        </Card>
      </>}
      {c && <Card title="Every morning" subtitle="The report for the day before goes out after 7 a.m.">
        <div className="flex flex-wrap items-center gap-4 text-sm" data-testid="report-settings">
          <label className="flex items-center gap-2"><input type="checkbox" className="h-4 w-4" checked={!!c.enabled} disabled={!manage} onChange={(e) => saveConf({ enabled: e.target.checked })} />Send it every morning</label>
          <span className="text-slate-500">by</span>
          {Object.entries(CHANNEL_LABELS).map(([v, l]) => (
            <label key={v} className="flex items-center gap-1.5"><input type="checkbox" className="h-4 w-4" disabled={!manage} checked={c.channels.includes(v)}
              onChange={(e) => saveConf({ channels: e.target.checked ? [...c.channels, v] : c.channels.filter((x: string) => x !== v) })} />{l}</label>
          ))}
        </div>
        {c.channels.includes("telegram") && <p className="mt-2 text-xs text-slate-500">Telegram reaches you once you&apos;ve connected it (Account → Notifications → Connect Telegram).</p>}
      </Card>}
    </div>
  );
}

/* ================================================================= Shared codes */
export function SharedCodes() {
  const toast = useToast();
  const { can } = useAuth();
  const [days, setDays] = useState("7");
  const [all, setAll] = useState(false);
  const [k, setK] = useState(0);
  const { data, loading } = useApi<any>(`/hotspot/shared-codes/?days=${days}`, [days, k]);
  const rows = (data?.results || []).filter((r: any) => all || r.suspicious);
  const cut = async (r: any) => {
    const { confirmAction } = await import("@/components/Dialogs");
    if (!(await confirmAction(`Cut off code ${r.code}? Everyone using it is signed out and it stops working. Only do this if it's being passed around.`, { danger: true }))) return;
    try { await post(`/hotspot/vouchers/${r.id}/revoke/`, { reason: "Shared code" }); toast(`${r.code} cut off`, "success"); setK(k + 1); }
    catch (e: any) { toast(e?.message || "Couldn't cut it off", "error"); }
  };
  return (
    <div className="space-y-4">
      <PageHeader title="Shared codes" subtitle="A code works on as many devices as its plan allows; NetPilot refuses or signs off extra ones. Codes that keep getting extra devices, or are used at more than one venue, are probably being passed around." />
      <Card>
        <div className="mb-3 flex flex-wrap items-center gap-3">
          <div className="w-40"><Select aria-label="Days" value={days} onChange={(e) => setDays(e.target.value)} options={["1", "7", "30", "90"].map((d) => ({ value: d, label: d === "1" ? "Last 24 hours" : `Last ${d} days` }))} /></div>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="h-4 w-4" checked={all} onChange={(e) => setAll(e.target.checked)} />Also show codes with only one or two extra tries</label>
        </div>
        {loading && !data ? <Loading /> : !rows.length ? <p className="py-8 text-center text-sm text-slate-500" data-testid="shared-empty">No shared codes spotted in this period.</p> :
          <Table rows={rows} noDetails columns={[
            { key: "code", label: "Code", render: (r: any) => <span className="font-mono font-semibold">{r.code}</span> },
            { key: "plan", label: "Plan", render: (r: any) => <span>{r.plan}<span className="block text-xs text-slate-500">{r.source}{r.phone ? ` · ${r.phone}` : ""}</span></span> },
            { key: "devices", label: "Devices", render: (r: any) => <span>{r.devices_seen} seen<span className="block text-xs text-slate-500">{r.devices_allowed} allowed</span></span> },
            { key: "tries", label: "Extra devices", render: (r: any) => <span className={r.refused + r.kicked >= 3 ? "font-semibold text-red-600" : ""}>{r.refused + r.kicked}<span className="block text-xs font-normal text-slate-500">{r.refused} refused · {r.kicked} signed off</span></span> },
            { key: "places", label: "Venues", render: (r: any) => r.places > 1 ? <Badge tone="red">{r.places} venues</Badge> : "1" },
            { key: "last_at", label: "Last try", render: (r: any) => r.last_at ? dt(r.last_at) : "—" },
            { key: "status", label: "Code", render: (r: any) => ["revoked", "expired"].includes(r.status) ? <Badge>{r.status === "revoked" ? "cut off" : "ended"}</Badge> : <Badge tone="green">working</Badge> },
            { key: "act", label: "", render: (r: any) => can("hotspot.manage") && !["revoked", "expired"].includes(r.status) ? <Button size="sm" variant="danger" onClick={() => cut(r)} data-testid="cut-off">Cut off</Button> : null },
          ]} />}
      </Card>
    </div>
  );
}
