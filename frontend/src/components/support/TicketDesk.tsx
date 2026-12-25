"use client";
// Support desk part 2: the customer at a glance, safe one-tap fixes and ready-made replies (English / Swahili).
// None of these give internet: Reconnect keeps an unpaid customer off, the M-Pesa prompt is for their own plan's price.
import { useState } from "react";
import { Badge, Button, Card, Select, useToast } from "@/components/ui";
import { ask, confirmAction } from "@/components/Dialogs";
import { post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt, kes } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const tone = (s?: string) => (s === "online" || s === "active" ? "green" : s === "offline" || s === "expired" || s === "suspended" ? "red" : "slate");

export function CustomerGlance({ id }: { id: number }) {
  const { data: s, error, reload } = useApi<any>(`/support/tickets/${id}/summary/`);
  if (error) return <Card title="Customer at a glance"><p className="text-sm text-slate-500">Couldn't load. <button className="link" onClick={reload}>Try again</button></p></Card>;
  if (!s) return <Card title="Customer at a glance"><p className="text-sm text-slate-500">Loading…</p></Card>;
  if (!s.customer) return null;
  const rx = s.signal?.rx_power;
  return (
    <Card title="Customer at a glance">
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 text-sm">
        <dt className="text-slate-500">Plan</dt>
        <dd>{s.plan ? <>{s.plan.name} <Badge tone={s.plan.running ? "green" : "red"}>{s.plan.running ? "Paid" : "Not paid"}</Badge><span className="block text-xs text-slate-500">{s.plan.running ? "Ends" : "Ended"} {dt(s.plan.expires_at)}</span></> : "No plan"}</dd>
        <dt className="text-slate-500">Online now</dt>
        <dd>{s.online === null ? <span className="text-slate-500">Hotspot / unknown</span> : s.online ? <><Badge tone="green">Online</Badge>{s.uptime && <span className="ml-1 text-xs text-slate-500">for {s.uptime}</span>}</> : <Badge tone="red">Offline</Badge>}</dd>
        <dt className="text-slate-500">Last payment</dt>
        <dd>{s.last_payment ? <>{kes(s.last_payment.amount)} <span className="text-xs text-slate-500">{s.last_payment.method} · {dt(s.last_payment.when)} · {s.last_payment.status}</span></> : s.balance === null ? <span className="text-slate-500">—</span> : "None yet"}</dd>
        <dt className="text-slate-500">Router</dt>
        <dd>{s.router ? <>{s.router.name} <Badge tone={tone(s.router.status)}>{s.router.status}</Badge>{s.router.sample && <span className="ml-1 text-xs text-slate-500">sample</span>}</> : "—"}</dd>
        {s.signal && <><dt className="text-slate-500">Signal</dt><dd>{rx} dBm <Badge tone={rx >= -25 ? "green" : rx >= -27 ? "amber" : "red"}>{rx >= -25 ? "Good" : rx >= -27 ? "Weak" : "Bad"}</Badge><span className="block text-xs text-slate-500">{s.signal.source}</span></dd></>}
        {s.outage && <><dt className="text-slate-500">Outage</dt><dd><Badge tone="amber">{s.outage.reference}</Badge> <span className="text-xs">{s.outage.title}</span></dd></>}
        {s.other_open_tickets > 0 && <><dt className="text-slate-500">Other tickets</dt><dd>{s.other_open_tickets} still open</dd></>}
      </dl>
    </Card>
  );
}

export function QuickFixes({ id, onDone }: { id: number; onDone: () => void }) {
  const toast = useToast();
  const { can } = useAuth();
  const [busy, setBusy] = useState("");
  if (!can("support.manage")) return null;
  const run = async (action: string, data: any = {}) => {
    setBusy(action);
    try { const r = await post<any>(`/support/tickets/${id}/fix/`, { action, ...data }); toast(r.detail, "success"); onDone(); }
    catch (e: any) { toast(e.message, "error"); }
    finally { setBusy(""); }
  };
  return (
    <Card title="Quick fixes">
      <div className="space-y-2">
        <Button variant="outline" className="w-full" disabled={!!busy} onClick={() => run("diagnose")}>{busy === "diagnose" ? "Checking…" : "Check the line"}</Button>
        <Button variant="outline" className="w-full" disabled={!!busy} onClick={async () => { if (await confirmAction("Sign the customer out so their router reconnects? A paid customer comes straight back; an unpaid one stays off.", { okLabel: "Reconnect" })) run("reconnect"); }}>{busy === "reconnect" ? "Reconnecting…" : "Reconnect"}</Button>
        <Button variant="outline" className="w-full" disabled={!!busy} onClick={async () => { const phone = await ask("Send an M-Pesa prompt for their plan's normal price to this number (leave empty for the number on their account):", { okLabel: "Send prompt" }); if (phone !== null) run("pay_prompt", { phone }); }}>{busy === "pay_prompt" ? "Sending…" : "Send M-Pesa prompt"}</Button>
        <p className="text-xs text-slate-500">Each fix is saved on the ticket as a note. Nothing here adds free time.</p>
      </div>
    </Card>
  );
}

export function ReplyPicker({ name, account, onPick }: { name: string; account: string; onPick: (text: string) => void }) {
  const { data } = useApi<any[]>("/support/tickets/replies/");
  const [lang, setLang] = useState<"en" | "sw">("en");
  if (!data?.length) return null;
  const first = (name || "").split(" ")[0] || "there";
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Select aria-label="Ready-made reply" value="" onChange={(e) => { const r = data[Number(e.target.value)]; if (r) onPick((r[lang] || r.en || r.sw).replaceAll("{name}", first).replaceAll("{account}", account || "")); }}
        placeholder="Insert a ready-made reply…" options={data.map((r, i) => ({ value: String(i), label: r.title }))} />
      <div className="flex overflow-hidden rounded-lg border text-xs">
        {(["en", "sw"] as const).map((l) => <button key={l} type="button" onClick={() => setLang(l)} className={`px-2 py-1 ${lang === l ? "bg-electric-600 text-white" : ""}`}>{l === "en" ? "English" : "Kiswahili"}</button>)}
      </div>
    </div>
  );
}
