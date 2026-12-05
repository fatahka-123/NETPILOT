"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { AlertTriangle, EyeOff, Inbox, Timer } from "lucide-react";
import { Alert, Badge, Button, Card, ErrorState, Loading, Modal, PageHeader, Select, Stat } from "@/components/ui";
import { useApi } from "@/lib/hooks";
import { post } from "@/lib/api";

const VIEWS = [
  { value: "attention", label: "Needs attention" }, { value: "overdue", label: "Overdue" },
  { value: "unseen", label: "Not seen by any staff" }, { value: "handled", label: "Handled" }, { value: "all", label: "Everything open" },
];

function waited(m: number) {
  if (m < 60) return `${m} min`;
  if (m < 2880) return `${Math.floor(m / 60)} h ${m % 60} min`;
  return `${Math.floor(m / 1440)} days`;
}

/** Owner's overview of every message, enquiry and request across NetPilot — reply, assign or close from here. */
export default function Communications() {
  const [view, setView] = useState("attention");
  const [kind, setKind] = useState("");
  const { data, error, loading, reload } = useApi<any>(`/core/inbox/?view=${view}${kind ? `&kind=${kind}` : ""}`);
  useEffect(() => { const t = setInterval(reload, 30000); return () => clearInterval(t); }, [reload]);
  const [open, setOpen] = useState<{ item: any; mode: "reply" | "assign" | "handled" } | null>(null);
  const [body, setBody] = useState("");
  const [assignee, setAssignee] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ tone: string; text: string } | null>(null);

  if (error && !loading) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  const s = data.summary;

  async function act(item: any, action: string, extra: any = {}) {
    setBusy(true); setMsg(null);
    try {
      const r = await post("/core/inbox/", { key: item.key, action, ...extra });
      setMsg({ tone: "success", text: r.detail }); setOpen(null); setBody(""); setAssignee(""); reload();
    } catch (e: any) { setMsg({ tone: "error", text: e?.message || "That didn't work." }); }
    setBusy(false);
  }

  return (
    <div className="space-y-6">
      <PageHeader title="Communications" subtitle="Every customer message, enquiry and request in one place. Updated every 30 seconds." />
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat icon={Inbox} label="Waiting on staff" value={s.needs_attention} tone={s.needs_attention ? "amber" : "green"} />
        <Stat icon={AlertTriangle} label="Overdue" value={s.overdue} hint="Past the response target" tone={s.overdue ? "red" : "green"} />
        <Stat icon={EyeOff} label="Not seen by any staff" value={s.unseen} tone={s.unseen ? "red" : "green"} />
        <Stat icon={Timer} label="Longest wait" value={s.needs_attention ? waited(s.oldest_waiting_minutes) : "—"} />
      </div>
      {Object.keys(s.by_kind).length > 0 && (
        <div className="flex flex-wrap gap-2 text-sm">{Object.entries(s.by_kind).map(([k, n]: any) => <Badge key={k}>{k}: {n}</Badge>)}</div>
      )}
      {msg && <Alert tone={msg.tone as any}>{msg.text}</Alert>}
      <Card>
        <div className="mb-4 flex flex-wrap gap-3">
          <Select aria-label="Show" value={view} onChange={(e) => setView(e.target.value)} options={VIEWS} />
          <Select aria-label="Type" value={kind} onChange={(e) => setKind(e.target.value)} placeholder="All types"
            options={Object.entries(data.kinds).map(([value, label]: any) => ({ value, label }))} />
        </div>
        {data.items.length === 0 ? (
          <p className="py-10 text-center text-sm text-slate-500">{view === "attention" ? "Nothing is waiting on staff right now." : "Nothing here."}</p>
        ) : (
          <ul className="divide-y divide-slate-100 dark:divide-slate-800">
            {data.items.map((i: any) => (
              <li key={i.key} className="flex flex-col gap-2 py-4 sm:flex-row sm:items-start">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge>{i.kind_label}</Badge>
                    {i.overdue && <Badge tone="red">Overdue</Badge>}
                    {i.unseen && <Badge tone="amber">Not seen by staff</Badge>}
                    {i.handled && <Badge tone="green">Handled{i.handled_by ? ` by ${i.handled_by}` : ""}</Badge>}
                    <span className="font-medium">{i.title}</span>
                  </div>
                  <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">{i.preview}</p>
                  <p className="mt-1 text-xs text-slate-500">
                    From {i.from_name || "unknown"}{i.from_contact ? ` · ${i.from_contact}` : ""} · {i.status}
                    {i.waiting_on_staff && !i.handled && <> · waiting <b className={i.overdue ? "text-red-600" : ""}>{waited(i.waiting_minutes)}</b> (target {waited(i.target_minutes)})</>}
                    {" · "}{i.assigned_to ? `assigned to ${i.assigned_to}` : "not assigned"}
                  </p>
                  {i.note && <p className="mt-1 text-xs text-slate-500">Note: {i.note}</p>}
                </div>
                <div className="flex shrink-0 flex-wrap gap-2">
                  {i.can_reply && <Button size="sm" onClick={() => setOpen({ item: i, mode: "reply" })}>Reply</Button>}
                  {["ticket", "whatsapp", "chat", "lead", "privacy"].includes(i.kind) && <Button size="sm" variant="outline" onClick={() => setOpen({ item: i, mode: "assign" })}>Assign</Button>}
                  {i.kind === "undelivered" && <Button size="sm" variant="outline" loading={busy} onClick={() => act(i, "retry")}>Send again</Button>}
                  {i.handled
                    ? <Button size="sm" variant="ghost" onClick={() => act(i, "reopen")}>Reopen</Button>
                    : <Button size="sm" variant="ghost" onClick={() => setOpen({ item: i, mode: "handled" })}>Mark handled</Button>}
                  {i.link && <Link href={i.link} className="self-center text-sm underline">Open</Link>}
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Modal open={!!open} onClose={() => setOpen(null)} title={open ? `${open.mode === "reply" ? "Reply" : open.mode === "assign" ? "Assign" : "Mark handled"} · ${open.item.title}` : ""}>
        {open && (
          <div className="space-y-3">
            {open.mode === "assign" ? (
              <Select aria-label="Staff member" value={assignee} onChange={(e) => setAssignee(e.target.value)} placeholder="Choose a staff member"
                options={data.staff.map((u: any) => ({ value: u.id, label: `${u.name} · ${u.role}` }))} />
            ) : (
              <textarea className="input min-h-[120px] w-full" value={body} onChange={(e) => setBody(e.target.value)}
                placeholder={open.mode === "reply" ? (open.item.kind === "lead" ? "SMS to the customer…" : "Your reply to the customer…") : "Optional note: what was done"} />
            )}
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setOpen(null)}>Cancel</Button>
              <Button loading={busy} disabled={(open.mode === "reply" && !body.trim()) || (open.mode === "assign" && !assignee)}
                onClick={() => act(open.item, open.mode, open.mode === "assign" ? { assignee } : { body })}>
                {open.mode === "reply" ? "Send reply" : open.mode === "assign" ? "Assign" : "Mark handled"}
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
