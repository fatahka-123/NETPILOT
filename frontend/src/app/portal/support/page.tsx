"use client";
import { MessageSquare, Paperclip, Star, Wrench } from "lucide-react";
import { CONTACT_PREFS, SUPPORT_CATEGORIES } from "@/components/ops/TeamTickets";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import AssistantChat from "@/components/AssistantChat";
import WhatsAppLink from "@/components/WhatsAppLink";
import { Alert, Badge, Button, Card, Field, Input, Loading, Modal, PageHeader, Select, Table, Textarea, useToast, ErrorState } from "@/components/ui";
import { get, post, upload } from "@/lib/api";
import { dt } from "@/lib/format";
import { useApi, usePoll } from "@/lib/hooks";

const CATS = SUPPORT_CATEGORIES.filter((c) => !["sms", "pppoe", "feature"].includes(c.value));

function TicketDetail({ id, onClose }: { id: number; onClose: () => void }) {
  const toast = useToast();
  const { data: t, reload, error: tError } = useApi<any>(`/support/tickets/${id}/`);
  const [msg, setMsg] = useState("");
  const [rating, setRating] = useState(0);
  if (tError) return <ErrorState error={tError} retry={reload} />;
  if (!t) return <Loading />;
  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-2"><Badge>{t.status}</Badge><Badge tone="blue">{SUPPORT_CATEGORIES.find((c) => c.value === t.category)?.label || t.category}</Badge><span className="text-sm text-slate-500">Priority {t.priority}</span>
        {t.network_incident && <Badge tone="amber">Linked to network incident</Badge>}</div>
      <p className="mb-4 whitespace-pre-line text-sm">{t.description}</p>
      <div className="max-h-72 space-y-3 overflow-y-auto">{(t.messages ?? []).map((m: any) => (
        <div key={m.id} className={`rounded-xl p-3 text-sm ${m.is_staff ? "bg-electric-50 dark:bg-electric-500/10" : "bg-slate-100 dark:bg-white/5"}`}>
          <p className="text-xs font-semibold">{m.author_name} · {dt(m.created_at)}</p><p className="mt-1 whitespace-pre-line">{m.body}</p></div>))}</div>
      {!["resolved", "closed"].includes(t.status) ? (
        <form className="mt-4 flex gap-2" onSubmit={async (e) => { e.preventDefault(); await post(`/support/tickets/${id}/reply/`, { body: msg }); setMsg(""); reload(); }}>
          <Input value={msg} onChange={(e) => setMsg(e.target.value)} placeholder="Write a reply…" aria-label="Reply" required /><Button type="submit">Send</Button>
        </form>
      ) : t.status === "resolved" ? (
        <div className="mt-4 rounded-xl border border-slate-200 p-4 dark:border-white/10">
          <p className="text-sm font-medium">How did we do?</p>
          <div className="mt-2 flex gap-1">{[1, 2, 3, 4, 5].map((n) => <button key={n} aria-label={`${n} stars`} onClick={() => setRating(n)}><Star className={`h-6 w-6 ${n <= rating ? "fill-amber-400 text-amber-400" : "text-slate-300"}`} /></button>)}</div>
          <Button size="sm" className="mt-3" disabled={!rating} onClick={async () => { await post(`/support/tickets/${id}/rate/`, { rating }); toast("Thanks for your feedback"); reload(); }}>Submit rating</Button>
          <Button size="sm" variant="ghost" className="ml-2 mt-3" onClick={async () => { await post(`/support/tickets/${id}/reopen/`, { reason: "Issue persists" }); reload(); }}>Still not fixed</Button>
        </div>
      ) : <p className="mt-4 text-sm text-slate-500">This ticket is closed{t.satisfaction_rating ? ` — you rated it ${t.satisfaction_rating}/5` : ""}.</p>}
      {!["resolved", "closed"].includes(t.status) && <Button size="sm" variant="outline" className="mt-3" onClick={async () => { try { await post(`/support/tickets/${id}/request_technician/`); toast("Technician visit requested"); reload(); } catch (e: any) { toast(e.message, "error"); } }}><Wrench className="h-4 w-4" />Request technician visit</Button>}
    </div>
  );
}

function LiveChat() {
  const [session, setSession] = useState<any>(null);
  const [msgs, setMsgs] = useState<any[]>([]);
  const [text, setText] = useState("");
  usePoll(async () => {
    if (!session) return true;
    const m = await get(`/support/chats/${session.id}/messages/`).catch(() => null);
    if (m) setMsgs(m);
    const s = await get(`/support/chats/${session.id}/`).catch(() => null);
    if (s) setSession(s);
    return s?.status === "closed";
  }, 4000, !!session && session.status !== "closed");
  if (!session) return <Button variant="outline" onClick={async () => setSession(await post("/support/chats/", { topic: "Customer chat" }))}><MessageSquare className="h-4 w-4" />Chat with an agent</Button>;
  return (
    <div>
      <p className="mb-2 text-sm">{session.status === "waiting" ? "Waiting for the next available agent…" : session.status === "active" ? "Connected to an agent" : "Chat ended"}</p>
      <div className="max-h-60 space-y-2 overflow-y-auto">{msgs.map((m) => <div key={m.id} className="rounded-lg bg-slate-100 p-2 text-sm dark:bg-white/5">{m.body}</div>)}</div>
      {session.status !== "closed" && <form className="mt-2 flex gap-2" onSubmit={async (e) => { e.preventDefault(); await post(`/support/chats/${session.id}/send/`, { body: text }); setText(""); setMsgs(await get(`/support/chats/${session.id}/messages/`)); }}>
        <Input value={text} onChange={(e) => setText(e.target.value)} aria-label="Chat message" required /><Button type="submit">Send</Button></form>}
    </div>
  );
}

function SupportInner() {
  const sp = useSearchParams();
  const toast = useToast();
  const tickets = useApi<any>("/support/tickets/");
  const [open, setOpen] = useState(false);
  const [view, setView] = useState<number | null>(null);
  const [form, setForm] = useState<any>({ subject: "", description: "", category: sp.get("category") || "no_internet", attach_diagnostics: !!sp.get("diag") });
  const [files, setFiles] = useState<FileList | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (sp.get("diag") || sp.get("category")) setOpen(true); }, [sp]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true);
    try {
      const ids: number[] = [];
      for (const f of Array.from(files || [])) { const fd = new FormData(); fd.append("file", f); fd.append("purpose", "ticket"); ids.push((await upload("/core/attachments/", fd)).id); }
      const t = await post("/support/tickets/", { ...form, attachments: ids });
      toast(t.merged ? `You already have ticket ${t.number} open for this — we added your message to it` : `Ticket ${t.number} created`); setOpen(false); tickets.reload(); setView(t.id);
    } catch (x: any) { toast(x.message, "error"); }
    setBusy(false);
  };

  return (
    <div>
      <PageHeader title="Support" actions={<Button onClick={() => setOpen(true)}>New ticket</Button>} />
      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2" title="My tickets">
          <Table rows={tickets.data?.results ?? []} onRowClick={(t: any) => setView(t.id)} columns={[
            { key: "number", label: "Ticket" }, { key: "subject", label: "Subject" }, { key: "status", label: "Status", render: (t: any) => <Badge>{t.status}</Badge> },
            { key: "updated_at", label: "Updated", render: (t: any) => dt(t.updated_at) }]} />
        </Card>
        <div className="space-y-6">
          <WhatsAppLink compact />
          <Card title="NetPilot assistant"><AssistantChat assistant="customer" compact /></Card>
          <Card title="Live agent"><LiveChat /></Card>
        </div>
      </div>
      <Modal open={open} onClose={() => setOpen(false)} title="Open a support ticket" wide>
        <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
          <Field label="Category"><Select value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} options={CATS} /></Field>
          <Field label="How should we reach you?"><Select value={form.contact_preference || ""} onChange={(e) => setForm({ ...form, contact_preference: e.target.value })} options={CONTACT_PREFS} /></Field>
          <Field label="Subject"><Input required maxLength={200} value={form.subject} onChange={(e) => setForm({ ...form, subject: e.target.value })} /></Field>
          <Field label="Describe the issue" hint={`${(form.description || "").length}/5000`} className="sm:col-span-2"><Textarea required maxLength={5000} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></Field>
          <Field label="Screenshots (optional)" hint="PNG/JPG/PDF up to 50 MB"><input type="file" multiple accept="image/*,.pdf" onChange={(e) => setFiles(e.target.files)} className="text-sm" /></Field>
          <label className="flex items-center gap-2 self-end text-sm"><input type="checkbox" checked={form.attach_diagnostics} onChange={(e) => setForm({ ...form, attach_diagnostics: e.target.checked })} /><Paperclip className="h-4 w-4" />Attach a diagnostic report</label>
          {["no_internet", "slow", "intermittent"].includes(form.category) && <Alert tone="info" className="sm:col-span-2">Tip: running diagnostics first often solves it instantly. We'll also check for outages in your area.</Alert>}
          <div className="sm:col-span-2"><Button type="submit" loading={busy}>Submit ticket</Button></div>
        </form>
      </Modal>
      <Modal open={!!view} onClose={() => { setView(null); tickets.reload(); }} title="Ticket" wide>{view && <TicketDetail id={view} onClose={() => setView(null)} />}</Modal>
    </div>
  );
}

export default function Support() { return <Suspense><SupportInner /></Suspense>; }
