"use client";
import { useEffect, useRef, useState } from "react";
import { Bot, MessageCircle, Send, UserRound } from "lucide-react";
import { Alert, Badge, Button, Card, Empty, Input, Loading, Select, Textarea, useToast } from "@/components/ui";
import { get, post, results } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt } from "@/lib/format";
import { useApi, usePoll } from "@/lib/hooks";

const STATE: Record<string, { label: string; tone: string }> = {
  handover: { label: "Wants a person", tone: "amber" }, menu: { label: "With the bot", tone: "slate" },
  renew_confirm: { label: "Renewing", tone: "blue" }, fault_category: { label: "Reporting a fault", tone: "blue" },
  fault_details: { label: "Reporting a fault", tone: "blue" }, closed: { label: "Closed", tone: "slate" },
};

function Thread({ conv, onChange }: { conv: any; onChange: () => void }) {
  const toast = useToast();
  const { can } = useAuth();
  const [msgs, setMsgs] = useState<any[] | null>(null);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const load = async () => { try { setMsgs(await get(`/notifications/whatsapp/conversations/${conv.id}/messages/`)); } catch { /* keep what's shown */ } };
  useEffect(() => { setMsgs(null); load(); }, [conv.id]); // eslint-disable-line react-hooks/exhaustive-deps
  usePoll(async () => { await load(); return false; }, 5000, true);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [msgs?.length]);
  const act = async (path: string, msg: string) => {
    try { await post(`/notifications/whatsapp/conversations/${conv.id}/${path}/`); toast(msg); onChange(); load(); } catch (e: any) { toast(e.message, "error"); }
  };
  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!text.trim()) return;
    setSending(true);
    try { await post(`/notifications/whatsapp/conversations/${conv.id}/reply/`, { body: text }); setText(""); await load(); onChange(); }
    catch (err: any) { toast(err.message, "error"); }
    setSending(false);
  };
  const st = STATE[conv.state] ?? { label: conv.state, tone: "slate" };
  return (
    <Card className="lg:col-span-2"
      title={<span className="flex items-center gap-2"><MessageCircle className="h-5 w-5 text-green-600" />{conv.customer_name || conv.profile_name || `+${conv.phone}`}</span>}
      subtitle={<span>+{conv.phone}{conv.customer_account && <> · Account {conv.customer_account}</>}{conv.ticket_number && <> · Ticket {conv.ticket_number}</>}</span>}
      action={<div className="flex flex-wrap items-center gap-2"><Badge tone={st.tone}>{st.label}</Badge>
        {can("support.manage") && conv.state !== "handover" && <Button size="sm" variant="outline" onClick={() => act("take", "You're now handling this chat; the bot will stay quiet.")}>Take over</Button>}
        {can("support.manage") && conv.state === "handover" && <Button size="sm" variant="outline" onClick={() => act("return_to_bot", "Handed back to the bot.")}>Hand back to bot</Button>}</div>}>
      {conv.customer && <p className="mb-3 text-sm"><a className="link" href={`/admin/customers/${conv.customer}`}>Open customer profile</a></p>}
      <div className="h-[26rem] space-y-2 overflow-y-auto rounded-xl bg-[#efeae2] p-3 dark:bg-white/5" data-no-edit-pause>
        {msgs === null ? <Loading /> : msgs.length === 0 ? <p className="py-10 text-center text-sm text-slate-500">No messages yet.</p> : msgs.map((m) => (
          <div key={m.id} className={`flex ${m.direction === "out" ? "justify-end" : "justify-start"}`}>
            <div className={`max-w-[80%] rounded-xl px-3 py-2 text-sm shadow-sm ${m.direction === "out" ? (m.is_bot ? "bg-white dark:bg-slate-700" : "bg-[#d9fdd3] dark:bg-green-900/40") : "bg-white dark:bg-slate-800"}`}>
              <p className="mb-0.5 flex items-center gap-1 text-[11px] font-semibold text-slate-500">
                {m.direction === "out" ? (m.is_bot ? <Bot className="h-3 w-3" /> : <UserRound className="h-3 w-3" />) : null}{m.author_name}</p>
              <p className="whitespace-pre-line">{m.body}</p>
              <p className="mt-1 text-right text-[10px] text-slate-400">{dt(m.created_at)}{m.direction === "out" && ` · ${m.status}`}</p>
              {m.error && <p className="text-[11px] text-red-600">{m.error}</p>}
            </div>
          </div>))}
        <div ref={end} />
      </div>
      {can("support.manage") && (conv.can_reply ? (
        <form className="mt-3 flex items-end gap-2" onSubmit={send}>
          <Textarea rows={2} value={text} onChange={(e) => setText(e.target.value)} placeholder="Type a reply… (sending takes the chat over from the bot)"
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); (e.currentTarget.form as HTMLFormElement).requestSubmit(); } }} />
          <Button type="submit" loading={sending}><Send className="h-4 w-4" />Send</Button>
        </form>) : <Alert tone="warning" className="mt-3">The customer last wrote more than 24 hours ago. WhatsApp only allows replies within 24 hours of their last message — ask them to message you, or call them.</Alert>)}
    </Card>
  );
}

export default function WhatsAppInbox() {
  const [state, setState] = useState("");
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState<any>(null);
  const qs = new URLSearchParams({ ...(state ? { state } : {}), ...(search ? { search } : {}) }).toString();
  const list = useApi<any>(`/notifications/whatsapp/conversations/?${qs}`, [qs]);
  usePoll(async () => { list.reload(); return false; }, 8000, true);
  const rows = results<any>(list.data);
  useEffect(() => { if (open) { const fresh = rows.find((r) => r.id === open.id); if (fresh) setOpen(fresh); } }, [list.data]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <Card title="Conversations" subtitle="People waiting for a person are listed first.">
        <div className="mb-3 grid grid-cols-2 gap-2" data-no-edit-pause>
          <Input placeholder="Search name, phone, account" value={search} onChange={(e) => setSearch(e.target.value)} />
          <Select value={state} onChange={(e) => setState(e.target.value)} placeholder="All" options={[{ value: "handover", label: "Wants a person" }, { value: "menu", label: "With the bot" }]} />
        </div>
        {list.loading && !list.data ? <Loading /> : rows.length === 0 ? <Empty title="No WhatsApp conversations yet" icon={MessageCircle}>They appear here as soon as customers message your WhatsApp number.</Empty> : (
          <ul className="max-h-[32rem] divide-y divide-slate-100 overflow-y-auto dark:divide-white/10">
            {rows.map((c) => (
              <li key={c.id}>
                <button className={`w-full px-2 py-3 text-left hover:bg-slate-50 dark:hover:bg-white/5 ${open?.id === c.id ? "bg-slate-50 dark:bg-white/5" : ""}`} onClick={() => setOpen(c)}>
                  <span className="flex items-center justify-between gap-2"><span className="truncate font-medium">{c.customer_name || c.profile_name || `+${c.phone}`}</span>
                    <span className="flex items-center gap-1">{c.unread > 0 && <Badge tone="green">{c.unread}</Badge>}{c.state === "handover" && <Badge tone="amber">waiting</Badge>}</span></span>
                  <span className="block truncate text-xs text-slate-500">{c.last_message}</span>
                  <span className="block text-[11px] text-slate-400">{dt(c.last_message_at)}{c.assigned_name && ` · ${c.assigned_name}`}</span>
                </button>
              </li>))}
          </ul>)}
      </Card>
      {open ? <Thread conv={open} onChange={() => list.reload()} /> : (
        <Card className="lg:col-span-2"><Empty title="Choose a conversation" icon={MessageCircle}>Customers use WhatsApp to check their plan, renew with M-Pesa, report faults and track technicians. When they ask for a person, the chat lands here.</Empty></Card>)}
    </div>
  );
}
