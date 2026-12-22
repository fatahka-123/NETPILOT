"use client";
/* Keeping customers paying: expiring-soon and win-back lists, reminders on WhatsApp / SMS / Telegram, "Renew now"
 * (an M-Pesa request on the customer's phone), the customer list's service state, bulk actions and Telegram setup. */
import { useEffect, useMemo, useState } from "react";
import TabbedPage from "@/components/TabbedPage";
import { Alert, Badge, Button, Card, Empty, Field, Input, Loading, Modal, Select, Stat, Textarea, useToast } from "@/components/ui";
import { api, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt, kes } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const err = (e: any) => e?.message || "Something went wrong.";
export const CHANNELS = [{ value: "whatsapp", label: "WhatsApp" }, { value: "sms", label: "SMS" }, { value: "telegram", label: "Telegram" }];
const DEFAULT_TEXT: Record<string, string> = {
  expiring: "Hi {name}, your {plan} internet ends {date}. Renew now (KES {price}) to stay connected: {link}",
  winback: "Hi {name}, we miss you! Your {plan} internet ended {date}. Renew (KES {price}) and you're back online in a minute: {link}",
  expired: "Hi {name}, your {plan} internet ended {date}. Renew (KES {price}) to get back online: {link}",
};

/** "2 h ago", "3 days ago". */
export function ago(v: any) {
  if (!v) return "";
  const s = Math.max(0, (Date.now() - new Date(v).getTime()) / 1000);
  if (s < 90) return "just now";
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 129600) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
}
export const gb = (b: any) => (b ? (Number(b) >= 1e9 ? `${(Number(b) / 1e9).toFixed(1)} GB` : `${Math.round(Number(b) / 1e6)} MB`) : "0 GB");

/* ------------------------------------------------------------------ reminder window */
export function RemindModal({ ids, kind, open, onClose, onDone }: { ids: any[]; kind: "expiring" | "winback" | "expired"; open: boolean; onClose: () => void; onDone?: () => void }) {
  const toast = useToast();
  const [channel, setChannel] = useState("whatsapp");
  const [text, setText] = useState(DEFAULT_TEXT[kind]);
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<any>(null);
  useEffect(() => { if (open) { setText(DEFAULT_TEXT[kind]); setRes(null); } }, [open, kind]);
  const send = async () => {
    setBusy(true);
    try {
      const r = await post("/ops/renewals/remind/", { ids, channel, text, kind });
      setRes(r);
      toast(`Sent ${r.sent}${r.skipped ? `, ${r.skipped} skipped` : ""}${r.failed ? `, ${r.failed} failed` : ""}`, r.sent ? "success" : "error");
      onDone?.();
    } catch (e) { toast(err(e), "error"); }
    setBusy(false);
  };
  return (
    <Modal open={open} onClose={onClose} title={`Send a renewal reminder to ${ids.length} customer${ids.length === 1 ? "" : "s"}`}>
      <div className="space-y-3" data-testid="remind-modal">
        <Field label="Send by">
          <div className="flex gap-2" role="radiogroup">
            {CHANNELS.map((c) => (
              <button key={c.value} type="button" role="radio" aria-checked={channel === c.value} data-testid={`channel-${c.value}`}
                onClick={() => setChannel(c.value)}
                className={`rounded-xl border px-4 py-2 text-sm font-semibold ${channel === c.value ? "border-electric-500 bg-electric-50 text-electric-700 dark:bg-white/10" : "border-slate-300 dark:border-white/15"}`}>
                {c.label}</button>
            ))}
          </div>
        </Field>
        {channel === "telegram" && <Alert tone="info">Only customers who connected Telegram get it; the others are listed as skipped. Send them their Telegram link from their customer page.</Alert>}
        <Field label="Message" hint="{name}, {plan}, {price}, {date} and {link} (their own renew link) are filled in for each customer.">
          <Textarea value={text} onChange={(e) => setText(e.target.value)} rows={4} data-testid="remind-text" />
        </Field>
        {res && <Alert tone={res.failed || res.skipped ? "warning" : "success"}>
          Sent {res.sent}{res.skipped ? ` · skipped ${res.skipped}` : ""}{res.failed ? ` · failed ${res.failed}` : ""}
          {res.problems?.length > 0 && <ul className="mt-1 list-disc pl-5 text-xs">{res.problems.map((p: string) => <li key={p}>{p}</li>)}</ul>}
        </Alert>}
        <div className="flex gap-2">
          <Button onClick={send} loading={busy} disabled={!ids.length || busy} data-testid="remind-send">Send to {ids.length}</Button>
          <Button variant="outline" onClick={onClose}>Close</Button>
        </div>
      </div>
    </Modal>
  );
}

/** Ask the customer to pay for the same plan: an M-Pesa request pops up on their phone. */
export function useRenewNow() {
  const toast = useToast();
  return async (s: { id: any; customer?: string; plan?: string; price?: any; phone?: string }) => {
    const { confirmAction } = await import("@/components/Dialogs");
    if (!(await confirmAction(`Send an M-Pesa request${s.price ? ` for ${kes(s.price)}` : ""} to ${s.customer || "the customer"}${s.phone ? ` (${s.phone})` : ""}? Their plan renews when they enter their PIN.`))) return;
    try { const r = await post("/ops/renewals/renew-now/", { subscription: s.id }); toast(r.detail, "success"); } catch (e) { toast(err(e), "error"); }
  };
}

/* ------------------------------------------------------------------ expiring soon / win back */
function RenewalList({ kind }: { kind: "expiring" | "winback" }) {
  const { can } = useAuth();
  const [days, setDays] = useState(kind === "expiring" ? "3" : "30");
  const [n, setN] = useState(0);
  const { data, loading } = useApi<any>(`/ops/renewals/${kind}/?days=${days}`, [days, n]);
  const rows: any[] = data?.results ?? [];
  const [sel, setSel] = useState<Set<any>>(new Set());
  const [open, setOpen] = useState(false);
  const renewNow = useRenewNow();
  useEffect(() => setSel(new Set()), [days]);
  const all = rows.length > 0 && rows.every((r) => sel.has(r.id));
  const manage = can("customers.manage") || can("notifications.manage") || can("subscriptions.manage");
  const value = useMemo(() => rows.reduce((t, r) => t + Number(r.price || 0), 0), [rows]);
  return (
    <div className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-3">
        <Stat label={kind === "expiring" ? "Plans ending soon" : "Not renewed"} value={rows.length} tone={kind === "expiring" ? "amber" : "red"} />
        <Stat label={kind === "expiring" ? "Revenue at stake" : "Revenue to win back"} value={kes(value)} tone="green" />
        <Stat label="Reminded already" value={rows.filter((r) => r.last_reminded_at).length} tone="blue" />
      </div>
      <Card>
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <span className="text-sm text-slate-500">{kind === "expiring" ? "Ending in the next" : "Ended in the last"}</span>
          <div className="w-36"><Select aria-label="Days" value={days} onChange={(e) => setDays(e.target.value)}
            options={(kind === "expiring" ? ["1", "2", "3", "7"] : ["7", "14", "30", "60", "90"]).map((d) => ({ value: d, label: `${d} day${d === "1" ? "" : "s"}` }))} /></div>
          <div className="flex-1" />
          {manage && <Button disabled={!sel.size} onClick={() => setOpen(true)} data-testid="remind-open">Remind {sel.size || ""} ticked</Button>}
          {manage && rows.length > 0 && <Button variant="outline" onClick={() => { setSel(new Set(rows.map((r) => r.id))); setOpen(true); }} data-testid="remind-all">Remind all {rows.length}</Button>}
        </div>
        {loading && !data ? <Loading /> : !rows.length ? <Empty title={kind === "expiring" ? "No plans end in this period." : "Nobody to win back in this period."} /> : (
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm" data-testid={`${kind}-table`}>
              <thead><tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500 dark:border-white/10">
                <th className="px-3 py-2.5"><input type="checkbox" aria-label="Tick all" className="h-4 w-4" checked={all} onChange={(e) => setSel(e.target.checked ? new Set(rows.map((r) => r.id)) : new Set())} /></th>
                <th className="px-3 py-2.5">Customer</th><th className="px-3 py-2.5">Plan</th><th className="px-3 py-2.5">{kind === "expiring" ? "Ends" : "Ended"}</th>
                <th className="px-3 py-2.5">Last reminded</th><th className="px-3 py-2.5" />
              </tr></thead>
              <tbody className="divide-y divide-slate-100 dark:divide-white/5">
                {rows.map((r) => (
                  <tr key={r.id}>
                    <td className="px-3 py-3"><input type="checkbox" aria-label={`Tick ${r.customer}`} className="h-4 w-4" checked={sel.has(r.id)} onChange={(e) => setSel((s) => { const x = new Set(s); if (e.target.checked) x.add(r.id); else x.delete(r.id); return x; })} /></td>
                    <td className="px-3 py-3"><a className="font-medium hover:underline" href={`/admin/customers/${r.customer_id}`}>{r.customer}</a>
                      <span className="block text-xs text-slate-500">{r.account} · {r.phone}{r.telegram ? " · Telegram ✓" : ""}</span></td>
                    <td className="px-3 py-3">{r.plan}<span className="block text-xs text-slate-500">{kes(r.price)}</span></td>
                    <td className="px-3 py-3 whitespace-nowrap">{dt(r.expires_at)}<span className="block text-xs text-slate-500">
                      {kind === "expiring" ? (r.hours_left < 24 ? `in ${Math.max(0, Math.round(r.hours_left))} h` : `in ${Math.round(r.hours_left / 24)} day${Math.round(r.hours_left / 24) === 1 ? "" : "s"}`) : `${r.days_since} day${r.days_since === 1 ? "" : "s"} ago`}</span></td>
                    <td className="px-3 py-3 text-xs text-slate-500">{r.last_reminded_at ? <>{ago(r.last_reminded_at)}<span className="block">by {CHANNELS.find((c) => c.value === r.last_reminded_by)?.label || r.last_reminded_by}</span></> : "Not yet"}</td>
                    <td className="px-3 py-3 text-right whitespace-nowrap">
                      {manage && <Button size="sm" variant="outline" onClick={() => { setSel(new Set([r.id])); setOpen(true); }}>Remind</Button>}{" "}
                      {can("subscriptions.manage") && <Button size="sm" variant="outline" onClick={() => renewNow(r)} data-testid="renew-now">Renew now</Button>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <RemindModal ids={Array.from(sel)} kind={kind} open={open} onClose={() => setOpen(false)} onDone={() => setN((x) => x + 1)} />
    </div>
  );
}

export function Renewals() {
  return <TabbedPage title="Renewals & win-back" subtitle="Remind customers before their plan ends, and bring back the ones who didn't renew. Every message carries the customer's own renew link: they pay with M-Pesa and are back online automatically."
    tabs={[{ value: "expiring", label: "Expiring soon", render: () => <RenewalList kind="expiring" /> },
      { value: "winback", label: "Win back", render: () => <RenewalList kind="winback" /> }]} />;
}

/* ------------------------------------------------------------------ customer list: service state + bulk actions */
export function ServiceCell({ s, what }: { s: any; what: "connection" | "ends" | "data" }) {
  if (!s) return <span className="text-slate-400">—</span>;
  if (what === "connection") {
    if (s.connection === "online") return <Badge tone="green">Online</Badge>;
    if (s.connection === "offline") return <span><Badge tone="slate">Offline</Badge><span className="block text-xs text-slate-500">{s.last_online_at ? `since ${ago(s.last_online_at).replace(" ago", "")}` : "not seen yet"}</span></span>;
    return <span className="text-slate-400">—</span>;
  }
  if (what === "data") return <span className="whitespace-nowrap">{gb(s.month_bytes)}</span>;
  if (!s.plan_ends_at) return <span className="text-slate-400">{s.plan_status === "none" ? "No plan" : "—"}</span>;
  const d = Number(s.days_left);
  const live = ["active", "grace"].includes(s.plan_status) && d > 0;
  const tone = !live ? "red" : d <= 3 ? "amber" : "green";
  const text = live ? (d < 1 ? `in ${Math.max(1, Math.round(d * 24))} h` : `in ${Math.round(d)} day${Math.round(d) === 1 ? "" : "s"}`)
    : `ended ${Math.max(0, Math.round(-d))} day${Math.round(-d) === 1 ? "" : "s"} ago`;
  return <span className="whitespace-nowrap"><Badge tone={tone}><span>{text}</span></Badge><span className="block text-xs text-slate-500">{s.plan}</span></span>;
}

export function CustomerBulkBar({ ids, done }: { ids: any[]; done: () => void }) {
  const { can } = useAuth();
  const toast = useToast();
  const [mode, setMode] = useState<"" | "message" | "router" | "plan">("");
  const [channel, setChannel] = useState("whatsapp");
  const [text, setText] = useState("Hi {name}, ");
  const [target, setTarget] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<any>(null);
  const routers = useApi<any>(mode === "router" ? "/network/routers/?page_size=200" : null, [mode]);
  const plans = useApi<any>(mode === "plan" ? "/catalog/products/?category=internet&page_size=200" : null, [mode]);
  const run = async () => {
    setBusy(true); setRes(null);
    try {
      const body: any = { customers: ids, action: mode, reason };
      if (mode === "message") Object.assign(body, { channel, text });
      if (mode === "router") body.router = target;
      if (mode === "plan") body.plan = target;
      const r = await post("/ops/customers/bulk/", body);
      setRes(r);
      toast(mode === "message" ? `Sent ${r.sent}${r.failed ? `, ${r.failed} not sent` : ""}` : `${r.affected} customer${r.affected === 1 ? "" : "s"} changed`, (r.failed ? "error" : "success"));
      if (!(mode === "message" && r.failed)) { setMode(""); done(); }
    } catch (e) { toast(err(e), "error"); }
    setBusy(false);
  };
  const opts = (mode === "router" ? routers.data?.results : plans.data?.results) || [];
  return (<>
    {(can("customers.manage") || can("notifications.manage")) && <Button size="sm" onClick={() => { setMode("message"); setRes(null); }} data-testid="bulk-message">Send message</Button>}
    {can("network.manage") && <Button size="sm" variant="outline" onClick={() => { setMode("router"); setTarget(""); setRes(null); }} data-testid="bulk-router">Move to router</Button>}
    {can("subscriptions.manage") && <Button size="sm" variant="outline" onClick={() => { setMode("plan"); setTarget(""); setRes(null); }} data-testid="bulk-plan">Move to plan</Button>}
    <Modal open={!!mode} onClose={() => setMode("")} title={mode === "message" ? `Message ${ids.length} customers` : mode === "router" ? `Move ${ids.length} customers to another router` : `Move ${ids.length} customers to another plan`}>
      <div className="space-y-3" data-testid="bulk-modal">
        {mode === "message" ? <>
          <Field label="Send by"><Select value={channel} onChange={(e) => setChannel(e.target.value)} options={CHANNELS} /></Field>
          <Field label="Message" hint="{name} and {account} are filled in for each customer."><Textarea value={text} onChange={(e) => setText(e.target.value)} data-testid="bulk-text" /></Field>
        </> : <>
          <Field label={mode === "router" ? "New router" : "New plan"}>
            <Select value={target} onChange={(e) => setTarget(e.target.value)} placeholder="Choose…" options={opts.map((o: any) => ({ value: String(o.id), label: mode === "plan" ? `${o.name} · ${kes(o.price)}` : `${o.name}${o.host ? ` (${o.host})` : ""}` }))} data-testid="bulk-target" />
          </Field>
          {mode === "plan" && <Alert tone="info">Their current plan is changed to this one; running plans keep their end date and get the new speed straight away. Expired customers still pay before they're back online.</Alert>}
          <Field label="Why (recorded)"><Input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. moving the estate to the new tower" data-testid="bulk-reason" /></Field>
        </>}
        {res?.problems?.length > 0 && <Alert tone="warning"><ul className="list-disc pl-5 text-xs">{res.problems.map((p: string) => <li key={p}>{p}</li>)}</ul></Alert>}
        <div className="flex gap-2"><Button onClick={run} loading={busy} disabled={busy || (mode !== "message" && (!target || reason.trim().length < 5))} data-testid="bulk-run">
          {mode === "message" ? "Send" : "Apply"}</Button><Button variant="outline" onClick={() => setMode("")}>Cancel</Button></div>
      </div>
    </Modal>
  </>);
}

/* ------------------------------------------------------------------ Telegram */
export function TelegramSetup() {
  const toast = useToast();
  const { can } = useAuth();
  const [n, setN] = useState(0);
  const { data, loading } = useApi<any>("/notifications/telegram/settings/", [n]);
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const save = async (body: any) => {
    setBusy(true);
    try { await api("/notifications/telegram/settings/", { method: "PUT", json: body }); toast("Saved", "success"); setToken(""); setN(n + 1); } catch (e) { toast(err(e), "error"); }
    setBusy(false);
  };
  if (loading && !data) return <Loading />;
  const d = data || {};
  return (
    <Card title="Telegram" subtitle="Free messages to customers who connect Telegram. Create a bot once, paste its token here, switch to live." >
      <div className="space-y-3" data-testid="telegram-setup">
        <ol className="list-decimal space-y-1 pl-5 text-sm text-slate-600 dark:text-slate-300">
          <li>In Telegram, open <b>@BotFather</b>, send <code>/newbot</code>, choose a name (e.g. &quot;NetPilot Busia&quot;) and a username ending in &quot;bot&quot;.</li>
          <li>Copy the token BotFather gives you (it looks like <code>123456789:AAE…</code>) and paste it below.</li>
          <li>Switch to <b>Live</b>. Customers then connect from their portal (Account → Connect Telegram) or with the link on their customer page.</li>
        </ol>
        <div className="flex flex-wrap gap-4 text-sm">
          <span>Mode: <Badge tone={d.mode === "live" ? "green" : d.mode === "disabled" ? "red" : "slate"}>{d.mode}</Badge></span>
          <span>Bot: <b>{d.bot_username ? `@${d.bot_username}` : "not set"}</b></span>
          <span>Token: <b>{d.token?.set ? d.token.hint : "not set"}</b></span>
          <span>Customers connected: <b>{d.connected_people ?? 0}</b></span>
        </div>
        {d.last_error && <Alert tone="warning">{d.last_error}</Alert>}
        {can("integrations.manage") && <>
          <Field label="Bot token" hint="Kept encrypted; never shown again."><Input type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} placeholder={d.token?.set ? "Saved — paste a new one to replace it" : "123456789:AAE…"} data-testid="telegram-token" /></Field>
          <div className="flex flex-wrap gap-2">
            <Button disabled={!token || busy} loading={busy} onClick={() => save({ bot_token: token })}>Save token</Button>
            {d.mode !== "live" && <Button variant="outline" disabled={!d.token?.set || busy} onClick={() => save({ mode: "live" })}>Switch to live</Button>}
            {d.mode !== "demo" && <Button variant="outline" disabled={busy} onClick={() => save({ mode: "demo" })}>Back to demo</Button>}
          </div>
          {d.mode === "demo" && <p className="text-xs text-slate-500">Demo mode: Telegram messages are recorded as &quot;simulated&quot; and nothing is sent.</p>}
        </>}
      </div>
    </Card>
  );
}

/** A customer's Telegram connect link (staff: their customer page; customers: their account page). */
export function TelegramConnect({ customerId, self }: { customerId?: any; self?: boolean }) {
  const toast = useToast();
  const [n, setN] = useState(0);
  const { data } = useApi<any>(`/notifications/telegram/link/${customerId ? `?customer=${customerId}` : ""}`, [customerId, n]);
  if (!data) return null;
  if (!data.ready) return self ? null : <p className="text-xs text-slate-500" data-testid="telegram-connect">Telegram isn&apos;t set up yet (Settings → SMS &amp; WhatsApp setup → Telegram).</p>;
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm" data-testid="telegram-connect">
      <span>Telegram: {data.connected ? <Badge tone="green">connected</Badge> : <Badge tone="slate">not connected</Badge>}</span>
      {self ? (!data.connected ? <Button size="sm" href={data.link}>Connect Telegram</Button>
        : <Button size="sm" variant="outline" onClick={async () => { try { await api("/notifications/telegram/link/", { method: "DELETE" }); setN(n + 1); } catch (e) { toast(err(e), "error"); } }}>Stop Telegram messages</Button>)
        : !data.connected && <>
          <Button size="sm" variant="outline" onClick={() => { navigator.clipboard?.writeText(data.link); toast("Link copied", "success"); }}>Copy link</Button>
          <Button size="sm" variant="outline" onClick={async () => { try { await post(`/ops/customers/${customerId}/message/`, { channel: "sms", text: `Get your internet reminders on Telegram: open ${data.link} and press Start.` }); toast("Link sent by SMS", "success"); } catch (e) { toast(err(e), "error"); } }}>Send link by SMS</Button>
        </>}
    </div>
  );
}
