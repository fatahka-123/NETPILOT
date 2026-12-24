"use client";
/** Money tools: daily cash-up, overdue invoice reminders, profit by area, the M-Pesa statement check and expense
 *  receipt photos. Nothing here sends a message or moves money until someone presses the button for it. */
import { useEffect, useMemo, useRef, useState } from "react";
import { CustomerPicker } from "@/components/ResourcePage";
import { Alert, Badge, Button, Card, ErrorState, Field, Input, Loading, Select, Stat, Table, Textarea, useToast } from "@/components/ui";
import { api, post, upload } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { money, moneyText } from "@/lib/format";
import { useApi, useUnsavedEdits } from "@/lib/hooks";
import { AlertTriangle, Banknote, CheckCircle2, FileSpreadsheet, MapPin, Send } from "lucide-react";

const err = (e: any) => e?.message || "Something went wrong";
const today = () => new Date(Date.now() + 3 * 3600_000).toISOString().slice(0, 10);  // Nairobi date
const day = (d: string) => (d ? new Date(`${String(d).slice(0, 10)}T12:00:00`).toLocaleDateString("en-KE", { day: "numeric", month: "short", year: "numeric" }) : "—");
const when = (d: string) => (d ? new Date(d).toLocaleString("en-KE", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Africa/Nairobi" }) : "—");

// ------------------------------------------------------------------------------------------------ cash-up
export function CashUp() {
  const { can } = useAuth();
  const toast = useToast();
  const [d, setD] = useState(today());
  const { data, error, reload } = useApi<any>(`/payments/tools/cash-up/?day=${d}`, [d]);
  const [counting, setCounting] = useState<any>(null);
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  useUnsavedEdits(!!counting && amount !== "");
  const save = async () => {
    setBusy(true);
    try {
      const r = await post("/payments/tools/cash-up/", { day: d, staff: counting.staff_id, counted: amount, note });
      const diff = Number(r.difference);
      toast(diff === 0 ? "Cash balanced" : diff < 0 ? `Recorded: KES ${Math.abs(diff).toLocaleString()} short` : `Recorded: KES ${diff.toLocaleString()} over`, diff === 0 ? "success" : "info");
      setCounting(null); setAmount(""); setNote(""); reload();
    } catch (e) { toast(err(e), "error"); }
    setBusy(false);
  };
  if (error) return <ErrorState error={error} retry={reload} />;
  const tone: Record<string, string> = { balanced: "green", short: "red", over: "amber", not_counted: "slate" };
  const label: Record<string, string> = { balanced: "Balanced", short: "Short", over: "Over", not_counted: "Not counted" };
  return (
    <div className="space-y-4" data-testid="cash-up">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <p className="max-w-2xl text-sm text-slate-500">Cash each staff member took (cash payments they recorded and shop cash sales) against what they handed in. Someone other than the collector counts it.</p>
        <label className="text-sm">Day <Input type="date" value={d} max={today()} onChange={(e) => e.target.value && setD(e.target.value)} aria-label="Cash-up day" /></label>
      </div>
      {!data ? <Loading /> : <>
        <div className="grid gap-4 sm:grid-cols-3">
          <Stat icon={Banknote} label="Cash expected" value={money(data.expected)} />
          <Stat icon={CheckCircle2} label="Cash handed in" value={money(data.counted)} tone="green" hint={data.not_counted ? `${data.not_counted} not counted yet` : "Everyone counted"} />
          <Stat icon={AlertTriangle} label="Short" value={money(data.short)} tone={Number(data.short) > 0 ? "red" : "green"} />
        </div>
        <Card>
          <Table noDetails rows={data.rows.map((r: any) => ({ ...r, id: r.staff_id }))} empty="No cash was taken on this day."
            columns={[{ key: "staff", label: "Staff" }, { key: "cash_payments", label: "Cash payments", render: (r: any) => <>{r.cash_payments} · {money(r.cash_from_payments)}</> },
              { key: "cash_from_shop", label: "Shop cash", render: (r: any) => money(r.cash_from_shop) }, { key: "expected", label: "Expected", render: (r: any) => <b>{money(r.expected)}</b> },
              { key: "counted", label: "Handed in", render: (r: any) => (r.counted == null ? "—" : money(r.counted)) },
              { key: "difference", label: "Difference", render: (r: any) => (r.difference == null ? "—" : <span className={Number(r.difference) < 0 ? "font-semibold text-red-600" : ""}>{Number(r.difference) > 0 ? "+" : ""}{money(r.difference)}</span>) },
              { key: "state", label: "Status", render: (r: any) => <span title={r.note ? `${r.note} — counted by ${r.counted_by}` : r.counted_by}><Badge tone={tone[r.state]}>{label[r.state]}</Badge></span> },
              { key: "bank", label: "Bank (not cash)", render: (r: any) => (Number(r.bank) ? money(r.bank) : "—") },
              { key: "act", label: "", render: (r: any) => can("finance.manage") ? <Button size="sm" variant="outline" onClick={() => { setCounting(r); setAmount(r.counted ?? ""); setNote(r.note || ""); }}>{r.counted == null ? "Count cash" : "Recount"}</Button> : null }]} />
        </Card>
        {counting && <Card title={`Cash handed in by ${counting.staff}`} subtitle={`NetPilot expects ${moneyText(counting.expected)} for ${day(d)}.`}>
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Cash counted (KES) *"><Input type="number" min={0} value={amount} onChange={(e) => setAmount(e.target.value)} aria-label="Cash counted" autoFocus /></Field>
            <Field label="Note" className="sm:col-span-2"><Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. 200 given as change float" aria-label="Cash note" /></Field>
          </div>
          {amount !== "" && <p className="mt-2 text-sm">Difference: <b className={Number(amount) - Number(counting.expected) < 0 ? "text-red-600" : "text-emerald-600"}>{money(Number(amount) - Number(counting.expected))}</b></p>}
          <div className="mt-3 flex gap-2"><Button onClick={save} loading={busy} disabled={amount === ""}>Save count</Button><Button variant="outline" onClick={() => setCounting(null)}>Cancel</Button></div>
        </Card>}
      </>}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ overdue invoices
export function OverdueInvoices() {
  const { can } = useAuth();
  const toast = useToast();
  const { data, error, reload } = useApi<any>("/payments/tools/overdue/");
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [channel, setChannel] = useState("whatsapp");
  const [text, setText] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  useUnsavedEdits(picked.size > 0);
  const rows = data?.rows ?? [];
  const recent = (r: any) => r.last_reminded_at && Date.now() - new Date(r.last_reminded_at).getTime() < 20 * 3600_000;
  const toggle = (id: number) => setPicked((p) => { const n = new Set(p); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const send = async () => {
    setBusy(true);
    try {
      const r = await post("/payments/tools/overdue/", { ids: [...picked], channel, text: text ?? data.text });
      toast(`Sent ${r.sent}${r.skipped ? ` · skipped ${r.skipped}` : ""}${r.failed ? ` · failed ${r.failed}` : ""}${r.problems?.length ? ` — ${r.problems.slice(0, 2).join("; ")}` : ""}`, r.failed ? "error" : "success");
      setPicked(new Set()); setConfirm(false); reload();
    } catch (e) { toast(err(e), "error"); }
    setBusy(false);
  };
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  const msg = text ?? data.text;
  return (
    <div className="space-y-4" data-testid="overdue">
      <div className="grid gap-4 sm:grid-cols-2"><Stat icon={AlertTriangle} label="Overdue invoices" value={data.count} tone={data.count ? "amber" : "green"} /><Stat icon={Banknote} label="Owed" value={money(data.owed)} tone={Number(data.owed) ? "red" : "green"} /></div>
      <Card title="Unpaid after the due date" subtitle="Nothing is sent automatically. Tick the invoices, check the message, then press Send. Each invoice can be reminded once a day.">
        <Table noDetails rows={rows} empty="No overdue invoices."
          columns={[...(can("finance.manage") ? [{ key: "pick", label: "", render: (r: any) => <input type="checkbox" aria-label={`Pick ${r.number}`} checked={picked.has(r.id)} disabled={recent(r)} onChange={() => toggle(r.id)} className="h-4 w-4" /> }] : []),
            { key: "number", label: "Invoice" }, { key: "customer", label: "Customer", render: (r: any) => `${r.account} · ${r.customer}` }, { key: "phone", label: "Phone" },
            { key: "balance", label: "Unpaid", render: (r: any) => <b>{money(r.balance)}</b> }, { key: "due_date", label: "Due", render: (r: any) => day(r.due_date) },
            { key: "days_overdue", label: "Late", render: (r: any) => <Badge tone={r.days_overdue > 30 ? "red" : "amber"}>{r.days_overdue} days</Badge> },
            { key: "last_reminded_at", label: "Last reminder", render: (r: any) => (r.last_reminded_at ? when(r.last_reminded_at) : "Never") }]} />
        {can("finance.manage") && rows.length > 0 && <div className="mt-4 space-y-3">
          <div className="flex flex-wrap items-end gap-3">
            <Button size="sm" variant="outline" onClick={() => setPicked(new Set(rows.filter((r: any) => !recent(r)).map((r: any) => r.id)))}>Tick all</Button>
            <label className="text-sm">Send by <Select aria-label="Channel" value={channel} onChange={(e) => setChannel(e.target.value)} options={[{ value: "whatsapp", label: "WhatsApp" }, { value: "telegram", label: "Telegram" }, { value: "sms", label: "SMS (costs money)" }]} /></label>
          </div>
          <Field label="Message" hint="{name} {number} {balance} {due} {paybill} {account} are filled in for each customer."><Textarea value={msg} onChange={(e) => setText(e.target.value)} aria-label="Reminder message" /></Field>
          {!confirm ? <Button disabled={!picked.size} onClick={() => setConfirm(true)}><Send className="h-4 w-4" />Send to {picked.size} customer{picked.size === 1 ? "" : "s"}</Button>
            : <Alert tone="warning"><div className="flex flex-wrap items-center gap-3"><span>Send this {channel === "sms" ? "SMS" : channel === "telegram" ? "Telegram" : "WhatsApp"} message to {picked.size} customer{picked.size === 1 ? "" : "s"} now?</span><Button size="sm" loading={busy} onClick={send}>Yes, send</Button><Button size="sm" variant="outline" onClick={() => setConfirm(false)}>Cancel</Button></div></Alert>}
        </div>}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ profit by area
export function ProfitByArea() {
  const [days, setDays] = useState("30");
  const { data, error, reload } = useApi<any>(`/payments/tools/profit-by-area/?days=${days}`, [days]);
  if (error) return <ErrorState error={error} retry={reload} />;
  return (
    <div className="space-y-4" data-testid="profit-by-area">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <p className="max-w-2xl text-sm text-slate-500">Money in from each area's routers (home plans and Wi-Fi) minus the costs recorded for that area. Costs with no area (licences, software…) are shown as shared costs.</p>
        <Select aria-label="Period" value={days} onChange={(e) => setDays(e.target.value)} options={[{ value: "7", label: "Last 7 days" }, { value: "30", label: "Last 30 days" }, { value: "90", label: "Last 90 days" }, { value: "365", label: "Last 12 months" }]} />
      </div>
      {!data ? <Loading /> : <>
        <div className="grid gap-4 sm:grid-cols-3">
          <Stat icon={Banknote} label="Money in" value={money(data.revenue)} />
          <Stat icon={AlertTriangle} label="Costs" value={money(data.costs)} tone="amber" />
          <Stat icon={CheckCircle2} label="Profit" value={money(data.profit)} tone={Number(data.profit) >= 0 ? "green" : "red"} />
        </div>
        <Card title="By area">
          <Table noDetails rows={data.areas.map((a: any, i: number) => ({ ...a, id: a.area_id ?? `x${i}` }))} empty="No money in or costs in this period."
            columns={[{ key: "area", label: "Area", render: (a: any) => <span className="flex items-center gap-1"><MapPin className="h-3.5 w-3.5 text-slate-400" />{a.area}</span> },
              { key: "routers", label: "Routers", render: (a: any) => <span className="text-xs text-slate-500">{a.routers.join(", ") || "—"}</span> },
              { key: "revenue", label: "Money in", render: (a: any) => money(a.revenue) }, { key: "costs", label: "Costs", render: (a: any) => money(a.costs) },
              { key: "profit", label: "Profit", render: (a: any) => <b className={Number(a.profit) < 0 ? "text-red-600" : "text-emerald-600"}>{money(a.profit)}</b> },
              { key: "margin", label: "Margin", render: (a: any) => (a.margin == null ? "—" : `${a.margin}%`) }]} />
        </Card>
        <Card title="Money in by router">
          <Table noDetails rows={data.routers.map((r: any, i: number) => ({ ...r, id: r.router_id ?? `n${i}` }))} empty="No payments in this period."
            columns={[{ key: "router", label: "Router" }, { key: "area", label: "Area" }, { key: "revenue", label: "Money in", render: (r: any) => money(r.revenue) },
              { key: "share", label: "Share", render: (r: any) => (Number(data.revenue) ? `${Math.round((Number(r.revenue) / Number(data.revenue)) * 100)}%` : "—") }]} />
        </Card>
      </>}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ M-Pesa statement check
function saveCsv(rows: any[], label: Record<string, string>) {
  const q = (v: any) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const lines = [["M-Pesa code", "Time", "Amount", "NetPilot amount", "Account", "Details", "Result"].map(q).join(",")]
    .concat(rows.map((r) => [r.receipt, r.time, r.amount, r.system_amount ?? "", r.customer || r.account, r.details, label[r.state]].map(q).join(",")));
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([lines.join("\n")], { type: "text/csv" }));
  a.download = "mpesa-statement-check.csv"; a.click(); URL.revokeObjectURL(a.href);
}

export function StatementCheck() {
  const { can } = useAuth();
  const toast = useToast();
  const fileRef = useRef<HTMLInputElement>(null);
  const [run, setRun] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [show, setShow] = useState("problems");
  const [crediting, setCrediting] = useState<any>(null);
  const [cust, setCust] = useState<any>(null);
  const [subs, setSubs] = useState<any[]>([]);
  const [sub, setSub] = useState("");
  useEffect(() => {
    setSub(""); setSubs([]);
    if (cust) api(`/subscriptions/subscriptions/?customer=${cust}&page_size=50`).then((d: any) => setSubs((d.results ?? d).filter((s: any) => s.status !== "cancelled"))).catch(() => setSubs([]));
  }, [cust]);
  const check = async () => {
    const f = fileRef.current?.files?.[0];
    if (!f) { toast("Choose the statement file first.", "error"); return; }
    const fd = new FormData(); fd.append("statement", f);
    setBusy(true);
    try { setRun(await upload("/payments/tools/statement/", fd)); setShow("problems"); } catch (e) { toast(err(e), "error"); }
    setBusy(false);
  };
  const credit = async () => {
    setBusy(true);
    try {
      await post("/payments/tools/statement-credit/", { run: run.id, receipt: crediting.receipt, customer: cust, subscription: sub ? Number(sub) : null });
      toast(`${crediting.receipt} credited`, "success");
      setRun({ ...run, statement_rows: run.statement_rows.map((r: any) => (r.receipt === crediting.receipt && r.state === "missing" ? { ...r, state: "credited" } : r)) });
      setCrediting(null); setCust(null);
    } catch (e) { toast(err(e), "error"); }
    setBusy(false);
  };
  const rows: any[] = run?.statement_rows ?? [];
  const n = (s: string) => rows.filter((r) => r.state === s).length;
  const shown = useMemo(() => rows.filter((r) => (show === "all" ? true : show === "problems" ? !["matched", "credited"].includes(r.state) : r.state === show)).map((r, i) => ({ ...r, id: `${r.receipt}-${i}` })), [rows, show]);
  const tone: Record<string, string> = { matched: "green", credited: "green", missing: "red", amount_mismatch: "amber", not_on_statement: "amber" };
  const label: Record<string, string> = { matched: "In NetPilot", credited: "Credited now", missing: "Missing in NetPilot", amount_mismatch: "Amount differs", not_on_statement: "Not on statement" };
  return (
    <Card title="Check an M-Pesa statement" subtitle="Download the statement from the M-Pesa business portal (Excel or CSV) and upload it. Every money-in line is compared with NetPilot, both ways." >
      <div className="flex flex-wrap items-center gap-3" data-testid="statement-check">
        <input ref={fileRef} type="file" accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" aria-label="M-Pesa statement file" className="text-sm" />
        <Button onClick={check} loading={busy && !crediting}><FileSpreadsheet className="h-4 w-4" />Check statement</Button>
      </div>
      {run && <div className="mt-4 space-y-3">
        <div className="grid gap-3 sm:grid-cols-4">
          <Stat label="Lines checked" value={run.checked} /><Stat label="In NetPilot" value={n("matched") + n("credited")} tone="green" />
          <Stat label="Missing in NetPilot" value={n("missing")} tone={n("missing") ? "red" : "green"} /><Stat label="Differ / not on statement" value={n("amount_mismatch") + n("not_on_statement")} tone={n("amount_mismatch") + n("not_on_statement") ? "amber" : "green"} />
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Select aria-label="Show" value={show} onChange={(e) => setShow(e.target.value)} options={[{ value: "problems", label: "Problems only" }, { value: "all", label: "Everything" }, { value: "missing", label: "Missing in NetPilot" }, { value: "amount_mismatch", label: "Amount differs" }, { value: "not_on_statement", label: "Not on statement" }, { value: "matched", label: "In NetPilot" }]} />
          <Button size="sm" variant="outline" onClick={() => saveCsv(rows, label)}>Download CSV</Button>
        </div>
        <Table noDetails rows={shown} empty={show === "problems" ? "Everything on the statement is in NetPilot." : "Nothing here."}
          columns={[{ key: "receipt", label: "M-Pesa code", render: (r: any) => <span className="font-mono text-xs">{r.receipt}</span> }, { key: "time", label: "Time", render: (r: any) => (String(r.time).includes("T") ? when(r.time) : r.time) },
            { key: "amount", label: "Amount", render: (r: any) => <>{money(r.amount)}{r.system_amount ? <span className="block text-xs text-amber-600">NetPilot: {money(r.system_amount)}</span> : null}</> },
            { key: "account", label: "Account", render: (r: any) => r.customer || r.account || "—" }, { key: "details", label: "Details", render: (r: any) => <span className="text-xs">{r.details}</span> },
            { key: "state", label: "Result", render: (r: any) => <Badge tone={tone[r.state]}>{label[r.state]}</Badge> },
            { key: "act", label: "", render: (r: any) => r.state === "missing" && can("finance.manage") ? <Button size="sm" variant="outline" onClick={() => { setCrediting(r); setCust(r.suggested_customer_id); }}>Credit customer</Button> : null }]} />
        {crediting && <Card title={`Credit ${crediting.receipt} · ${moneyText(crediting.amount)}`} subtitle={crediting.suggested_customer ? `Looks like ${crediting.suggested_customer} (from the account number / phone on the statement). Check before saving.` : "Find the customer who paid."}>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Customer *"><CustomerPicker value={cust} onChange={setCust} /></Field>
            <Field label="Plan to renew"><Select aria-label="Plan to renew" value={sub} onChange={(e) => setSub(e.target.value)} options={[{ value: "", label: "Add to balance (renews the home plan when enough)" }, ...subs.map((s) => ({ value: String(s.id), label: `Renew ${s.package_name} · KES ${Number(s.package_price).toLocaleString()} · ${s.status}` }))]} /></Field>
          </div>
          <div className="mt-3 flex gap-2"><Button onClick={credit} loading={busy} disabled={!cust}>Credit {money(crediting.amount)}</Button><Button variant="outline" onClick={() => setCrediting(null)}>Cancel</Button></div>
        </Card>}
      </div>}
    </Card>
  );
}

// ------------------------------------------------------------------------------------------------ expense receipt photos
async function shrink(file: File): Promise<Blob> {
  if (!file.type.startsWith("image/")) return file;
  const img = await createImageBitmap(file).catch(() => null);
  if (!img) return file;
  const k = Math.min(1, 1600 / Math.max(img.width, img.height));
  const c = document.createElement("canvas");
  c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
  c.getContext("2d")!.drawImage(img, 0, 0, c.width, c.height);
  return await new Promise<Blob>((res) => c.toBlob((b) => res(b || file), "image/jpeg", 0.75));
}

export function ReceiptCell({ expense }: { expense: any }) {
  const { can } = useAuth();
  const toast = useToast();
  const ref = useRef<HTMLInputElement>(null);
  const [has, setHas] = useState(!!expense.has_receipt);
  const [busy, setBusy] = useState(false);
  const url = `/payments/expenses/${expense.id}/receipt/`;
  const pick = async (f?: File) => {
    if (!f) return;
    setBusy(true);
    try {
      const b = await shrink(f);
      if (b.size > 3 * 1024 * 1024) throw new Error("That file is over 3 MB.");
      const fd = new FormData(); fd.append("file", b, f.type.startsWith("image/") ? "receipt.jpg" : f.name);
      await upload(url, fd); setHas(true); toast("Receipt saved", "success");
    } catch (e) { toast(err(e), "error"); }
    setBusy(false);
    if (ref.current) ref.current.value = "";
  };
  const view = async () => {
    try {
      const res: Response = await api(url, { raw: true });
      const w = window.open(URL.createObjectURL(await res.blob()), "_blank", "noopener");
      if (!w) toast("Allow pop-ups to see the receipt.", "info");
    } catch (e) { toast(err(e), "error"); }
  };
  const canEdit = can("expenses.manage") || can("finance.manage");
  return (
    <span className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
      {has && <Button size="sm" variant="outline" onClick={view}>View</Button>}
      {canEdit && <><input ref={ref} type="file" accept="image/*,application/pdf" className="hidden" aria-label={`Receipt photo for ${expense.description}`} onChange={(e) => pick(e.target.files?.[0])} />
        <Button size="sm" variant={has ? "ghost" : "outline"} loading={busy} onClick={() => ref.current?.click()}>{has ? "Replace" : "Add photo"}</Button></>}
      {!has && !canEdit && <span className="text-xs text-slate-400">—</span>}
    </span>
  );
}
