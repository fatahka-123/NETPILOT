"use client";
/** The "Favorites" pages from hotspot billing panels, rebuilt for NetPilot. */
import { DeleteRouterDialog, useCanDeleteRouter } from "@/components/ops/DeleteRouter";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { confirmAction } from "@/components/Dialogs";
import { Alert, Badge, Button, Card, ErrorState, Field, Input, Loading, Modal, PageHeader, Pagination, SecretScript, Select, Stat, Table, Textarea, useToast } from "@/components/ui";
import { API_BASE, api, download, post, tokens, upload } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { date, dt, kes, num, money } from "@/lib/format";
import { useApi, useUnsavedEdits } from "@/lib/hooks";
import { QRCodeSVG } from "qrcode.react";
import { TelegramSetup } from "@/components/ops/Renewals";

const err = (e: any) => e?.message || "Something went wrong";
const isOwner = (u: any) => ["super_admin", "isp_owner"].includes(u?.role || "");
function useRouters() { return (useApi<any>("/network/router-choices/").data?.results || []) as any[]; }

/* ------------------------------------------------------------------ automatic messages & reminders */
export function AutoNotifications() {
  const toast = useToast();
  const { data, loading, reload } = useApi<any>("/ops/auto-notifications/");
  const [msgs, setMsgs] = useState<any[] | null>(null);
  const [s, setS] = useState<any>(null);
  // Only take the server's copy while nothing is being edited: a background refresh must not undo unsaved changes.
  const [dirty, setDirty] = useState(false);
  useUnsavedEdits(dirty);
  useEffect(() => { if (data && !dirty) { setMsgs(data.messages); setS({ ...data.settings, reminder_days: data.settings.reminder_days.map((d: number) => +d.toFixed(2)).join(", ") }); } }, [data]); // eslint-disable-line react-hooks/exhaustive-deps
  if (loading || !msgs || !s) return <Loading />;
  const save = async () => {
    try { await post("/ops/auto-notifications/", { ...s, reminder_days: String(s.reminder_days).split(",").map((x) => parseFloat(x)).filter((x) => x > 0), messages: msgs }); toast("Saved", "success"); setDirty(false); reload(); }
    catch (e) { toast(err(e), "error"); }
  };
  return (
    <div className="space-y-6" onChangeCapture={() => setDirty(true)}>
      <PageHeader title="Automatic messages & reminders" subtitle="Every message NetPilot sends by itself: edit the words, switch any off, and choose when reminders go out." actions={<Button onClick={save}>Save all</Button>} />
      <Alert tone="info">Symbols like ™ © €, curly quotes, dashes and emojis are changed to plain text before an SMS is sent (they would make each SMS cost more and some networks drop them). WhatsApp messages go as typed. Use <code>[[name]]</code> or <code>{"{name}"}</code> for the customer's details.</Alert>
      <Card title="When and how">
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Send by" hint="Applies to all automatic messages"><Select value={s.channel} onChange={(e) => setS({ ...s, channel: e.target.value })} options={[{ value: "both", label: "SMS and WhatsApp" }, { value: "sms", label: "SMS only" }, { value: "whatsapp", label: "WhatsApp only" }, { value: "none", label: "None (app only)" }]} /></Field>
          <Field label="Reminder days before expiry" hint="e.g. 7, 3, 1 (0.1 = about 2 hours)"><Input value={s.reminder_days} onChange={(e) => setS({ ...s, reminder_days: e.target.value })} /></Field>
          <Field label="Unpaid reminder: days after expiry" hint="0 = off"><Input type="number" value={s.unpaid_days} onChange={(e) => setS({ ...s, unpaid_days: e.target.value })} /></Field>
        </div>
        <div className="mt-3 flex flex-wrap gap-5 text-sm">
          {[["pppoe", "Messages for PPPoE customers"], ["static", "Messages for Static IP customers"], ["hotspot", "Messages for Hotspot buyers"], ["renew_link", "Add a one-tap renew link (no login)"],
            ["hotspot_login_link", "Add a tap-to-connect link to Hotspot activation SMS"], ["data_reminders", "Hotspot: 70% data used reminder"], ["time_reminders", "Hotspot: 10 minutes left reminder"]].map(([k, l]) => (
            <label key={k} className="flex items-center gap-2"><input type="checkbox" checked={!!s[k]} onChange={(e) => setS({ ...s, [k]: e.target.checked })} />{l}</label>))}
        </div>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          {s.renew_link && <Field label="Renew link text"><Input value={s.renew_text} onChange={(e) => setS({ ...s, renew_text: e.target.value })} /></Field>}
          {s.hotspot_login_link && <Field label="Hotspot router address" hint="Gateway IP of the guest network, e.g. 10.5.50.1"><Input value={s.hotspot_ip} onChange={(e) => setS({ ...s, hotspot_ip: e.target.value })} /></Field>}
        </div>
      </Card>
      <Card title="Activation watch" subtitle="NetPilot checks every 15 minutes and acts on its own.">
        <div className="space-y-3 text-sm">
          {[["watch_never_connected", "Tell me when a customer paid but hasn't come online 6 hours after the plan started"],
            ["watch_offline", "Paying home customers offline too long: send them an \"is everything OK?\" WhatsApp and open a fault ticket"],
            ["outage_drafts", "After a router outage of 30+ minutes, prepare the compensation for me to approve"],
            ["auto_renew", "Send the one-tap renew link when a home plan ends, and again 3 days later if not renewed"],
            ["heavy_alert", "Each morning, tell me who used far more data than usual yesterday (nothing is changed for them)"]].map(([k, l]) => (
            <label key={k} className="flex items-start gap-2"><input type="checkbox" className="mt-0.5" checked={!!s[k]} onChange={(e) => setS({ ...s, [k]: e.target.checked })} data-testid={`watch-${k}`} />{l}</label>))}
          <div className="grid gap-3 sm:grid-cols-2">
            {s.watch_offline && <Field label="Offline for how long (hours)" hint="6 to 168"><Input type="number" min="6" max="168" value={s.offline_hours} onChange={(e) => setS({ ...s, offline_hours: e.target.value })} /></Field>}
            {s.heavy_alert && <Field label="Heavy user: at least (GB in a day)" hint="And at least 3× their usual daily use"><Input type="number" min="1" max="1000" value={s.heavy_min_gb} onChange={(e) => setS({ ...s, heavy_min_gb: e.target.value })} /></Field>}
            {s.auto_renew && <Field label="Renew links go by"><Select value={s.auto_renew_channel} onChange={(e) => setS({ ...s, auto_renew_channel: e.target.value })} options={[{ value: "whatsapp", label: "WhatsApp" }, { value: "sms", label: "SMS (costs per message)" }, { value: "telegram", label: "Telegram (customers who connected it)" }]} /></Field>}
          </div>
        </div>
      </Card>
      {msgs.map((m, i) => (
        <Card key={m.code} title={m.title} subtitle={m.when} action={<label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={m.enabled} onChange={(e) => setMsgs(msgs.map((x, j) => j === i ? { ...x, enabled: e.target.checked } : x))} />Send</label>}>
          <Textarea value={m.text} onChange={(e) => setMsgs(msgs.map((x, j) => j === i ? { ...x, text: e.target.value } : x))} rows={3} />
          <p className="mt-1 text-xs text-slate-500">Can use: {m.placeholders.map((p: string) => <code key={p} className="mr-1 cursor-pointer rounded bg-slate-100 px-1 dark:bg-white/10" onClick={() => setMsgs(msgs.map((x, j) => j === i ? { ...x, text: `${x.text} [[${p}]]` } : x))}>[[{p}]]</code>)} · {m.text.length} characters</p>
        </Card>))}
      <Button onClick={save}>Save all</Button>
    </div>
  );
}

/* ------------------------------------------------------------------ SMS & WhatsApp setup */
export function SmsSetup() {
  // Telegram (bot) lives here with the other customer-message channels.
  const bal = useApi<any>("/ops/messages/balance/");
  return (
    <div className="space-y-4">
      <PageHeader title="SMS & WhatsApp setup" subtitle="How customer messages work, and where to change each setting." />
      <div className="grid gap-4 md:grid-cols-2">
        <Card title="Automatic sending"><p className="text-sm">Every automatic message (expiry, reminders, payment received, Wi-Fi codes) is set in <Link className="link" href="/admin/ops/auto-notifications">Automatic messages & reminders</Link>. Switch one off there and it isn't sent.</p></Card>
        <Card title="One channel only"><p className="text-sm">Choose <b>SMS only</b>, <b>WhatsApp only</b>, both, or none at the top of <Link className="link" href="/admin/ops/auto-notifications">Automatic messages</Link>.</p></Card>
        <Card title="Per product"><p className="text-sm">Turn messages off for PPPoE, Static IP or Hotspot customers separately — same page, "When and how".</p></Card>
        <Card title="Hotspot data & time reminders"><p className="text-sm">"70% of your data is used" and "10 minutes left" SMS for Wi-Fi buyers — tick them under "When and how".</p></Card>
        <Card title="Outage and announcement messages"><p className="text-sm">One-off notices go from <Link className="link" href="/admin/ops/messages">Send & schedule SMS</Link> (to everyone, a package, a router's customers or a group).</p></Card>
        <Card title="SMS gateway" subtitle={`Balance: ${bal.data?.text ?? "…"}`}><ol className="list-decimal space-y-1 pl-5 text-sm"><li>Open <Link className="link" href="/admin/settings">Settings & integrations</Link> → SMS.</li><li>Enter your provider details (Africa's Talking username, API key, sender ID) and switch it from Demo to Live.</li><li>Send yourself a test from Send & schedule SMS.</li><li>Some sender names need approval from the network; if messages fail, ask your provider.</li></ol></Card>
        <Card title="WhatsApp"><ol className="list-decimal space-y-1 pl-5 text-sm"><li>Open <Link className="link" href="/admin/whatsapp">WhatsApp</Link> → Settings and connect your WhatsApp Business number.</li><li>Customers can then get messages and chat with support there.</li></ol></Card>
        <Card title="Tip"><p className="text-sm">After changing anything, test with one account first to see the exact message and channel.</p></Card>
      </div>
      <TelegramSetup />
    </div>
  );
}

/* ------------------------------------------------------------------ tutorials */
const GUIDES: [string, string, string, string][] = [
  ["Getting started", "Set up NetPilot in a day", "Add your company details, connect M-Pesa, add your first router, create plans, then test a purchase.", "/admin/go-live"],
  ["Getting started", "What's new", "Self-healing network, phone app with notifications, folding side panel, agents, TV passes and more.", "/admin"],
  ["Hotspot", "Open a Wi-Fi venue", "Create a location, run the router script, upload the sign-in page, add packages.", "/admin/hotspot/setup"],
  ["Hotspot", "Compensate Wi-Fi buyers after an outage", "Add the lost minutes to everyone affected in one step.", "/admin/ops/compensate"],
  ["Hotspot", "Watch your access points", "Add each access point so you see one drop before customers call.", "/admin/hotspot/access-points"],
  ["Hotspot", "Use a Tenda or TP-Link as an access point", "Put it in access-point mode (no DHCP) and plug it into the hotspot port so the sign-in page loads.", "/admin/hotspot/access-points"],
  ["Hotspot", "Night and weekend plans", "Show a package only at set times on the sign-in page.", "/admin/ops/plan-schedule"],
  ["Device binding", "Connect smart TVs and decoders", "Sell a TV pass; the device is let through until its time ends.", "/admin/ops/device-passes"],
  ["Device binding", "Fix a TV pass on the wrong device", "Paste the M-Pesa code and the right MAC address.", "/admin/ops/device-passes"],
  ["PPPoE & Static", "Import customers from your router", "Bring PPPoE logins in from a MikroTik or a spreadsheet.", "/admin/ops/import"],
  ["PPPoE & Static", "Expired customer still has internet", "Check the router and put the payment-page rules back.", "/admin/ops/expired-check"],
  ["PPPoE & Static", "Phone says 'Private DNS cannot be accessed'", "Turn off Private DNS on that phone.", "/admin/ops/troubleshoot"],
  ["Payments", "When M-Pesa prompts fail", "Connect a backup phone so Send Money payments still work.", "/admin/ops/payment-backup"],
  ["Payments", "One-tap renew links", "Customers renew from the SMS without logging in.", "/admin/ops/auto-notifications"],
  ["Bandwidth & QoS", "Fair sharing when the line is busy", "Paste the fair-sharing rules so calls go first and nobody hogs the line.", "/admin/ops/router-tools?tab=qos"],
  ["Bandwidth & QoS", "Add a second internet line", "Backup or load-sharing with fibre, 4G or a second dish.", "/admin/ops/router-tools?tab=lb"],
  ["MikroTik basics", "Install NetPilot on a new MikroTik", "Paste one command and the router sets itself up.", "/admin/ops/self-install"],
  ["MikroTik basics", "Replace a broken router", "Switch the old one off, then configure the new one with the same details.", "/admin/ops/routers"],
  ["MikroTik basics", "Look inside a router", "IP addresses, PPPoE logins, queues and more — read-only, passwords hidden.", "/admin/ops/router-tools?tab=explore"],
  ["Notifications", "Set up SMS", "Connect your SMS provider and test it.", "/admin/ops/sms-setup"],
  ["Notifications", "Edit automatic messages", "Change the words and turn messages on or off.", "/admin/ops/auto-notifications"],
  ["Remote access", "Reach a router behind Starlink", "Use the site agent: NetPilot talks to the router through it.", "/admin/ops/routers"],
  ["Router tools & troubleshooting", "Router shows offline", "Check power, cable, and run Diagnostics.", "/admin/ops/routers"],
  ["Router tools & troubleshooting", "Automatic router backups", "Saved daily; download one to rebuild a router.", "/admin/ops/backups"],
  ["Settings & admin", "Staff logins and permissions", "Create staff accounts and choose what each role can open.", "/admin/employees"],
  ["Settings & admin", "Stock and expenses", "Track equipment and what the business spends.", "/admin/ops/inventory"],
  ["Users & plans", "Create plans", "Home plans, hotspot packages, speeds and prices.", "/admin/packages"],
  ["Users & plans", "Voucher agents", "Let sellers buy codes from a paid float.", "/admin/ops/agents"],
  ["Business & growth", "Mistakes that hurt small ISPs", "Under-pricing, no backup link, slow support and unpaid users online — and how NetPilot helps avoid them.", "/admin/reports"],
  ["Business & growth", "Leads to customers", "Record every enquiry and convert it in one click.", "/admin/ops/leads"],
];
export function Tutorials() {
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("");
  const cats = Array.from(new Set(GUIDES.map((g) => g[0])));
  const shown = GUIDES.filter((g) => (!cat || g[0] === cat) && (!q || `${g[1]} ${g[2]}`.toLowerCase().includes(q.toLowerCase())));
  return (<div className="space-y-4">
    <PageHeader title="Tutorials" subtitle={`${GUIDES.length} short guides — each opens the page where you do it.`} />
    <div className="flex flex-wrap gap-2"><Button size="sm" variant={!cat ? "primary" : "outline"} onClick={() => setCat("")}>All {GUIDES.length}</Button>
      {cats.map((c) => <Button key={c} size="sm" variant={cat === c ? "primary" : "outline"} onClick={() => setCat(c)}>{c}</Button>)}
      <div className="ml-auto w-64"><Input placeholder="Search tutorials…" value={q} onChange={(e) => setQ(e.target.value)} /></div></div>
    <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">{shown.map(([c, t, d, href]) => (
      <Link key={t} href={href} className="card block p-5 transition hover:-translate-y-0.5"><Badge>{c}</Badge><h3 className="mt-2 font-semibold">{t}</h3><p className="mt-1 text-sm text-slate-500">{d}</p></Link>))}</div>
  </div>);
}

/* ------------------------------------------------------------------ users directory */
export function UsersDirectory() {
  const toast = useToast();
  const { user } = useAuth();
  const routers = useRouters();
  const [tab, setTab] = useState("all");
  const [router, setRouter] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(20);
  const [bal, setBal] = useState<any>(null);
  const { data, loading, reload } = useApi<any>(`/ops/users-directory/?tab=${tab}&page=${page}&page_size=${size}&online=1${router ? `&router=${router}` : ""}${q ? `&q=${encodeURIComponent(q)}` : ""}`, [tab, router, q, page, size]);
  const rows = data?.results || [];
  const csv = () => { const t = ["username,name,balance,phone,email,package,type,status,created,router", ...rows.map((r: any) => [r.username, `"${r.name}"`, r.balance, r.phone, r.email, `"${r.package}"`, r.service_type, r.status, r.created_at, r.router].join(","))].join("\n");
    const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([t], { type: "text/csv" })); a.download = "users.csv"; a.click(); };
  return (<div className="space-y-4">
    <PageHeader title="All users" subtitle="Every customer with their plan, balance, connection and router." actions={<div className="flex gap-2"><Button variant="outline" onClick={csv}>CSV</Button><Button variant="outline" href="/admin/ops/import">Import users</Button><Button href="/admin/ops/add-user">Add new user</Button></div>} />
    <div className="flex flex-wrap items-center gap-2">
      {[["all", "All users"], ["active", "Active"], ["expired", "Expired"], ["hotspot", "Hotspot"], ["static", "Static"], ["pppoe", "PPPoE"], ["new", "New users"]].map(([v, l]) => <Button key={v} size="sm" variant={tab === v ? "primary" : "outline"} onClick={() => { setTab(v); setPage(1); }}>{l}</Button>)}
      <div className="w-44"><Select value={router} onChange={(e) => setRouter(e.target.value)} options={[{ value: "", label: "All routers" }, ...routers.map((r) => ({ value: String(r.id), label: r.name }))]} /></div>
      <div className="w-28"><Select value={String(size)} onChange={(e) => { setSize(+e.target.value); setPage(1); }} options={["10", "20", "50", "100"].map((n) => ({ value: n, label: `${n} rows` }))} /></div>
      <div className="ml-auto w-72"><Input placeholder="Search name, phone, email, login, account…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} /></div>
    </div>
    {loading && !data ? <Loading /> : <Card>
      <Table rows={rows} columns={[{ key: "username", label: "Username", render: (r: any) => <span className="font-mono text-xs">{r.username}</span> }, { key: "name", label: "Full name" },
        { key: "balance", label: "Balance", render: (r: any) => <button className="link" onClick={() => setBal({ ...r, amount: "", reason: "" })}>{money(r.balance)} ✎</button> },
        { key: "phone", label: "Phone" }, { key: "email", label: "Email" }, { key: "package", label: "Package" }, { key: "service_type", label: "Type" },
        dateCol("created_at", "Created"), { key: "ip", label: "IP", render: (r: any) => r.ip || "—" }, { key: "mac", label: "MAC", render: (r: any) => r.mac ? <span className="font-mono text-xs">{r.mac}</span> : "—" }, { key: "router", label: "Router" }, statusCol()]}
        detailActions={(r: any) => <><Button size="sm" href={`/admin/customers/${r.id}`}>View</Button><Button size="sm" variant="outline" href={`/admin/customers/${r.id}?do=recharge`}>Recharge</Button>
          <Button size="sm" variant="outline" href={`/admin/customers/${r.id}?do=edit`}>Edit</Button><Button size="sm" variant="outline" href={`/admin/customers/${r.id}?do=message`}>Send message</Button>
          {isOwner(user) && <Button size="sm" variant="ghost" className="text-red-600" onClick={async () => {
            if (!(await confirmAction(`Delete ${r.name}? Only customers without a running plan, money on account or payments can be deleted.`, { danger: true }))) return;
            try { await post(`/ops/customers/${r.id}/delete/`); toast("Deleted", "success"); reload(); } catch (e) { toast(err(e), "error"); } }}>Delete</Button>}</>} />
      <Pagination page={page} count={data?.count || 0} pageSize={size} onPage={setPage} /></Card>}
    <Modal open={!!bal} onClose={() => setBal(null)} title={`Balance — ${bal?.account ? `${bal.account} — ` : ""}${bal?.name}`}>
      <div className="space-y-3"><p className="text-sm">Now: <b>{money(bal?.balance)}</b>. Add credit (positive) or take some back (negative). Recorded with your reason.</p>
        <Field label="Amount (KES)"><Input type="number" value={bal?.amount || ""} onChange={(e) => setBal({ ...bal, amount: e.target.value })} /></Field>
        <Field label="Reason"><Input value={bal?.reason || ""} onChange={(e) => setBal({ ...bal, reason: e.target.value })} /></Field>
        <Button onClick={async () => { try { await post("/payments/wallet/adjust/", { customer: bal.id, amount: bal.amount, reason: bal.reason }); toast("Balance updated", "success"); setBal(null); reload(); } catch (e) { toast(err(e), "error"); } }}>Save</Button></div>
    </Modal>
  </div>);
}

/* ------------------------------------------------------------------ routers board */
export function RoutersBoard() {
  const toast = useToast();
  const { can } = useAuth();
  const { data, loading, reload } = useApi<any>("/network/routers/?page_size=200");
  const [q, setQ] = useState("");
  const [trouble, setTrouble] = useState<any>(null);
  const [install, setInstall] = useState<any>(null);
  const canDelete = useCanDeleteRouter();
  const [deleting, setDeleting] = useState<any>(null);
  const diag = useApi<any>(trouble ? `/ops/routers/${trouble.id}/diagnostics/` : null, [trouble?.id]);
  const act = async (fn: () => Promise<any>, ok: string) => { try { await fn(); toast(ok, "success"); reload(); } catch (e) { toast(err(e), "error"); } };
  const rows = (data?.results || []).filter((r: any) => !q || `${r.name} ${r.host}`.toLowerCase().includes(q.toLowerCase()))
    .sort((a: any, b: any) => Number(a.is_demo) - Number(b.is_demo));  // real routers first
  const seenAt = (r: any) => (r.management === "agent" ? r.agent_reported_at || r.last_seen_at : r.last_seen_at);
  const quietMin = (t: string | null) => (t ? (Date.now() - new Date(t).getTime()) / 60000 : 0);
  const up = (s: number) => !s ? "—" : s > 86400 ? `${Math.floor(s / 86400)}d ${Math.floor((s % 86400) / 3600)}h` : `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
  return (<div className="space-y-4">
    <PageHeader title="Routers" subtitle="Every MikroTik: status, how NetPilot reaches it, uptime and model — restart, set a daily restart, troubleshoot, replace." actions={<div className="flex gap-2"><div className="w-56"><Input placeholder="Search by name…" value={q} onChange={(e) => setQ(e.target.value)} /></div><Button href="/admin/ops/self-install">New router (self install)</Button></div>} />
    {loading ? <Loading /> : <Card><Table rows={rows} columns={[{ key: "name", label: "Router", render: (r: any) => <span className="flex items-center gap-1.5 font-medium">{r.name}{r.is_demo && <Badge tone="violet">Sample</Badge>}</span> }, { key: "host", label: "IP / host" }, { key: "api_username", label: "Username" },
      { key: "is_managed", label: "State", render: (r: any) => r.is_managed ? <Badge tone="green">enabled</Badge> : <Badge>disabled</Badge> },
      { key: "status", label: "Status", render: (r: any) => (r.status === "online" && quietMin(seenAt(r)) > 10 ? <span title="Nothing heard from it for a while — the status may be out of date"><Badge tone="amber">Not reporting</Badge></span> : <Badge>{r.status}</Badge>) },
      { key: "management", label: "Online via", render: (r: any) => r.management === "agent" ? "Site agent" : "Direct / VPN" }, { key: "uptime_seconds", label: "Uptime", render: (r: any) => up(r.uptime_seconds) },
      { key: "model", label: "Model" }, { key: "last_seen_at", label: "Last seen", render: (r: any) => (seenAt(r) ? dt(seenAt(r)) : "Never") }]}
      detailActions={(r: any) => <div className="flex flex-wrap gap-2">
        {can("network.manage") && <Button size="sm" onClick={() => act(() => post(`/network/routers/${r.id}/poll/`), "Status refreshed")}>Refresh status</Button>}
        {(can("network.change") || can("network.provision")) && <Button size="sm" variant="outline" onClick={async () => { if (await confirmAction(`Restart ${r.name}? Everyone on it drops for about a minute.`)) act(() => post(`/ops/routers/${r.id}/reboot/`), "Restart sent"); }}>Reboot</Button>}
        <Button size="sm" variant="outline" href={`/admin/ops/router-tools?router=${r.id}`}>Auto reboot & tools</Button>
        <Button size="sm" variant="outline" href={`/admin/ops/router-tools?router=${r.id}&tab=offline`}>Offline history</Button>
        {can("network.manage") && <Button size="sm" variant="outline" onClick={() => act(() => post(`/ops/router-managed/${r.id}/`, { enabled: !r.is_managed }), r.is_managed ? "Disabled" : "Enabled")}>{r.is_managed ? "Disable" : "Enable"}</Button>}
        <Button size="sm" variant="outline" onClick={() => setTrouble(r)}>Troubleshoot</Button>
        {can("network.manage") && <Button size="sm" variant="outline" onClick={async () => { try { setInstall(await post("/ops/self-install/", { router: r.id })); } catch (e) { toast(err(e), "error"); } }}>Replace / reconfigure</Button>}
        <Button size="sm" variant="outline" href={`/admin/hotspot/routers/${r.id}`}>Details & graphs</Button>
        {canDelete && <Button size="sm" variant="danger" onClick={() => setDeleting(r)}>Delete router</Button>}
      </div>} /></Card>}
    <DeleteRouterDialog router={deleting} onClose={() => setDeleting(null)} onDeleted={reload} />
    <Modal open={!!trouble} onClose={() => setTrouble(null)} title={`${trouble?.name} — troubleshooting`} wide>
      <div className="space-y-3 text-sm"><b>Quick checklist</b><ol className="list-decimal space-y-1 pl-5"><li>Is the router powered (lights on)?</li><li>Is the internet (WAN/Starlink) cable in ether1?</li><li>Restart it: unplug, wait 30 seconds, plug back in.</li><li>On the router: New Terminal → <code>ping 8.8.8.8</code>. If it times out, the internet line is down.</li><li>Is its address right in NetPilot (or is the site agent running)?</li></ol>
        <b>Live check</b>{diag.loading ? <Loading /> : (diag.data?.checks || []).map((c: any) => <div key={c.check}><span className={c.ok ? "text-emerald-600" : "text-red-600"}>{c.ok ? "✓" : "✕"}</span> {c.check} — {c.detail}{c.fix && <div className="text-amber-700">{c.fix}</div>}</div>)}
        {diag.data?.error && <Alert tone="error">{diag.data.error}</Alert>}</div>
    </Modal>
    <Modal open={!!install} onClose={() => setInstall(null)} title={`Replace / reconfigure ${install?.name}`} wide><InstallSteps data={install} replace /></Modal>
  </div>);
}

/** Copies text and says so. Falls back to a hidden text box where the browser blocks the clipboard. */
function CopyButton({ text, label, testid }: { text: string; label: string; testid?: string }) {
  const toast = useToast();
  const [done, setDone] = useState(false);
  const copy = async () => {
    let ok = false;
    try { await navigator.clipboard.writeText(text); ok = true; } catch {
      try {
        const t = document.createElement("textarea");
        t.value = text; t.setAttribute("readonly", ""); t.style.position = "fixed"; t.style.opacity = "0";
        document.body.appendChild(t); t.select(); ok = document.execCommand("copy"); t.remove();
      } catch { ok = false; }
    }
    if (ok) { setDone(true); setTimeout(() => setDone(false), 2000); toast("Copied — paste it in the router's New Terminal", "success"); }
    else toast("Couldn't copy. Select the text and copy it by hand.", "error");
  };
  return <Button size="sm" variant="outline" onClick={copy} data-testid={testid}>{done ? "Copied ✓" : label}</Button>;
}

function InstallSteps({ data, replace }: { data: any; replace?: boolean }) {
  if (!data) return null;
  return (<div className="space-y-3 text-sm">
    {replace && <Alert tone="warning">Switch OFF the old router first and leave it off. The new one uses the same details; if both are on they knock each other offline.</Alert>}
    <p><b>1.</b> On the new MikroTik (with internet: <code>ping 8.8.8.8</code> works), open New Terminal and paste:</p>
    <SecretScript text={data.command} className="whitespace-pre-wrap break-all rounded bg-slate-900 p-3 text-xs text-slate-100" />
    <CopyButton text={data.command} label="Copy command" />
    <p className="text-xs text-slate-500">This link works for {data.expires_in_minutes} minutes. Generate again if it expires.</p>
    <p><b>"device mode not allowed"?</b> Newer models (hAP lite, RB951) start in Home mode. Run this, power the router off and on, then run the install command again:</p>
    <pre className="whitespace-pre-wrap break-all rounded bg-slate-900 p-3 text-xs text-slate-100" data-testid="device-mode-command">{data.device_mode}</pre>
    {data.device_mode && <CopyButton text={data.device_mode} label="Copy device-mode command" testid="copy-device-mode" />}
    <p><b>Errors during the script?</b> Delete old certificates (System → Certificates), reset the router if needed, generate again and re-run.</p>
    <p><b>2.</b> When it finishes, the router shows Online in <Link className="link" href="/admin/ops/routers">Routers</Link> within a few minutes.</p>
  </div>);
}

export function SelfInstall() {
  const toast = useToast();
  const routers = useRouters();
  const [f, setF] = useState<any>({ router: "", name: "" });
  const [data, setData] = useState<any>(null);
  return (<div className="space-y-4">
    <PageHeader title="Self install" subtitle="Set up a new MikroTik with one command: it downloads its NetPilot settings (RADIUS, hotspot, PPPoE, NetPilot login) and applies them." />
    <Card title="Which router">
      <div className="grid gap-3 sm:grid-cols-3"><Field label="Existing router"><Select value={f.router} onChange={(e) => setF({ ...f, router: e.target.value })} placeholder="— a new router —" options={routers.map((r) => ({ value: String(r.id), label: `${r.name}${r.sample ? " (sample)" : ""}` }))} /></Field>
        {!f.router && <Field label="New router's name"><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="e.g. Kitengela mall" /></Field>}
        <div className="flex items-end gap-2"><Button disabled={!f.router && !String(f.name || "").trim()} title={!f.router && !String(f.name || "").trim() ? "Choose a router or type the new router's name first" : undefined}
          onClick={async () => { try { setData(await post("/ops/self-install/", f.router ? { router: f.router } : { name: f.name.trim() })); } catch (e) { toast(err(e), "error"); } }}>{data ? "Make a new command" : "Get install command"}</Button></div></div>
    </Card>
    {data && <Card><InstallSteps data={data} /></Card>}
  </div>);
}

/* ------------------------------------------------------------------ router tables (IP addresses, PPP) */
const COLS: Record<string, string> = { address: "Address", interface: "Interface", network: "Network", name: "Name", service: "Service",
  profile: "Profile", "remote-address": "Customer IP", "local-address": "Router IP", "caller-id": "Device (MAC)", uptime: "Online for",
  disabled: "Blocked", comment: "Note", "rate-limit": "Speed limit", "last-logged-out": "Last signed out", "only-one": "One device only",
  dynamic: "Automatic", invalid: "Not working", "actual-interface": "Port", "last-caller-id": "Last device", encoding: "Encoding",
  "session-id": "Session", "limit-bytes-in": "Data limit in", "limit-bytes-out": "Data limit out", "dns-server": "DNS", "idle-timeout": "Idle timeout" };
const colName = (k: string) => COLS[k] || k.replace(/[-_]/g, " ").replace(/^./, (c) => c.toUpperCase());

export function RouterTable({ title, paths, header = true }: { title: string; paths: [string, string][]; header?: boolean }) {
  const routers = useRouters();
  const [rid, setRid] = useState("");
  const [path, setPath] = useState(paths[0][0]);
  const [n, setN] = useState(0);
  const [q, setQ] = useState("");
  // Pick a router straight away (a real one that's online, if there is one) and read it.
  useEffect(() => {
    if (rid || !routers.length) return;
    const pick = routers.find((r) => !r.sample && r.status === "online") || routers.find((r) => !r.sample) || routers[0];
    setRid(String(pick.id));
  }, [routers, rid]);
  const { data, loading } = useApi<any>(rid ? `/ops/routers/${rid}/explore/?path=${path}` : null, [rid, path, n]);
  const rows: any[] = data?.rows || [];
  const keys = Array.from(new Set(rows.flatMap((r: any) => Object.keys(r)))).filter((k) => k !== "simulated" && !k.startsWith(".")).slice(0, 10) as string[];
  const shown = q ? rows.filter((r) => JSON.stringify(r).toLowerCase().includes(q.toLowerCase())) : rows;
  const label = paths.find(([v]) => v === path)?.[1] || "";
  return (<div className="space-y-4">
    {header ? <PageHeader title={title} subtitle="Read straight from the router as it is now. Passwords are never shown." />
      : <p className="text-sm text-slate-500">Read straight from the router as it is now. Passwords are never shown.</p>}
    <Card><div className="flex flex-wrap items-center gap-2">
      <div className="w-64"><Select aria-label="Router" value={rid} onChange={(e) => setRid(e.target.value)} placeholder="Select router…" options={routers.map((r) => ({ value: String(r.id), label: `${r.name}${r.sample ? " (sample)" : ""} — ${r.status}` }))} /></div>
      {paths.length > 1 && <div className="w-48"><Select aria-label="What to show" value={path} onChange={(e) => setPath(e.target.value)} options={paths.map(([v, l]) => ({ value: v, label: l }))} /></div>}
      <Button variant="outline" disabled={!rid} loading={loading} onClick={() => setN(n + 1)}>Refresh</Button>
      {rows.length > 0 && <Input className="ml-auto max-w-xs" placeholder={`Search ${label.toLowerCase() || "rows"}`} value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search rows" />}
    </div></Card>
    {!rid ? <p className="text-sm text-slate-500">Add a router in Network → Routers first.</p>
      : loading && !data ? <Loading /> : data?.error ? <Alert tone="warning">{data.error}</Alert>
      : rows.length ? <Card title={`${label}: ${shown.length}${q ? ` of ${rows.length}` : ""}`}><div className="overflow-x-auto"><table className="w-full text-left text-sm">
        <thead><tr>{keys.map((k) => <th key={k} className="border-b border-slate-200 px-3 py-2 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:border-white/10">{colName(k)}</th>)}</tr></thead>
        <tbody>{shown.map((r: any, i: number) => <tr key={i} className="border-b border-slate-100 hover:bg-slate-50 dark:border-white/5 dark:hover:bg-white/5">{keys.map((k) => <td key={k} className="whitespace-nowrap px-3 py-2 font-mono text-xs">{r[k] === "true" ? "Yes" : r[k] === "false" ? "No" : String(r[k] ?? "")}</td>)}</tr>)}</tbody></table></div></Card>
      : <Card><p className="py-6 text-center text-sm text-slate-500">The router has no {label.toLowerCase() || "entries"} right now.</p></Card>}
  </div>);
}

const MAC_RE = /^[0-9A-Fa-f]{2}([:-][0-9A-Fa-f]{2}){5}$/;

/* ------------------------------------------------------------------ all vouchers with bulk actions */
export function VoucherCodes({ mode = "all" }: { mode?: "all" | "unused" | "used" }) {
  const toast = useToast();
  const { user, can } = useAuth();
  const routersList = useRouters();
  const [router, setRouter] = useState("");
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(25);
  const [sel, setSel] = useState<Record<number, boolean>>({});
  const usedQ = mode === "unused" ? "&used=0" : mode === "used" ? "&used=1" : "";
  const { data, loading, reload } = useApi<any>(`/hotspot/vouchers/?page=${page}&page_size=${size}${usedQ}${router ? `&router=${router}` : ""}${status ? `&status=${status}` : ""}${q ? `&search=${encodeURIComponent(q)}` : ""}`, [page, size, status, q, router, mode]);
  const wipe = async (action: string, text: string) => {
    if (!(await confirmAction(text, { danger: true }))) return;
    try { const r = await post("/ops/voucher-bulk/", { action }); toast(`${r.deleted} deleted`, "success"); reload(); } catch (e) { toast(err(e), "error"); }
  };
  const rows = data?.results || [];
  const ids = Object.keys(sel).filter((k) => sel[+k]).map(Number);
  const bulk = async (action: string) => {
    if (!ids.length) return toast("Tick some codes first", "error");
    if (action === "export") {
      try {
        const res = await fetch(`${API_BASE}/api/v1/ops/voucher-bulk/`, { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${tokens.get()?.access}` }, body: JSON.stringify({ ids, action }) });
        if (!res.ok) { const d = await res.json().catch(() => ({})); return toast(d.detail || "Couldn't export these codes.", "error"); }
        const a = document.createElement("a"); a.href = URL.createObjectURL(await res.blob()); a.download = `vouchers-${new Date().toISOString().slice(0, 10)}.csv`; a.click();
        toast(`${ids.length} codes exported`, "success");
      } catch (e) { toast(err(e), "error"); }
      return;
    }
    if (action === "print") { window.open(`/admin/ops/print-vouchers?ids=${ids.join(",")}`, "_blank"); return; }
    if (!(await confirmAction(`Delete ${ids.length} codes? Only codes nobody has used are deleted.`, { danger: true }))) return;
    try { const r = await post("/ops/voucher-bulk/", { ids, action }); toast(`${r.deleted} deleted`, "success"); setSel({}); reload(); } catch (e) { toast(err(e), "error"); }
  };
  const allOn = rows.length > 0 && rows.every((r: any) => sel[r.id]);
  const TITLES = { all: ["All vouchers", "Every Wi-Fi code: printed batches, M-Pesa sales, agents and free time."],
    unused: ["Unused vouchers", "Printed and agent codes nobody has signed in with yet — your stock for sale."],
    used: ["Used vouchers", "Codes someone has signed in with, newest first."] } as const;
  return (<div className="space-y-4">
    <PageHeader title={TITLES[mode][0]} subtitle={TITLES[mode][1]} actions={<div className="flex gap-2">
      {mode === "unused" && can("hotspot.manage") && <Button variant="danger" onClick={() => wipe("delete_all_unused", "Delete ALL unused printed codes? Agents' paid codes and anything already used are kept.")}>Delete all unused</Button>}
      {mode === "used" && isOwner(user) && <Button variant="danger" onClick={() => wipe("delete_old_used", "Clear used codes whose time ended more than 90 days ago? Anything paid online or used recently is kept for your records.")}>Clear old used</Button>}
      <Button variant="outline" href="/admin/hotspot/vouchers">Voucher batches</Button><Button variant="outline" href="/admin/ops/print-vouchers">Print vouchers</Button>{can("hotspot.manage") && <Button href="/admin/ops/add-vouchers">Add vouchers</Button>}</div>} />
    <div className="flex flex-wrap items-center gap-2">
      <div className="w-40"><Select aria-label="Router" value={router} onChange={(e) => { setRouter(e.target.value); setPage(1); }} options={[{ value: "", label: "All routers" }, ...routersList.map((r) => ({ value: String(r.id), label: r.name }))]} /></div>
      {mode === "all" && <div className="w-40"><Select value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }} options={[{ value: "", label: "All statuses" }, ...[["available", "Not sold yet"], ["sold", "Sold"], ["active", "In use"], ["expired", "Time ended"], ["revoked", "Cancelled"]].map(([v, l]) => ({ value: v, label: l }))]} /></div>}
      <div className="w-28"><Select value={String(size)} onChange={(e) => { setSize(+e.target.value); setPage(1); }} options={["10", "25", "50", "100", "250", "500", "1000"].map((n) => ({ value: n, label: `Show ${n}` }))} /></div>
      <span className="text-sm text-slate-500">{ids.length} selected</span>
      <Button size="sm" variant="outline" disabled={!ids.length} onClick={() => bulk("export")}>Export selected (CSV)</Button>
      <Button size="sm" variant="outline" disabled={!ids.length} onClick={() => bulk("print")}>Print selected</Button>
      {can("hotspot.manage") && <Button size="sm" variant="danger" disabled={!ids.length} onClick={() => bulk("delete")}>Delete selected</Button>}
      <div className="ml-auto w-64"><Input placeholder="Search by code…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} /></div>
    </div>
    {loading && !data ? <Loading /> : <Card>
      <Table rows={rows} noDetails columns={[
        { key: "sel", label: <input type="checkbox" aria-label="Select all" checked={allOn} onChange={(e) => setSel({ ...sel, ...Object.fromEntries(rows.map((r: any) => [r.id, e.target.checked])) })} /> as any, render: (r: any) => <input type="checkbox" aria-label={`Select ${r.code}`} checked={!!sel[r.id]} onChange={(e) => setSel({ ...sel, [r.id]: e.target.checked })} /> },
        { key: "id", label: "ID" }, { key: "location_name", label: "Location" }, { key: "product_name", label: "Plan" }, { key: "code", label: "Code", render: (r: any) => <span className="font-mono">{r.code}</span> },
        statusCol(), { key: "phone", label: "Customer" }, ...(mode === "used" ? [dateCol("first_used_at", "Used on")] : []), { key: "generated_by", label: "Generated by" }, dateCol(mode === "unused" ? "valid_until" : "expires_at", mode === "unused" ? "Sell by" : "Ends")]} />
      <Pagination page={page} count={data?.count || 0} pageSize={size} onPage={setPage} /></Card>}
  </div>);
}

/* ------------------------------------------------------------------ print vouchers */
export function PrintVouchers() { return <Suspense><PrintInner /></Suspense>; }
function PrintInner() {
  const sp = useSearchParams();
  const toast = useToast();
  const batches = useApi<any>("/hotspot/voucher-batches/?page_size=200");
  const plans = useApi<any>("/catalog/products/?category=hotspot&page_size=200");
  const locs = useApi<any>("/hotspot/locations/?page_size=200");
  const page = useApi<any>("/ops/pages/voucher-card/public/");
  const [f, setF] = useState<any>({ batch: "", hide_printed: "", from_id: "", limit: "60", per_line: "4", plan: "", location: "", ids: sp.get("ids") || "" });
  const [go, setGo] = useState(sp.get("ids") ? 1 : 0);
  const qs = new URLSearchParams(Object.entries(f).filter(([k, v]) => v && k !== "per_line") as any).toString();
  const { data, loading } = useApi<any>(go ? `/ops/print-vouchers/?${qs}` : null, [go]);
  const rows = data?.rows || [];
  const tpl = page.data?.body || "";
  return (<div className="space-y-4">
    <div className="print:hidden"><PageHeader title="Print vouchers" subtitle="Pick the batch you just made so old codes aren't mixed in. Keep your company name short (8 characters fits best)." />
    <Card><div className="grid gap-3 sm:grid-cols-4">
      <Field label="Batch"><Select value={f.batch} onChange={(e) => setF({ ...f, batch: e.target.value })} placeholder="— all unused —" options={(batches.data?.results || []).filter((b: any) => !(f.hide_printed && b.printed_at)).map((b: any) => ({ value: b.id, label: `${b.name} · ${b.codes_left ?? b.quantity} of ${b.quantity} left · ${date(b.created_at)}${b.printed_at ? " (printed)" : ""}` }))} /></Field>
      <Field label="Plan"><Select value={f.plan} onChange={(e) => setF({ ...f, plan: e.target.value })} placeholder="— all —" options={(plans.data?.results || []).map((p: any) => ({ value: p.id, label: p.name }))} /></Field>
      <Field label="Location"><Select value={f.location} onChange={(e) => setF({ ...f, location: e.target.value })} placeholder="— all —" options={(locs.data?.results || []).map((p: any) => ({ value: p.id, label: p.name }))} /></Field>
      <Field label="Vouchers per line"><Select value={f.per_line} onChange={(e) => setF({ ...f, per_line: e.target.value })} options={["3", "4", "5"]} /></Field>
      <Field label="From ID"><Input value={f.from_id} onChange={(e) => setF({ ...f, from_id: e.target.value })} /></Field>
      <Field label="How many"><Input value={f.limit} onChange={(e) => setF({ ...f, limit: e.target.value })} /></Field>
      <label className="flex items-end gap-2 pb-2 text-sm"><input type="checkbox" checked={!!f.hide_printed} onChange={(e) => setF({ ...f, hide_printed: e.target.checked ? "1" : "" })} />Hide batches already printed</label>
      <div className="flex items-end gap-2"><Button variant="outline" onClick={() => setGo(go + 1)}>Preview</Button>
        <Button disabled={!rows.length} onClick={async () => { const ids = Array.from(new Set(rows.map((r: any) => r.batch_id).filter(Boolean))); window.print();
          if (!ids.length) return;
          try { await post("/ops/print-vouchers/", { batches: ids }); toast("Marked as printed", "success"); } catch (e) { toast(err(e), "error"); } }}>Print</Button></div>
    </div>{rows.some((r: any) => !r.released) && <Alert tone="warning" className="mt-3">Some codes are from batches not yet released — they won't work until the owner or finance releases them.</Alert>}
    <p className="mt-2 text-xs text-slate-500">Card wording: edit the "voucher-card" page in <Link className="link" href="/admin/ops/pages">Site pages</Link> using [[company_name]] [[price]] [[voucher_code]] [[plan]] [[password]].</p></Card></div>
    {loading ? <Loading /> : <div className="grid gap-2" style={{ gridTemplateColumns: `repeat(${f.per_line}, minmax(0, 1fr))` }}>
      {rows.map((r: any) => (
        <div key={r.id} className="break-inside-avoid rounded-lg border-2 border-dashed border-slate-300 p-2 text-center text-xs dark:border-white/20">
          <div className="font-bold">{data.company}</div>
          {tpl ? <div className="whitespace-pre-line">{tpl.replace(/\[\[company_name\]\]/g, data.company).replace(/\[\[price\]\]/g, kes(r.price)).replace(/\[\[voucher_code\]\]/g, r.code).replace(/\[\[plan\]\]/g, r.plan).replace(/\[\[password\]\]/g, r.password).replace(/\[\[qrcode\]\]/g, "")}</div>
            : <><div>{r.plan} · {kes(r.price)}</div><div className="my-1 font-mono text-base font-bold tracking-wider">{r.code}</div></>}
          <div className="mt-1 flex flex-col items-center"><QRCodeSVG value={r.scan_url || r.code} size={64} level="M" />{r.scan_url && <span className="text-[9px] text-slate-500">Scan to connect</span>}</div>
          <div className="text-[10px] text-slate-500">{r.location}</div>
        </div>))}
    </div>}
  </div>);
}

/* ------------------------------------------------------------------ import from router or CSV */
export function ImportCsv() {
  const toast = useToast();
  const routers = useRouters();
  const [f, setF] = useState<any>({ router: "", service_type: "pppoe", default_password: "", default_validity: 1, validity_unit: "months", expiry_mode: "validity", update_existing: false });
  const [file, setFile] = useState<File | null>(null);
  const [prev, setPrev] = useState<any>(null);
  const send = async (commit: boolean) => {
    if (!file || !f.router) return toast("Choose the file and the router", "error");
    const fd = new FormData(); fd.append("file", file); Object.entries({ ...f, commit }).forEach(([k, v]) => fd.append(k, String(v)));
    try { const r = await upload("/ops/import-csv/", fd); if (commit) { toast(`${r.created} created, ${r.updated} updated, ${r.skipped} skipped`, "success"); setPrev(null); } else setPrev(r); } catch (e) { toast(err(e), "error"); }
  };
  const sample = "username,name,number,password,plan,speed,price,validity,expiry,type\n254714050029,Preston Kamau,0714050029,123456,Home 10Mbps,10M/5M,1500,1 Months,2026-12-31,PPPoE\n";
  return (<div className="space-y-4">
    <Card title="Import customers from a spreadsheet (CSV)" action={<Button size="sm" variant="outline" onClick={() => { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([sample], { type: "text/csv" })); a.download = "netpilot-import-sample.csv"; a.click(); }}>Download sample CSV</Button>}>
      <p className="mb-3 text-sm text-slate-500">First row = column names (any order; extra columns ignored). Fill only what you have. Plans that don't exist yet are created from <b>speed</b> and <b>price</b>.</p>
      <div className="mb-3 overflow-x-auto"><table className="w-full text-left text-xs"><thead><tr><th>Column</th><th>Example</th><th>Notes</th></tr></thead><tbody>
        {[["username", "254714050029", "Login name. Empty = the phone number"], ["name", "Preston Kamau", "Full name"], ["number", "0714050029", "Phone (format the column as Text in Excel)"], ["password", "123456", "Empty = the default password below"],
          ["plan", "Home 10Mbps", "Existing plan, or a new one to create. Empty = account only"], ["speed", "10M/5M", "download/upload; 10M = both. Only for new plans (also 512K, 1G)"], ["price", "1500", "Only for new plans"],
          ["validity", "1 Months / 30 Days / 12 Hrs", "For new plans; empty = the default below"], ["expiry", "2026-09-30 / 30/09/2026", "When their paid time ends (owner only — others import as waiting for payment)"], ["type", "Hotspot / PPPoE", "Overrides the service type below"]].map((r) => <tr key={r[0]} className="border-t border-slate-100 dark:border-white/5">{r.map((c, i) => <td key={i} className="py-1 pr-3">{i === 0 ? <code>{c}</code> : c}</td>)}</tr>)}
      </tbody></table></div>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="CSV file *"><input type="file" accept=".csv" onChange={(e) => setFile(e.target.files?.[0] || null)} /></Field>
        <Field label="Router *"><Select value={f.router} onChange={(e) => setF({ ...f, router: e.target.value })} placeholder="— Select router —" options={routers.map((r) => ({ value: String(r.id), label: `${r.name}${r.sample ? " (sample)" : ""} — ${r.status}` }))} /></Field>
        <Field label="Service type *"><Select value={f.service_type} onChange={(e) => setF({ ...f, service_type: e.target.value })} options={[{ value: "pppoe", label: "PPPoE" }, { value: "hotspot", label: "Hotspot" }]} /></Field>
        <Field label="Default password"><Input value={f.default_password} onChange={(e) => setF({ ...f, default_password: e.target.value })} placeholder="used when a row has none" /></Field>
        <Field label="Default validity for new plans"><div className="flex gap-2"><Input type="number" value={f.default_validity} onChange={(e) => setF({ ...f, default_validity: e.target.value })} /><Select value={f.validity_unit} onChange={(e) => setF({ ...f, validity_unit: e.target.value })} options={["months", "days", "hrs", "mins"]} /></div></Field>
        <Field label="Expiry when a row has none"><Select value={f.expiry_mode} onChange={(e) => setF({ ...f, expiry_mode: e.target.value })} options={[{ value: "validity", label: "From the plan validity (from today)" }, { value: "date", label: "A specific date" }]} /></Field>
        {f.expiry_mode === "date" && <Field label="Date"><div className="flex gap-2"><Input type="date" value={f.expiry_date || ""} onChange={(e) => setF({ ...f, expiry_date: e.target.value })} /><Input type="time" value={f.expiry_time || ""} onChange={(e) => setF({ ...f, expiry_time: e.target.value })} /></div></Field>}
      </div>
      <label className="mt-3 flex items-center gap-2 text-sm"><input type="checkbox" checked={f.update_existing} onChange={(e) => setF({ ...f, update_existing: e.target.checked })} />Update customers that already exist (name, number, password). Unticked: existing usernames are skipped.</label>
      <div className="mt-3 flex gap-2"><Button onClick={() => send(false)}>Check file and preview</Button><span className="self-center text-xs text-slate-500">Nothing is imported until you confirm the preview.</span></div>
    </Card>
    {prev && <Card title={`Preview: ${prev.rows.length} rows${prev.errors.length ? `, ${prev.errors.length} problems` : ""}`} action={<Button onClick={() => send(true)}>Import now</Button>}>
      {prev.note && <Alert tone="info" className="mb-3">{prev.note}</Alert>}
      {prev.errors.map((e: any) => <p key={e.row} className="text-sm text-red-600">Row {e.row}: {e.error}</p>)}
      <Table rows={prev.rows.map((r: any) => ({ id: r.row, ...r }))} noDetails columns={[{ key: "row", label: "Row" }, { key: "username", label: "Username" }, { key: "name", label: "Name" }, { key: "number", label: "Phone" }, { key: "plan", label: "Plan" }, { key: "type", label: "Type" }, { key: "expiry", label: "Paid until" }, { key: "exists", label: "Exists", render: (r: any) => r.exists ? "yes" : "new" }]} />
    </Card>}
  </div>);
}

/* ------------------------------------------------------------------ device bindings extras */
export function BindingTools() {
  const toast = useToast();
  const routers = useRouters();
  const [f, setF] = useState<any>({});
  return (<Card title="Fix and sync">
    <div className="grid gap-3 sm:grid-cols-3">
      <Field label="Bound to the wrong device?" hint="Paste the M-Pesa code (or the wrong MAC)"><Input value={f.code_or_mac || ""} onChange={(e) => setF({ ...f, code_or_mac: e.target.value })} /></Field>
      <Field label="Correct MAC address"><Input value={f.new_mac || ""} onChange={(e) => setF({ ...f, new_mac: e.target.value })} placeholder="AA:BB:CC:11:22:33" /></Field>
      <div className="flex items-end gap-2"><Button disabled={!(f.code_or_mac || "").trim() || !MAC_RE.test((f.new_mac || "").trim())}
        title={!MAC_RE.test((f.new_mac || "").trim()) ? "Enter the code and the right MAC address (like AA:BB:CC:11:22:33)" : ""}
        onClick={async () => { try { await post("/ops/device-pass-tools/correct/", { ...f, new_mac: f.new_mac.trim().toUpperCase().replace(/-/g, ":") }); toast("Moved to the right device", "success"); setF({ router: f.router }); } catch (e) { toast(err(e), "error"); } }}>Correct MAC</Button>
        {(f.new_mac || "").trim() && !MAC_RE.test(f.new_mac.trim()) && <span className="pb-2 text-xs text-red-600">Not a MAC address</span>}</div>
    </div>
    <div className="mt-3 flex flex-wrap gap-2"><Button variant="outline" onClick={async () => { try { const r = await post("/ops/device-pass-tools/sync/"); toast(`${r.added} put back on routers`, "success"); } catch (e) { toast(err(e), "error"); } }}>Sync all passes</Button>
      <div className="w-48"><Select value={f.router || ""} onChange={(e) => setF({ ...f, router: e.target.value })} placeholder="Sync by router…" options={routers.map((r) => ({ value: String(r.id), label: r.name }))} /></div>
      <Button variant="outline" disabled={!f.router} onClick={async () => { try { const r = await post("/ops/device-pass-tools/sync/", { router: f.router }); toast(`${r.added} synced`, "success"); } catch (e) { toast(err(e), "error"); } }}>Sync now</Button></div>
  </Card>);
}

/* ------------------------------------------------------------------ leads */
export function Leads() {
  const toast = useToast();
  const [k, setK] = useState(0);
  const stats = useApi<any>("/ops/leads/stats/", [k]);
  return (<div className="space-y-4">
    <PageHeader title="Leads" subtitle="Everyone who asks about your service, so no enquiry is forgotten. When one is ready to join, press Convert and their details are filled into the new customer form for you." />
    <div className="grid gap-4 sm:grid-cols-4"><Stat label="Leads" value={num(stats.data?.total)} /><Stat label="New" value={num(stats.data?.new)} tone="amber" /><Stat label="Follow-ups due" value={num(stats.data?.follow_ups_due)} tone="red" /><Stat label="Converted" value={num(stats.data?.converted)} tone="green" /></div>
    <ResourcePage key={k} title="Leads" endpoint="/coverage/leads/" canCreate canEdit createLabel="Add lead"
      filters={[{ name: "stage", label: "Status", options: [{ value: "new", label: "New" }, { value: "contacted", label: "Contacted" }, { value: "survey", label: "Follow up / survey" }, { value: "quoted", label: "Quoted" }, { value: "won", label: "Converted" }, { value: "lost", label: "Lost" }] }]}
      columns={[{ key: "name", label: "Name" }, { key: "phone", label: "Phone" }, { key: "interest", label: "Interested in" }, { key: "source", label: "Source" }, { key: "stage", label: "Status", render: (l: any) => <Badge>{l.stage === "won" ? "converted" : l.stage}</Badge> }, dateCol("appointment_at", "Follow up"), { key: "created_by_name", label: "Added by", render: (l: any) => l.created_by_name || (l.source === "website" || l.source === "coverage_check" ? "Website" : "—") }]}
      actions={[{ label: "Convert (fill the Add user form)", show: (l: any) => !l.converted_customer, onClick: (l: any) => { location.href = `/admin/ops/add-user?lead=${l.id}`; } },
        { label: "Quick convert", show: (l: any) => !l.converted_customer, onClick: async (l: any) => { try { const r = await post(`/ops/leads/${l.id}/convert/`); toast(`Customer ${r.account} created`, "success"); setK(k + 1); } catch (e) { toast(err(e), "error"); } } },
        { label: "Open customer", show: (l: any) => !!l.converted_customer, onClick: (l: any) => { location.href = `/admin/customers/${l.converted_customer}`; } }]}
      fields={[{ name: "name", required: true }, { name: "phone", required: true }, { name: "email", type: "email" }, { name: "business_name" }, { name: "interest", label: "Interested in" },
        { name: "source", type: "select", options: ["website", "coverage_check", "referral", "partner", "walk_in", "field", "phone"] }, { name: "stage", type: "select", label: "Status", options: ["new", "contacted", "survey", "quoted", "won", "lost"] },
        { name: "appointment_at", type: "datetime-local", label: "Follow up on" }, { name: "address" }, { name: "notes", type: "textarea" }]} />
  </div>);
}

/* ------------------------------------------------------------------ expired user getting internet */
export function ExpiredCheck() {
  const toast = useToast();
  const { can } = useAuth();
  const routers = useRouters();
  const [rid, setRid] = useState("");
  const [n, setN] = useState(0);
  useEffect(() => {
    if (rid || !routers.length) return;
    const pick = routers.find((r) => !r.sample && r.status === "online") || routers.find((r) => !r.sample) || routers[0];
    setRid(String(pick.id));
  }, [routers, rid]);
  const { data, loading } = useApi<any>(rid && n ? `/ops/router-expired/${rid}/` : null, [rid, n]);
  return (<div className="space-y-4">
    <PageHeader title="Expired customer still getting internet" subtitle="When a plan ends the customer should reach only your payment page. This reads the router live and shows anyone online who hasn't paid; one button signs them out." />
    <Alert tone="info">Blocking only secure web isn't enough: WhatsApp, YouTube and TikTok switch to other routes, and VPN apps find any gap. The rules below block all of them and leave only DNS and your payment page open.</Alert>
    <Card><div className="flex gap-2"><div className="w-64"><Select value={rid} onChange={(e) => setRid(e.target.value)} placeholder="— Select router —" options={routers.map((r) => ({ value: String(r.id), label: `${r.name}${r.sample ? " (sample)" : ""} — ${r.status}` }))} /></div><Button disabled={!rid} onClick={() => setN(n + 1)}>Check the router</Button></div></Card>
    {loading ? <Loading /> : data && <>
      {data.error ? <Alert tone="error">{data.error}</Alert> : data.ok ? <Alert tone="success">Nobody unpaid is online ({data.checked_logins} logins checked).</Alert> :
        <Card title={`${data.problems.length} unpaid ${data.problems.length === 1 ? "login is" : "logins are"} online`} action={(can("network.provision") || can("network.manage")) && <Button onClick={async () => { try { const r = await post(`/ops/router-expired/${rid}/`); toast(`Signed out ${r.signed_out}`, "success"); setN(n + 1); } catch (e) { toast(err(e), "error"); } }}>Sign them out now</Button>}>
          <Table rows={data.problems.map((p: any, i: number) => ({ id: i, ...p }))} noDetails columns={[{ key: "who", label: "Who" }, { key: "problem", label: "Problem" }]} /></Card>}
      <Card title="Payment-page rules for this router" action={<Button size="sm" variant="outline" onClick={() => navigator.clipboard.writeText(data.script).then(() => toast("Copied — paste it in the router's Terminal", "success"), () => toast("Couldn't copy — select the text instead", "error"))}>Copy</Button>}><pre className="max-h-72 overflow-auto rounded bg-slate-900 p-3 text-xs text-slate-100">{data.script}</pre></Card>
    </>}
  </div>);
}

/* ------------------------------------------------------------------ mass clean-up */
export function Cleanup() {
  const toast = useToast();
  const { user } = useAuth();
  const routers = useRouters();
  const [f, setF] = useState<any>({ criteria: "expired", service_type: "", router: "", older_days: 90 });
  const [prev, setPrev] = useState<any>(null);
  if (!isOwner(user)) return <Alert tone="warning">Only the owner can delete accounts in bulk.</Alert>;
  return (<div className="space-y-4">
    <PageHeader title="Clean up old accounts" subtitle="Remove accounts nobody uses. Customers with a running plan, money on account, or payment history are never removed, and every removed account goes to the Recycle bin so it can be put back." />
    <Card><div className="grid gap-3 sm:grid-cols-4">
      <Field label="Delete accounts that are"><Select value={f.criteria} onChange={(e) => setF({ ...f, criteria: e.target.value })} options={[{ value: "expired", label: "Expired long ago" }, { value: "inactive", label: "Never had a plan or payment" }]} /></Field>
      <Field label="Service type"><Select value={f.service_type} onChange={(e) => setF({ ...f, service_type: e.target.value })} options={[{ value: "", label: "All" }, { value: "hotspot", label: "Hotspot" }, { value: "pppoe", label: "PPPoE" }, { value: "static", label: "Static" }]} /></Field>
      <Field label="Router"><Select value={f.router} onChange={(e) => setF({ ...f, router: e.target.value })} options={[{ value: "", label: "All" }, ...routers.map((r) => ({ value: String(r.id), label: r.name }))]} /></Field>
      <Field label="Older than (days)"><Input type="number" value={f.older_days} onChange={(e) => setF({ ...f, older_days: e.target.value })} /></Field></div>
      <div className="mt-3 flex gap-2"><Button variant="outline" onClick={async () => { try { setPrev(await post("/ops/cleanup/", f)); } catch (e) { toast(err(e), "error"); } }}>Preview</Button>
        <Button variant="danger" disabled={!prev?.count} onClick={async () => { if (!(await confirmAction(`Delete ${prev.count} accounts? They go to the Recycle bin.`, { danger: true }))) return;
          try { const r = await post("/ops/cleanup/", { ...f, commit: true }); toast(`${r.removed} removed`, "success"); setPrev(null); } catch (e) { toast(err(e), "error"); } }}>Delete users</Button></div></Card>
    {prev && <Card title={`${prev.count} accounts would be removed`}><Table rows={prev.rows} noDetails columns={[{ key: "account", label: "Account" }, { key: "customer", label: "Customer" }, dateCol("created_at", "Created")]} /></Card>}
  </div>);
}

/* ------------------------------------------------------------------ old TR-069 setup (VLAN/DHCP) */
export function AcsSetup() {
  const steps: [string, string][] = [
    ["Create a VLAN for the ACS", '/interface vlan add name=np-acs vlan-id=2025 interface=bridge-hotspot comment="NetPilot TR-069"'],
    ["Give it an address", '/ip address add address=192.168.120.1/21 interface=np-acs comment="NetPilot TR-069"'],
    ["Address pool for customer routers", '/ip pool add name=np-acs-pool ranges=192.168.120.5-192.168.127.254 comment="NetPilot TR-069"'],
    ["DHCP server", '/ip dhcp-server add name=np-acs-dhcp interface=np-acs address-pool=np-acs-pool disabled=no'],
    ["DHCP network", "/ip dhcp-server network add address=192.168.120.0/21 gateway=192.168.120.1 dns-server=192.168.120.1"],
    ["Internet for the ACS network", '/ip firewall nat add chain=srcnat action=masquerade src-address=192.168.120.0/21 comment="NetPilot TR-069"'],
    ["Speed limit for management traffic", '/queue simple add name=np-acs target=192.168.120.0/21 max-limit=10M/10M comment="NetPilot TR-069"'],
  ];
  return (<div className="space-y-4">
    <Alert tone="info">This is the older VLAN + DHCP way to manage fibre customers' routers. For new installs prefer PPPoE. Paste each command in the MikroTik terminal; check the interface name (<code>bridge-hotspot</code> or <code>bridge</code>) first.</Alert>
    {steps.map(([t, c]) => <Card key={t} title={t} action={<Button size="sm" variant="outline" onClick={() => navigator.clipboard.writeText(c)}>Copy</Button>}><pre className="whitespace-pre-wrap break-all rounded bg-slate-900 p-2 text-xs text-slate-100">{c}</pre></Card>)}
    <Card title="On the customer's router (Huawei, ZTE and similar)"><ol className="list-decimal space-y-1 pl-5 text-sm">
      <li>Open the router's page (usually 192.168.1.1 or 192.168.100.1) and log in as admin.</li><li>Find <b>TR-069</b> / <b>Remote management</b> / <b>ACS</b> settings.</li>
      <li>Turn it on; set the ACS URL to your GenieACS address (Settings → integrations), username and password as set there.</li>
      <li>Set periodic inform to 300 seconds and save. The device appears in TR-069 customer routers within a few minutes.</li></ol></Card>
  </div>);
}
