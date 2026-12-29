"use client";
/** Reports, money (quotes, payroll, M-Pesa backup), messages, technicians, stock & shop, housekeeping. */
import dynamic from "next/dynamic";
import { useEffect, useState } from "react";
import { AreaSeries, Bars, MoneyChart } from "@/components/Charts";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { ask, confirmAction } from "@/components/Dialogs";
import { Alert, Badge, Button, Card, ErrorState, Field, Input, Loading, Modal, PageHeader, Select, Stat, Table, Textarea, useToast, Secret } from "@/components/ui";
import { api, download, post, tokens } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt, kes, num, money, moneyText, toInput } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const CoverageMap = dynamic(() => import("@/components/CoverageMap"), { ssr: false, loading: () => <div className="h-[420px] animate-pulse rounded-2xl bg-slate-100 dark:bg-white/5" /> });
const err = (e: any) => e?.message || "Something went wrong";
const isOwner = (u: any) => ["super_admin", "isp_owner"].includes(u?.role || "");

/* ------------------------------------------------------------------ sales reports */
function Income() {
  const [g, setG] = useState("daily");
  const [svc, setSvc] = useState("");
  const { data, loading } = useApi<any>(`/ops/reports/income/?granularity=${g}${svc ? `&service=${svc}` : ""}`, [g, svc]);
  return (<div className="space-y-4">
    <div className="flex flex-wrap gap-2">{["daily", "weekly", "monthly"].map((x) => <Button key={x} size="sm" variant={g === x ? "primary" : "outline"} onClick={() => setG(x)}>{x}</Button>)}
      <div className="w-44"><Select value={svc} onChange={(e) => setSvc(e.target.value)} options={[{ value: "", label: "All services" }, { value: "hotspot", label: "Hotspot" }, { value: "pppoe", label: "PPPoE" }, { value: "static", label: "Static" }]} /></div></div>
    {loading || !data ? <Loading /> : <>
      <Card title={<>Average {money(data.average)} per {g.replace("ly", "").replace("dai", "day")}</>}><MoneyChart><Bars data={data.results.map((r: any) => ({ p: r.period.slice(5), income: Number(r.income) }))} x="p" y="income" format={(v) => `${(v / 1000).toFixed(1)}k`} /></MoneyChart></Card>
      <Card><Table rows={data.results.map((r: any, i: number) => ({ id: i, ...r }))} columns={[{ key: "period", label: "Period" }, { key: "income", label: "Income", render: (r: any) => money(r.income) }, { key: "count", label: "Payments" },
        { key: "progress", label: "vs best", render: (r: any) => <div className="h-2 w-32 rounded bg-slate-100 dark:bg-white/10"><div className="h-2 rounded bg-electric-500" style={{ width: `${r.progress}%` }} /></div> },
        { key: "vs_average", label: "vs average", render: (r: any) => <span className={r.vs_average >= 0 ? "text-emerald-600" : "text-red-500"}>{r.vs_average >= 0 ? "+" : ""}{r.vs_average.toFixed(0)}%</span> }]} /></Card></>}
  </div>);
}
function Period() {
  const iso = (d: Date) => toInput(d);
  const [f, setF] = useState({ from: iso(new Date(Date.now() - 7 * 864e5)), to: iso(new Date()), service: "" });
  const [q, setQ] = useState(f);
  const { data, loading } = useApi<any>(`/ops/reports/period/?from=${encodeURIComponent(q.from)}&to=${encodeURIComponent(q.to)}${q.service ? `&service=${q.service}` : ""}`, [q]);
  return (<div className="space-y-4">
    <Card><div className="grid gap-3 sm:grid-cols-4">
      <Field label="From"><Input type="datetime-local" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} /></Field>
      <Field label="To"><Input type="datetime-local" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} /></Field>
      <Field label="Service"><Select value={f.service} onChange={(e) => setF({ ...f, service: e.target.value })} options={[{ value: "", label: "All" }, { value: "hotspot", label: "Hotspot" }, { value: "pppoe", label: "PPPoE" }, { value: "static", label: "Static" }]} /></Field>
      <div className="flex items-end"><Button onClick={() => setQ(f)}>Generate</Button></div></div></Card>
    {loading || !data ? <Loading /> : <>
      <div className="grid gap-4 sm:grid-cols-3"><Stat label="Total" value={money(data.total)} /><Stat label="Payments" value={num(data.count)} tone="slate" />
        <Card title="By method">{Object.entries(data.by_method).map(([m, v]: any) => <div key={m} className="flex justify-between text-sm"><span>{m}</span><b>{money(v)}</b></div>)}</Card></div>
      <Card action={<Button size="sm" variant="outline" onClick={() => { const csv = ["date,reference,receipt,amount,purpose,method,customer,plan", ...data.results.map((r: any) => [r.date, r.reference, r.receipt, r.amount, r.purpose, r.method, `"${r.who}"`, `"${r.plan}"`].join(","))].join("\n"); const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" })); a.download = "payments.csv"; a.click(); }}>CSV</Button>}>
        <Table rows={data.results.map((r: any, i: number) => ({ id: i, ...r }))} empty="No payments in this period." columns={[dateCol("date", "Date"), { key: "who", label: "Customer" }, { key: "plan", label: "Plan" }, { key: "purpose", label: "For" }, { key: "method", label: "Method" }, { key: "receipt", label: "M-Pesa code" }, { key: "amount", label: "Amount", render: (r: any) => money(r.amount) }]} /></Card></>}
  </div>);
}
export function SalesReports() {
  const { can } = useAuth();
  const seeMoney = can("finance.view");  // company income: finance staff and the owner only
  const act = useApi<any>("/ops/reports/activations/?days=30");
  const tx = useApi<any>(seeMoney ? "/ops/reports/transactions/" : null);
  const stk = useApi<any>("/ops/reports/stk/");
  return <TabbedPage title="Sales reports" subtitle="Money in, by day, period and service, plus who was activated and how the M-Pesa prompts are doing." tabs={[
    ...(seeMoney ? [{ value: "daily", label: "Today & graph", render: () => tx.loading || !tx.data ? <Loading /> : (<div className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-3"><Stat label="Today" value={money(tx.data.today)} hint={`${tx.data.today_count} payments`} />
        <Stat label="Yesterday" value={money(tx.data.yesterday)} hint={`${tx.data.yesterday_count} payments`} tone="slate" />
        <Stat label="Change" value={tx.data.change_percent == null ? "—" : `${tx.data.change_percent >= 0 ? "+" : ""}${tx.data.change_percent.toFixed(0)}%`} tone={tx.data.change_percent >= 0 ? "green" : "red"} /></div>
      <Card title="Today by hour"><MoneyChart><Bars data={tx.data.hourly.map((v: number, h: number) => ({ h: `${h}:00`, v }))} x="h" y="v" format={(v) => `${v}`} /></MoneyChart></Card>
      <Card title="Last 30 days"><MoneyChart><AreaSeries data={tx.data.last_30.map((r: any) => ({ d: r.period.slice(5), v: Number(r.income) }))} x="d" y="v" format={(v) => `${(v / 1000).toFixed(1)}k`} /></MoneyChart></Card>
    </div>) },
    { value: "period", label: "By period", render: () => <Period /> },
    { value: "income", label: "Income overview", render: () => <Income /> }] : []),
    { value: "activations", label: "Activation history", render: () => act.loading ? <Loading /> : <Card><Table rows={(act.data?.results || []).map((r: any, i: number) => ({ id: i, ...r }))} columns={[dateCol("date", "When"), { key: "who", label: "Customer / code" }, { key: "plan", label: "Plan" }, { key: "type", label: "Type" }, { key: "how", label: "How" }, { key: "by", label: "By" }, { key: "price", label: "Price", render: (r: any) => money(r.price) }, dateCol("expires_at", "Ends")]} /></Card> },
    { value: "stk", label: "M-Pesa prompt check", render: () => stk.loading || !stk.data ? <Loading /> : (<div className="space-y-4">
      <Alert tone={stk.data.verdict === "Working" ? "success" : "warning"}>{stk.data.verdict} · {stk.data.environment}</Alert>
      <div className="grid gap-4 sm:grid-cols-3"><Stat label="Prompts (24 h)" value={num(stk.data.total)} /><Stat label="Paid" value={stk.data.success_rate == null ? "—" : `${stk.data.success_rate}%`} tone="green" /><Stat label="Confirmations heard" value={num(stk.data.confirmations_heard)} tone="slate" /></div>
      <Card title="Top reasons prompts failed"><Table rows={stk.data.top_failures.map((r: any, i: number) => ({ id: i, ...r }))} empty="No failures." columns={[{ key: "result_description", label: "Reason" }, { key: "n", label: "Times" }]} /></Card>
    </div>) },
  ]} />;
}

/* ------------------------------------------------------------------ quotes */
export function Quotes() {
  const toast = useToast();
  const { can } = useAuth();
  const m = can("finance.manage");
  return <ResourcePage title="Quotes" subtitle="Price offers for installations and business clients. Accepted quotes become invoices in one click." endpoint="/ops/quotes/" canCreate={m} canEdit={m} canDelete={m} createLabel="Create quote"
    filters={[{ name: "status", label: "Status", options: ["draft", "sent", "accepted", "rejected", "expired"] }]}
    columns={[{ key: "number", label: "Quote #" }, dateCol("created_at", "Date"), { key: "client_name", label: "Client" }, { key: "total", label: "Total", render: (q: any) => money(q.total) }, statusCol(), { key: "valid_until", label: "Valid until", render: (q: any) => q.valid_until ? new Date(`${q.valid_until}T12:00:00`).toLocaleDateString("en-KE", { day: "numeric", month: "short", year: "numeric" }) : "—" }]}
    actions={!m ? [] : [{ label: "Turn into invoice", onClick: async (q: any) => { try { const r = await post(`/ops/quotes/${q.id}/to_invoice/`); toast(`Invoice ${r.invoice} created`, "success"); } catch (e) { toast(err(e), "error"); } }, show: (q: any) => q.status !== "accepted" }]}
    fields={[{ name: "client_name", required: true }, { name: "client_phone" }, { name: "client_email", type: "email" }, { name: "customer", type: "customer", hint: "Needed to turn it into an invoice" },
      { name: "lines", type: "lines", label: "Items", required: true },
      { name: "status", type: "select", options: ["draft", "sent", "accepted", "rejected", "expired"] }, { name: "valid_until", type: "date" }, { name: "notes", type: "textarea" }]} />;
}

/* ------------------------------------------------------------------ payroll */
export function Payroll() {
  const { user, can } = useAuth();
  const toast = useToast();
  const [k, setK] = useState(0);
  const pay = async (sp: any, how: string) => {
    let reference = "";
    if (how === "manual") { reference = (await ask("M-Pesa code, cheque or bank reference")) || ""; if (!reference) return; }
    try { await post(`/ops/salaries/${sp.id}/approve/`, { how, reference }); toast("Paid", "success"); setK(k + 1); } catch (e) { toast(err(e), "error"); }
  };
  return <TabbedPage title="Salaries & pay" subtitle="Finance asks, the owner approves and sends — never the same person." tabs={[
    { value: "pay", label: "Payments", render: () => <ResourcePage key={k} title="Pay requests" endpoint="/ops/salaries/" canCreate={can("finance.manage")} createLabel="Request a payment"
      filters={[{ name: "status", label: "Status", options: ["requested", "sent", "paid_manual", "failed", "rejected"] }]}
      columns={[dateCol("created_at", "Date"), { key: "staff", label: "Staff" }, { key: "phone", label: "Phone" }, { key: "amount", label: "Amount", render: (r: any) => money(r.amount) }, { key: "period", label: "For" }, statusCol(), { key: "reference", label: "Receipt / note" }]}
      actions={isOwner(user) ? [{ label: "Approve & send by M-Pesa", onClick: (r: any) => pay(r, "mpesa"), show: (r: any) => r.status === "requested" },
        { label: "Mark paid another way", onClick: (r: any) => pay(r, "manual"), show: (r: any) => r.status === "requested" },
        { label: "Reject", endpoint: (r: any) => `/ops/salaries/${r.id}/approve/`, body: () => ({ reject: true }), show: (r: any) => r.status === "requested", confirm: "Reject this payment?" }] : []}
      fields={[{ name: "profile", type: "select", required: true, label: "Staff", optionsFrom: { endpoint: "/ops/pay-profiles/", label: "name" } }, { name: "amount", type: "number", required: true }, { name: "period", label: "For (e.g. November 2026)" }, { name: "note" }]} /> },
    { value: "staff", label: "Staff", render: () => <ResourcePage title="Staff on payroll" endpoint="/ops/pay-profiles/" canCreate canEdit createLabel="Add staff"
      columns={[{ key: "name", label: "Name" }, { key: "role", label: "Role" }, { key: "phone", label: "M-Pesa number" }, { key: "usual_amount", label: "Usual pay", render: (r: any) => money(r.usual_amount) }]}
      fields={[{ name: "name", required: true }, { name: "phone", required: true }, { name: "role" }, { name: "usual_amount", type: "number" }, { name: "is_active", type: "checkbox", label: "Active" }]} /> },
  ]} />;
}

/* ------------------------------------------------------------------ M-Pesa backup phone */
export function PaymentBackup() {
  const toast = useToast();
  const { user } = useAuth();
  const [made, setMade] = useState<any>(null);
  const [k, setK] = useState(0);
  const recv = useApi<any>("/ops/sms-forwarders/received/", [k]);
  return (
    <div className="space-y-6">
      <PageHeader title="M-Pesa backup phone" subtitle="When Safaricom's payment prompt is down, customers can Send Money / pay your Till instead. A phone with an SMS-forwarding app sends each 'payment received' message here, and NetPilot gives the service automatically." />
      <Alert tone="info">Safety: only payments that match a waiting order (same phone, exact amount, within 30 minutes) give service. Each M-Pesa code works once. Anything else is flagged for you to check.</Alert>
      {isOwner(user) && <Card title="Connect a phone"><Button onClick={async () => { try { setMade(await post("/ops/sms-forwarders/", { name: "Backup phone" })); setK(k + 1); } catch (e) { toast(err(e), "error"); } }}>Connect a phone</Button>
        {made && <div className="mt-4 space-y-2 text-sm"><Alert tone="warning">Copy these now — the key is shown only once.</Alert>
          <p>In the SMS forwarder app, forward messages from <b>MPESA</b> to:</p><pre className="rounded bg-slate-900 p-2 text-xs text-slate-100">{made.post_url}</pre>
          <p>Header <code>X-NetPilot-Phone</code>:</p><div className="rounded bg-slate-100 p-2 text-xs dark:bg-white/5"><Secret value={made.token} /></div>
          <p>Body: <code>{"{\"message\": \"%text%\"}"}</code></p></div>}</Card>}
      <ResourcePage key={k} title="Connected phones" endpoint="/ops/sms-forwarders/" canDelete={isOwner(user)} columns={[{ key: "name", label: "Phone" }, { key: "till_or_number", label: "Receives on" }, { key: "is_active", label: "On", render: (r: any) => r.is_active ? "yes" : "no" }, dateCol("last_seen_at", "Last message")]} />
      <Card title="Payments received on the backup phone"><Table rows={(recv.data || []).map((r: any) => ({ id: r.receipt, ...r }))} empty="Nothing yet." columns={[dateCol("date", "When"), { key: "receipt", label: "M-Pesa code" }, { key: "amount", label: "Amount", render: (r: any) => money(r.amount) }, { key: "phone", label: "From" }, { key: "name", label: "Name" }, { key: "status", label: "Result" }]} /></Card>
    </div>
  );
}

/* ------------------------------------------------------------------ messages */
function SendForm({ onDone }: { onDone: () => void }) {
  const toast = useToast();
  const groups = useApi<any>("/ops/sms-groups/?page_size=200");
  const plans = useApi<any>("/catalog/products/?page_size=300");
  const routers = useApi<any>("/network/router-choices/");
  const bal = useApi<any>("/ops/messages/balance/");
  const [f, setF] = useState<any>({ target: "active", channel: "sms", body: "" });
  const [count, setCount] = useState<number | null>(null);
  useEffect(() => { const t = setTimeout(() => post("/ops/messages/preview/", f).then((r: any) => setCount(r.count)).catch(() => setCount(null)), 300); return () => clearTimeout(t); }, [f.target, f.group, f.product, f.router, f.phones]); // eslint-disable-line
  return (<Card title="New message" action={<span className="text-xs text-slate-500">SMS balance: {bal.data?.text ?? "…"}</span>}>
    <div className="grid gap-3 sm:grid-cols-3">
      <Field label="Send to"><Select value={f.target} onChange={(e) => setF({ ...f, target: e.target.value })} options={[{ value: "all", label: "All customers" }, { value: "active", label: "Active plans" }, { value: "expired", label: "Expired plans" }, { value: "package", label: "Customers on a package" }, { value: "router", label: "Customers on a router" }, { value: "group", label: "SMS group" }, { value: "hotspot", label: "Hotspot buyers (30 days)" }, { value: "phones", label: "Numbers I type" }]} /></Field>
      {f.target === "group" && <Field label="Group"><Select value={f.group || ""} onChange={(e) => setF({ ...f, group: e.target.value })} placeholder="Choose…" options={(groups.data?.results || []).map((g: any) => ({ value: g.id, label: g.name }))} /></Field>}
      {f.target === "package" && <Field label="Package"><Select value={f.product || ""} onChange={(e) => setF({ ...f, product: e.target.value })} placeholder="Choose…" options={(plans.data?.results || []).map((g: any) => ({ value: g.id, label: g.name }))} /></Field>}
      {f.target === "router" && <Field label="Router"><Select value={f.router || ""} onChange={(e) => setF({ ...f, router: e.target.value })} placeholder="Choose…" options={(routers.data?.results || []).map((g: any) => ({ value: g.id, label: g.name }))} /></Field>}
      <Field label="Channel"><Select value={f.channel} onChange={(e) => setF({ ...f, channel: e.target.value })} options={[{ value: "sms", label: "SMS" }, { value: "whatsapp", label: "WhatsApp" }]} /></Field>
      <Field label="Send at (blank = now)"><Input type="datetime-local" value={f.send_at || ""} onChange={(e) => setF({ ...f, send_at: e.target.value })} /></Field>
    </div>
    {f.target === "phones" && <Field label="Phone numbers (one per line)"><Textarea value={f.phones || ""} onChange={(e) => setF({ ...f, phones: e.target.value })} /></Field>}
    <Field label={`Message (${(f.body || "").length} characters, ${Math.max(1, Math.ceil((f.body || "").length / 160))} SMS each)`}><Textarea value={f.body} onChange={(e) => setF({ ...f, body: e.target.value })} /></Field>
    <div className="mt-2 flex items-center gap-3"><Button disabled={!f.body || !count} onClick={async () => { if (!(await confirmAction(`${f.send_at ? "Schedule" : "Send"} to ${count} people?`))) return;
      try { const r = await post("/ops/messages/", { ...f, group: f.group || null, product: f.product || null, router: f.router || null, send_at: f.send_at ? new Date(f.send_at).toISOString() : undefined }); toast(r.status === "scheduled" ? "Scheduled" : `Sent to ${r.sent_count}`, "success"); setF({ ...f, body: "" }); onDone(); } catch (e) { toast(err(e), "error"); } }}>{f.send_at ? "Schedule" : "Send now"}</Button>
      <span className="text-sm text-slate-500">{count == null ? "" : `${count} recipients`}</span></div>
  </Card>);
}
export function Messages() {
  const [k, setK] = useState(0);
  return <TabbedPage title="Send & schedule SMS" subtitle="Message one group, a package, a router's customers or typed numbers — now or later." tabs={[
    { value: "send", label: "Send / schedule", render: () => <div className="space-y-6"><SendForm onDone={() => setK(k + 1)} />
      <ResourcePage key={k} title="Sent & scheduled" endpoint="/ops/messages/" filters={[{ name: "status", label: "Status", options: ["scheduled", "sent", "cancelled", "failed"] }]}
        columns={[dateCol("send_at", "When"), { key: "target", label: "To" }, { key: "body", label: "Message", render: (r: any) => <span className="line-clamp-1 max-w-xs">{r.body}</span> }, statusCol(), { key: "sent_count", label: "Sent" }, { key: "failed_count", label: "Failed" }]}
        actions={[{ label: "Cancel", endpoint: (r: any) => `/ops/messages/${r.id}/cancel/`, show: (r: any) => r.status === "scheduled" }]} /></div> },
    { value: "groups", label: "SMS groups", render: () => <ResourcePage title="SMS groups" endpoint="/ops/sms-groups/" canCreate canEdit canDelete createLabel="Create group"
      columns={[{ key: "name", label: "Group" }, { key: "size", label: "Numbers" }, { key: "description", label: "Notes" }]}
      fields={[{ name: "name", required: true }, { name: "phones", type: "textarea", label: "Phone numbers (one per line)" }, { name: "description" }]} /> },
    { value: "history", label: "SMS history", render: () => <ResourcePage title="Every message sent" endpoint="/notifications/deliveries/" filters={[{ name: "channel", label: "Channel", options: ["sms", "email", "whatsapp", "push"] }, { name: "status", label: "Status", options: ["sent", "failed", "queued", "skipped"] }]}
      columns={[dateCol("created_at", "When"), { key: "channel", label: "Channel" }, { key: "destination", label: "To" }, { key: "body", label: "Message", render: (r: any) => <span className="line-clamp-1 max-w-sm">{r.body}</span> }, statusCol()]} /> },
  ]} />;
}

/* ------------------------------------------------------------------ technicians */
export function Technicians() {
  const { data, loading, reload } = useApi<any>("/ops/technicians/locations/");
  const pts = (data || []).map((t: any) => ({ lat: Number(t.latitude), lng: Number(t.longitude), label: `${t.technician} — ${t.status}${t.job ? ` (${t.job}, ${t.customer})` : ""} · ${dt(t.at)}`, status: t.job ? "offline" : "online" }));
  return (<div className="space-y-4">
    <PageHeader title="Track technicians" subtitle="Where each technician is (they share their location from the technician portal while on duty)." actions={<Button variant="outline" onClick={reload}>Refresh</Button>} />
    {loading ? <Loading /> : <><CoverageMap points={pts} height={480} />
      <Card><Table rows={(data || []).map((t: any, i: number) => ({ id: i, ...t }))} empty="No technician has shared a location in the last 12 hours." columns={[{ key: "technician", label: "Technician" }, { key: "status", label: "Status" }, { key: "job", label: "Job" }, { key: "customer", label: "Customer" }, dateCol("at", "Last update")]} /></Card></>}
  </div>);
}
export function ShareLocation() {
  const toast = useToast();
  const [on, setOn] = useState(false);
  useEffect(() => {
    if (!on || !navigator.geolocation) return;
    const send = () => navigator.geolocation.getCurrentPosition((p) => post("/ops/technicians/locations/", { latitude: p.coords.latitude, longitude: p.coords.longitude, accuracy: p.coords.accuracy }).catch(() => {}), () => { toast("Location permission was refused", "error"); setOn(false); });
    send(); const t = setInterval(send, 120000); return () => clearInterval(t);
  }, [on]); // eslint-disable-line
  return <Button variant={on ? "outline" : "primary"} size="sm" onClick={() => setOn(!on)}>{on ? "Stop sharing my location" : "Share my location (on duty)"}</Button>;
}

/* ------------------------------------------------------------------ troubleshooting */
const GUIDE: [string, string[]][] = [
  ["Phone says \"Private DNS server cannot be accessed\"", ["Only that phone is stuck while others in the house work: it has Private DNS turned on and insists on an outside DNS server.", "This happens most when the customer has expired — only normal DNS and the payment page get through, so the phone shows nothing.", "Fix on the phone: Settings → Connections → More connection settings → Private DNS → Off → Save.", "Can't find it? Search \"Private DNS\" in the Settings search bar, choose Off, save.", "Then switch Wi-Fi off and on. Websites load again (or the payment page opens if they've expired)."]],
  ["Connected to Wi-Fi but no internet", ["Open NetPilot → Router tools → Diagnostics for that router.", "If 'Internet reaches the router' fails: check the Starlink dish, its cable and ether1.", "If name lookups fail: IP → DNS, tick Allow Remote Requests, servers 1.1.1.1 and 8.8.8.8.", "If the address pool is full: shorten DHCP lease time to 30 minutes or enlarge the pool."]],
  ["Sign-in page doesn't open", ["Phone: forget the network and join again, then open any http:// site or type wifi.login.", "Router: IP → Hotspot → Servers — make sure it's enabled (Router tools → Hotspot on).", "Re-upload login.html from NetPilot → Hotspot → Locations → Router setup."]],
  ["Customer paid but isn't online", ["Find the payment in Sales reports → By period. If it's 'review', the amount didn't match — check with the customer.", "If M-Pesa prompts are failing, connect the M-Pesa backup phone.", "Check the RADIUS log for that login: 'Reject' means their plan isn't active."]],
  ["Expired customer still online", ["NetPilot signs them out within 2–5 minutes; check Security & fraud for an alert.", "Make sure the router uses RADIUS (setup script) so it enforces the end time itself.", "Router tools → Explore → ppp/secret: no logins should exist that NetPilot didn't make."]],
  ["Home router keeps dropping", ["Self-healing restarts it automatically; see Network → Self-healing for what it tried.", "Check signal and power at the home; a technician job is raised if it doesn't recover."]],
  ["Slow internet for everyone", ["Router tools → QoS: paste the fair-sharing rules so one user can't slow everyone.", "Check the router's CPU in Diagnostics; above 85% means the router is too small.", "Consider a second internet line: Router tools → Load balance."]],
];
export function Troubleshoot() {
  const [open, setOpen] = useState<number | null>(0);
  return (<div className="space-y-4">
    <PageHeader title="Troubleshooting guide" subtitle="Common problems and what to do. For live checks of a router, open Network → Router tools → Diagnostics." />
    {GUIDE.map(([t, steps], i) => (<Card key={t}><button className="flex w-full justify-between text-left font-semibold" onClick={() => setOpen(open === i ? null : i)}>{t}<span>{open === i ? "−" : "+"}</span></button>
      {open === i && <ol className="mt-3 list-decimal space-y-1 pl-5 text-sm">{steps.map((s) => <li key={s}>{s}</li>)}</ol>}</Card>))}
  </div>);
}

/* ------------------------------------------------------------------ stock, shop, expenses */
export function Inventory() {
  const low = useApi<any>("/ops/stock-movements/low/?at=3");
  return <TabbedPage title="Stock & assets" subtitle="Routers, cables and equipment: what's in stock, what came in and went out, purchase orders and company assets." tabs={[
    { value: "items", label: "Items", render: () => <ResourcePage title="Stock items" endpoint="/coverage/inventory/" canCreate canEdit createLabel="Add item"
      columns={[{ key: "name", label: "Item" }, { key: "sku", label: "SKU" }, { key: "category", label: "Category" }, { key: "quantity", label: "Qty" }, { key: "unit_cost", label: "Unit cost", render: (r: any) => money(r.unit_cost) }, { key: "location", label: "Where" }, statusCol()]}
      fields={[{ name: "name", required: true }, { name: "sku", required: true }, { name: "category", required: true, hint: "router, cpe, ap, cable…" }, { name: "quantity", type: "number" }, { name: "unit_cost", type: "number" }, { name: "serial_number" }, { name: "location" }]} /> },
    { value: "moves", label: "Stock in / out", render: () => <ResourcePage title="Stock movements" endpoint="/ops/stock-movements/" canCreate createLabel="Record stock in / out"
      filters={[{ name: "kind", label: "Type", options: ["in", "out", "sale", "adjust", "transfer"] }]}
      columns={[dateCol("created_at", "When"), { key: "item_name", label: "Item" }, { key: "kind", label: "Type" }, { key: "quantity", label: "Change" }, { key: "balance_after", label: "Left" }, { key: "reason", label: "Reason" }]}
      fields={[{ name: "item", type: "select", required: true, optionsFrom: { endpoint: "/coverage/inventory/", label: "name" } }, { name: "kind", type: "select", required: true, options: [{ value: "in", label: "Stock in" }, { value: "out", label: "Stock out" }, { value: "adjust", label: "Correct the count (new quantity)" }, { value: "transfer", label: "Move to another place" }] }, { name: "quantity", type: "number", required: true }, { name: "reason" }, { name: "to_location", label: "New place (transfers)" }]} /> },
    { value: "low", label: `Low stock${low.data?.length ? ` (${low.data.length})` : ""}`, render: () => <Card><Table rows={low.data || []} empty="Everything is well stocked." columns={[{ key: "name", label: "Item" }, { key: "sku", label: "SKU" }, { key: "quantity", label: "Left" }, { key: "location", label: "Where" }]} /></Card> },
    { value: "po", label: "Purchase orders", render: () => <ResourcePage title="Purchase orders" endpoint="/ops/purchase-orders/" canCreate canEdit createLabel="New purchase order"
      columns={[{ key: "number", label: "PO #" }, dateCol("created_at", "Date"), { key: "supplier_name", label: "Supplier" }, { key: "total", label: "Total", render: (r: any) => money(r.total) }, statusCol()]}
      actions={[{ label: "Mark received (adds stock)", endpoint: (r: any) => `/ops/purchase-orders/${r.id}/receive/`, show: (r: any) => r.status !== "received", confirm: "Add these items to stock and record the expense?" }]}
      fields={[{ name: "supplier", type: "select", optionsFrom: { endpoint: "/payments/suppliers/", label: "name" } }, { name: "lines", type: "json", label: "Items", hint: '[{"item": 1, "name": "Router", "quantity": 10, "unit_cost": 2500}]' }, { name: "status", type: "select", options: ["draft", "ordered", "cancelled"] }, { name: "notes" }]} /> },
    { value: "assets", label: "Assets", render: () => <ResourcePage title="Company assets" endpoint="/ops/assets/" canCreate canEdit createLabel="Add asset"
      columns={[{ key: "name", label: "Asset" }, { key: "tag", label: "Tag" }, { key: "category", label: "Category" }, { key: "purchase_cost", label: "Cost", render: (r: any) => money(r.purchase_cost) }, { key: "value_now", label: "Value now", render: (r: any) => money(r.value_now) }, { key: "location", label: "Where" }, statusCol()]}
      fields={[{ name: "name", required: true }, { name: "tag" }, { name: "category" }, { name: "purchase_cost", type: "number" }, { name: "purchase_date", type: "date" }, { name: "useful_life_years", type: "number" }, { name: "location" }, { name: "status", type: "select", options: ["active", "maintenance", "retired", "disposed"] }, { name: "warranty_until", type: "date" }, { name: "notes" }]} /> },
    { value: "suppliers", label: "Suppliers", render: () => <ResourcePage title="Suppliers" endpoint="/payments/suppliers/" canCreate canEdit canDelete createLabel="Add supplier" columns={[{ key: "name", label: "Name" }, { key: "phone", label: "Phone" }, { key: "email", label: "Email" }]} fields={[{ name: "name", required: true }, { name: "phone" }, { name: "email", type: "email" }]} /> },
  ]} />;
}

export function Shop() {
  const toast = useToast();
  const items = useApi<any>("/coverage/inventory/?page_size=300&status=in_stock");
  const [cart, setCart] = useState<any[]>([]);
  const [pay, setPay] = useState<any>({ method: "cash" });
  const [k, setK] = useState(0);
  const z = useApi<any>("/ops/shop-sales/zreport/", [k]);
  const total = cart.reduce((s, c) => s + c.quantity * c.price, 0);
  const add = (i: any) => setCart((c) => { const ex = c.find((x) => x.item === i.id); return ex ? c.map((x) => x.item === i.id ? { ...x, quantity: x.quantity + 1 } : x) : [...c, { item: i.id, name: i.name, quantity: 1, price: Number(i.unit_cost) || 0 }]; });
  return <TabbedPage title="Shop till" subtitle="Sell routers, cables and vouchers at the counter — cash, M-Pesa or both. Stock goes down automatically." tabs={[
    { value: "till", label: "Till", render: () => (<div className="grid gap-6 lg:grid-cols-5">
      <Card className="lg:col-span-3" title="Items">{items.loading ? <Loading /> : <div className="grid gap-2 sm:grid-cols-3">{(items.data?.results || []).map((i: any) => (
        <button key={i.id} disabled={i.quantity <= 0} onClick={() => add(i)} className="rounded-xl border border-slate-200 p-3 text-left text-sm hover:border-electric-400 disabled:opacity-40 dark:border-white/10"><b>{i.name}</b><div className="text-xs text-slate-500">{kes(i.unit_cost)} · {i.quantity} left</div></button>))}
        {!items.data?.results?.length && <p className="text-sm text-slate-500">Add stock items in Inventory first.</p>}</div>}</Card>
      <Card className="lg:col-span-2" title={`Sale — ${kes(total)}`}>
        {cart.map((c, i) => <div key={c.item} className="mb-2 flex items-center gap-2 text-sm"><span className="flex-1">{c.name}</span>
          <Input type="number" className="w-16" value={c.quantity} onChange={(e) => setCart(cart.map((x, j) => j === i ? { ...x, quantity: Number(e.target.value) } : x))} />
          <Input type="number" className="w-24" value={c.price} onChange={(e) => setCart(cart.map((x, j) => j === i ? { ...x, price: Number(e.target.value) } : x))} />
          <button aria-label="Remove" onClick={() => setCart(cart.filter((_, j) => j !== i))}>✕</button></div>)}
        <Field label="Payment"><Select value={pay.method} onChange={(e) => setPay({ ...pay, method: e.target.value })} options={[{ value: "cash", label: "Cash" }, { value: "mpesa", label: "M-Pesa" }, { value: "split", label: "Cash + M-Pesa" }]} /></Field>
        {pay.method === "split" && <div className="grid grid-cols-2 gap-2"><Field label="Cash"><Input type="number" value={pay.cash_amount || ""} onChange={(e) => setPay({ ...pay, cash_amount: e.target.value })} /></Field><Field label="M-Pesa"><Input type="number" value={pay.mobile_amount || ""} onChange={(e) => setPay({ ...pay, mobile_amount: e.target.value })} /></Field></div>}
        {pay.method !== "cash" && <><Field label="M-Pesa code (if already paid)"><Input value={pay.mobile_reference || ""} onChange={(e) => setPay({ ...pay, mobile_reference: e.target.value })} /></Field>
          <Field label="Or customer's phone (send a prompt)"><Input value={pay.phone || ""} onChange={(e) => setPay({ ...pay, phone: e.target.value })} /></Field></>}
        <Field label="Customer name (optional)"><Input value={pay.customer_name || ""} onChange={(e) => setPay({ ...pay, customer_name: e.target.value })} /></Field>
        <Button disabled={!cart.length} onClick={async () => { try { const s = await post("/ops/shop-sales/", { ...pay, lines: cart }); toast(s.status === "waiting" ? "M-Pesa prompt sent — the sale completes when they pay" : `Sale ${s.number} done`, "success"); setCart([]); setK(k + 1); items.reload(); } catch (e) { toast(err(e), "error"); } }}>Complete sale</Button>
      </Card></div>) },
    { value: "sales", label: "Sales history", render: () => <ResourcePage key={k} title="Sales" endpoint="/ops/shop-sales/" filters={[{ name: "method", label: "Payment", options: ["cash", "mpesa", "split"] }]}
      columns={[dateCol("created_at", "When"), { key: "number", label: "Sale #" }, { key: "customer_name", label: "Customer" }, { key: "total", label: "Total", render: (r: any) => money(r.total) }, { key: "method", label: "Payment" }, statusCol(), { key: "cashier_name", label: "Cashier" }]}
      actions={[{ label: "Cancel sale (returns stock)", endpoint: (r: any) => `/ops/shop-sales/${r.id}/void/`, show: (r: any) => r.status !== "void", confirm: "Cancel this sale and put the items back in stock?" }]} /> },
    { value: "z", label: "Z-report & cash drawer", render: () => z.loading || !z.data ? <Loading /> : <ZReport z={z.data} onDone={() => setK(k + 1)} /> },
  ]} />;
}
function ZReport({ z, onDone }: { z: any; onDone: () => void }) {
  const toast = useToast();
  const [f, setF] = useState<any>({ opening_cash: z.drawer?.opening_cash || "", counted_cash: z.drawer?.counted_cash || "" });
  return (<div className="space-y-4">
    <div className="grid gap-4 sm:grid-cols-4"><Stat label="Sales today" value={num(z.sales)} /><Stat label="Total" value={money(z.total)} tone="green" /><Stat label="Cash in" value={money(z.cash_in)} tone="amber" /><Stat label="M-Pesa" value={money(z.mobile)} tone="blue" /></div>
    <div className="grid gap-6 lg:grid-cols-2">
      <Card title="By item"><Table rows={z.by_item.map((r: any, i: number) => ({ id: i, ...r }))} empty="No sales today." columns={[{ key: "item", label: "Item" }, { key: "quantity", label: "Qty" }, { key: "revenue", label: "Revenue", render: (r: any) => money(r.revenue) }]} /></Card>
      <Card title="Close the cash drawer">
        <div className="grid grid-cols-2 gap-3"><Field label="Opening cash (float)"><Input type="number" value={f.opening_cash} onChange={(e) => setF({ ...f, opening_cash: e.target.value })} /></Field>
          <Field label="Counted cash now"><Input type="number" value={f.counted_cash} onChange={(e) => setF({ ...f, counted_cash: e.target.value })} /></Field></div>
        <Field label="Notes"><Input value={f.notes || ""} onChange={(e) => setF({ ...f, notes: e.target.value })} /></Field>
        <Button onClick={async () => { try { const d = await post("/ops/shop-sales/close_day/", f); toast(Number(d.difference) === 0 ? "Drawer balances" : `Difference: ${moneyText(d.difference)}`, Number(d.difference) === 0 ? "success" : "error"); onDone(); } catch (e) { toast(err(e), "error"); } }}>Save reconciliation</Button>
        {z.drawer && <p className="mt-3 text-sm">Expected {money(z.drawer.expected_cash)} · counted {money(z.drawer.counted_cash)} · <b className={Number(z.drawer.difference) === 0 ? "text-emerald-600" : "text-red-600"}>difference {money(z.drawer.difference)}</b></p>}
      </Card></div>
    <Button variant="outline" onClick={() => window.print()}>Print</Button>
  </div>);
}

export function Budgets() {
  return <TabbedPage title="Expenses & budgets" subtitle="What the business spends, monthly budgets per category, and bills that repeat." tabs={[
    { value: "expenses", label: "Expenses", render: () => <ResourcePage title="Expenses" endpoint="/payments/expenses/" canCreate canEdit createLabel="Add expense"
      columns={[{ key: "expense_date", label: "Date" }, { key: "category", label: "Category" }, { key: "description", label: "What" }, { key: "amount", label: "Amount", render: (r: any) => money(r.amount) }]}
      fields={[{ name: "category", type: "select", required: true, options: ["upstream", "equipment", "power", "rent", "salaries", "transport", "marketing", "licensing", "software", "maintenance", "other"] }, { name: "description", required: true }, { name: "amount", type: "number", required: true }, { name: "tax_amount", type: "number" }, { name: "expense_date", type: "date", required: true }, { name: "supplier", type: "select", optionsFrom: { endpoint: "/payments/suppliers/", label: "name" } }]} /> },
    { value: "budgets", label: "Budgets", render: () => <ResourcePage title="Monthly budgets" endpoint="/ops/budgets/" canCreate canEdit canDelete createLabel="Add budget"
      columns={[{ key: "month", label: "Month" }, { key: "category", label: "Category" }, { key: "amount", label: "Budget", render: (r: any) => money(r.amount) }, { key: "spent", label: "Spent", render: (r: any) => <span className={Number(r.spent) > Number(r.amount) ? "font-semibold text-red-600" : ""}>{money(r.spent)}</span> }, { key: "notes", label: "Notes" }]}
      fields={[{ name: "month", type: "date", required: true, hint: "Pick the 1st of the month" }, { name: "category", type: "select", required: true, options: ["upstream", "equipment", "power", "rent", "salaries", "transport", "marketing", "licensing", "software", "maintenance", "other"] }, { name: "amount", type: "number", required: true }, { name: "notes" }]} /> },
    { value: "recurring", label: "Recurring bills", render: () => <ResourcePage title="Recurring expenses" endpoint="/ops/recurring-expenses/" canCreate canEdit canDelete createLabel="Add recurring bill"
      columns={[{ key: "title", label: "Bill" }, { key: "amount", label: "Amount", render: (r: any) => money(r.amount) }, { key: "period", label: "Every" }, { key: "next_due", label: "Next due" }, { key: "is_active", label: "On", render: (r: any) => r.is_active ? "yes" : "no" }]}
      fields={[{ name: "title", required: true }, { name: "category", type: "select", options: ["upstream", "equipment", "power", "rent", "salaries", "transport", "marketing", "licensing", "software", "maintenance", "other"] }, { name: "amount", type: "number", required: true }, { name: "period", type: "select", options: ["daily", "weekly", "monthly", "quarterly", "yearly"] }, { name: "next_due", type: "date", required: true }, { name: "supplier", type: "select", optionsFrom: { endpoint: "/payments/suppliers/", label: "name" } }, { name: "is_active", type: "checkbox", label: "On" }]} /> },
  ]} />;
}

/* ------------------------------------------------------------------ housekeeping */
export function SitePages() {
  return <ResourcePage title="Site pages" subtitle="Text customers see: registration info, how to buy a voucher, announcement, terms and privacy. Public at /info/<name>." endpoint="/ops/pages/" lookup="slug" canCreate canEdit createLabel="Add page"
    columns={[{ key: "title", label: "Page" }, { key: "slug", label: "Address", render: (p: any) => <a className="link" href={`/info/${p.slug}`} target="_blank" rel="noreferrer">/info/{p.slug}</a> }, { key: "is_published", label: "Public", render: (p: any) => p.is_published ? "yes" : "no" }, dateCol("updated_at", "Updated")]}
    fields={[{ name: "title", required: true }, { name: "slug", required: true, createOnly: true, hint: "lowercase, e.g. terms" }, { name: "body", type: "textarea" }, { name: "is_published", type: "checkbox", label: "Public" }]} />;
}
export function Notebook() {
  return <ResourcePage title="My notebook" subtitle="Private notes only you can see." endpoint="/ops/notes/" canCreate canEdit canDelete createLabel="Add note"
    columns={[{ key: "title", label: "Note" }, { key: "body", label: "Text", render: (n: any) => <span className="line-clamp-1 max-w-md">{n.body}</span> }, { key: "pinned", label: "Pinned", render: (n: any) => n.pinned ? "📌" : "" }, dateCol("updated_at", "Updated")]}
    fields={[{ name: "title", required: true }, { name: "body", type: "textarea" }, { name: "pinned", type: "checkbox", label: "Pin to top" }]} />;
}
export function RecycleBin() {
  const { user } = useAuth();
  return <ResourcePage title="Recycle bin" subtitle="Deleted customers, packages, routers, suppliers and more are kept here so they can be put back." endpoint="/ops/recycle-bin/"
    columns={[dateCol("created_at", "Deleted"), { key: "model_label", label: "Type" }, { key: "summary", label: "What" }, { key: "deleted_by_name", label: "By" }, { key: "restored_at", label: "Restored", render: (r: any) => r.restored_at ? dt(r.restored_at) : "" }]}
    actions={isOwner(user) ? [{ label: "Put back", endpoint: (r: any) => `/ops/recycle-bin/${r.id}/restore/`, show: (r: any) => !r.restored_at, confirm: "Restore this record?" }] : []} />;
}
export function Sessions() {
  const toast = useToast();
  const { data, loading, reload } = useApi<any>("/ops/sessions/");
  return (<div className="space-y-4"><PageHeader title="Where I'm signed in" subtitle="Every sign-in to your account that's still valid." actions={<Button variant="danger" onClick={async () => {
    if (!(await confirmAction("Sign out everywhere else? You'll stay signed in here."))) return;
    const keep = tokens.get()?.refresh || "";
    try { const r = await post("/ops/sessions/", { keep_refresh: keep }); toast(`Signed out ${r.signed_out} other session(s)`, "success"); reload(); } catch (e) { toast(err(e), "error"); } }}>Sign out everywhere else</Button>} />
    {loading ? <Loading /> : <Card><Table rows={data || []} columns={[dateCol("signed_in_at", "Signed in"), dateCol("expires_at", "Expires"), { key: "active", label: "Status", render: (r: any) => r.active ? <Badge tone="green">active</Badge> : <Badge>signed out</Badge> }]} /></Card>}
  </div>);
}
