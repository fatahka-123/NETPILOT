"use client";
import { Bot, Camera, MapPin, Navigation, Phone } from "lucide-react";
import { useParams } from "next/navigation";
import { useState } from "react";
import { Alert, Badge, Button, Card, Field, Input, Loading, PageHeader, Textarea, useToast, ErrorState } from "@/components/ui";
import { patch, post, upload } from "@/lib/api";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useAuth } from "@/lib/auth";

export default function Job() {
  const { id } = useParams<{ id: string }>();
  const toast = useToast();
  const { data: j, loading, reload, error } = useApi<any>(`/support/work-orders/${id}/`);
  const [report, setReport] = useState("");
  const [sig, setSig] = useState("");
  const [code, setCode] = useState("");
  const [why, setWhy] = useState("");
  const [busy, setBusy] = useState(false);
  const { can } = useAuth();
  const [notes, setNotes] = useState<string | null>(null);
  const [readings, setReadings] = useState({ signal_dbm: "", ccq: "", speed_down: "", speed_up: "" });
  const [ai, setAi] = useState<any>(null);
  const [q, setQ] = useState("");
  if (error && !loading) return <ErrorState error={error} retry={reload} />;
  if (loading || !j) return <Loading />;
  const act = async (path: string, body: any = {}) => { try { await post(`/support/work-orders/${id}/${path}/`, body); toast("Updated"); reload(); } catch (e: any) { toast(e.message, "error"); } };
  const toggle = async (i: number) => { const list = j.checklist.map((c: any, k: number) => (k === i ? { ...c, done: !c.done } : c)); await post(`/support/work-orders/${id}/update_checklist/`, { checklist: list }); reload(); };
  const closed = ["completed", "cancelled"].includes(j.status);
  const needsCode = !!j.customer && ["installation", "repair", "relocation"].includes(j.work_type) && !j.customer_confirmed_at;
  return (
    <div>
      <PageHeader back="/tech" title={<span className="flex items-center gap-3">{j.title}<Badge>{j.status}</Badge></span>} subtitle={`${j.number} · ${j.work_type.replace(/_/g, " ")} · scheduled ${dt(j.scheduled_start)}`}
        actions={!closed && <>{j.status === "scheduled" && <Button variant="outline" onClick={() => act("en_route")}><Navigation className="h-4 w-4" />On my way</Button>}{["scheduled", "en_route", "open"].includes(j.status) && <Button onClick={() => act("start")}>Arrived — start job</Button>}</>} />
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <Card title="Checklist">
            <ul className="space-y-2">{j.checklist.map((c: any, i: number) => (
              <li key={i}><label className="flex items-center gap-3 rounded-xl border border-slate-200 p-3 dark:border-white/10"><input type="checkbox" className="h-5 w-5" checked={c.done} disabled={closed} onChange={() => toggle(i)} /><span className={c.done ? "text-slate-400 line-through" : ""}>{c.item}</span></label></li>))}</ul>
          </Card>
          <Card title="Readings & repair notes">
            <div className="grid gap-3 sm:grid-cols-4">{Object.keys(readings).map((k) => <Field key={k} label={k.replace("_", " ")}><Input value={(readings as any)[k] || j.signal_readings?.[k] || ""} onChange={(e) => setReadings({ ...readings, [k]: e.target.value })} disabled={closed} /></Field>)}</div>
            <Field label="Repair notes" className="mt-3"><Textarea value={notes ?? j.repair_notes} onChange={(e) => setNotes(e.target.value)} disabled={closed} /></Field>
            {!closed && <Button className="mt-3" variant="outline" onClick={async () => { await patch(`/support/work-orders/${id}/`, { repair_notes: notes ?? j.repair_notes, signal_readings: { ...j.signal_readings, ...Object.fromEntries(Object.entries(readings).filter(([, v]) => v)) } }); toast("Saved"); reload(); }}>Save</Button>}
          </Card>
          <Card title="Photos" action={!closed && <label className="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-electric-500 px-3 py-2 text-sm font-semibold text-white"><Camera className="h-4 w-4" />Add photo
            <input type="file" accept="image/*" capture="environment" hidden onChange={async (e) => { const f = e.target.files?.[0]; if (!f) return; const fd = new FormData(); fd.append("image", f); fd.append("caption", f.name); try { await upload(`/support/work-orders/${id}/add_photo/`, fd); reload(); } catch (x: any) { toast(x.message, "error"); } }} /></label>}>
            <div className="grid grid-cols-3 gap-2">{j.photos.map((p: any) => <img key={p.id} src={p.image} alt={p.caption} className="aspect-square rounded-xl object-cover" />)}</div>
            {!j.photos.length && <p className="text-sm text-slate-500">No photos yet.</p>}
          </Card>
          {!closed ? (
            <Card title="Complete job">
              <Field label="Completion report"><Textarea value={report} onChange={(e) => setReport(e.target.value)} placeholder="What was found, what was done, final readings…" /></Field>
              <Field label="Customer name (sign-off)" className="mt-3"><Input value={sig} onChange={(e) => setSig(e.target.value)} /></Field>
              {j.checklist.some((c: any) => !c.done) && <Alert tone="warning" className="mt-3">Some checklist items are not ticked.</Alert>}
              {["installation", "repair", "relocation", "maintenance"].includes(j.work_type) && !j.photos.length && <Alert tone="warning" className="mt-3">Add at least one photo of the finished work (Photos, above).</Alert>}
              {needsCode && (
                <div className="mt-4 rounded-xl border border-slate-200 p-3 dark:border-white/10">
                  <p className="text-sm font-semibold">Customer's code</p>
                  <p className="mt-1 text-xs text-slate-500">When the work is done and their internet works, send the customer a code on WhatsApp. They read it to you — that's the proof you were there.</p>
                  <div className="mt-2 flex flex-wrap items-end gap-2">
                    <Button size="sm" variant="outline" disabled={busy} onClick={async () => { setBusy(true); try { const r = await post<any>(`/support/work-orders/${id}/send-code/`); toast(r.detail, "success"); reload(); } catch (e: any) { toast(e.message, "error"); } finally { setBusy(false); } }}>{j.confirm_code_sends ? "Send a new code" : "Send code to customer"}</Button>
                    <Field label="Code from customer"><Input inputMode="numeric" maxLength={6} value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} placeholder="6 digits" /></Field>
                  </div>
                  {j.confirm_code_sent_at && <p className="mt-1 text-xs text-slate-500">Last code sent {dt(j.confirm_code_sent_at)}.</p>}
                  {can("fieldops.manage") && <Field label="Manager: close without the code (reason)" className="mt-2"><Input value={why} onChange={(e) => setWhy(e.target.value)} placeholder="e.g. customer's phone is off — confirmed by call" /></Field>}
                </div>)}
              <Button className="mt-4" onClick={() => act("complete", { report, customer_signature_name: sig, confirm_code: code, override_reason: why, force: false })} disabled={!report || (needsCode && code.length !== 6 && !(can("fieldops.manage") && why.trim().length >= 5))}>Complete job</Button>
            </Card>
          ) : <Alert tone="success">Completed {dt(j.completed_at)}. {j.customer_confirmed_at ? " Customer confirmed with their code." : j.proof_override_reason ? ` ${j.proof_override_reason}` : ""}{j.customer_signature_name && ` Signed off by ${j.customer_signature_name}.`}<span className="mt-1 block whitespace-pre-line">{j.completion_report}</span></Alert>}
        </div>
        <div className="space-y-6">
          {j.customer_contact && <Card title="Customer"><p className="font-medium">{j.customer_contact.name}</p><p className="text-sm text-slate-500">{j.customer_contact.account_number}</p><a href={`tel:+${j.customer_contact.phone}`} className="link mt-2 flex items-center gap-1 text-sm"><Phone className="h-4 w-4" />{j.customer_contact.phone}</a></Card>}
          {j.site && <Card title="Site"><p className="text-sm">{j.site.address}</p><p className="text-sm text-slate-500">{[j.site.estate, j.site.town, j.site.landmark].filter(Boolean).join(" · ")}</p>
            {j.site.latitude && <a className="link mt-2 flex items-center gap-1 text-sm" target="_blank" href={`https://www.google.com/maps/dir/?api=1&destination=${j.site.latitude},${j.site.longitude}`}><MapPin className="h-4 w-4" />Navigate</a>}</Card>}
          {!j.customer_contact && (j.contact_name || j.contact_phone) && <Card title="Customer"><p className="font-medium">{j.contact_name || "—"}</p>{j.contact_phone && <a href={`tel:${j.contact_phone}`} className="link mt-2 flex items-center gap-1 text-sm"><Phone className="h-4 w-4" />{j.contact_phone}</a>}</Card>}
          <FieldDetails j={j} id={id} reload={reload} />
          <Card title="Job description"><p className="whitespace-pre-line text-sm">{j.description || "—"}</p></Card>
          <Card title={<span className="flex items-center gap-2"><Bot className="h-5 w-5 text-electric-500" />AI technician assistant</span>}>
            <form className="flex gap-2" onSubmit={async (e) => { e.preventDefault(); setAi(await post(`/support/work-orders/${id}/ai_help/`, { question: q })); }}><Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. PPPoE won't authenticate" aria-label="Question" /><Button type="submit">Ask</Button></form>
            {ai && <div className="mt-3 space-y-3 text-sm">
              {ai.answer && <p className="whitespace-pre-line">{ai.answer}</p>}
              <div><p className="font-semibold">Recommended sequence</p><ol className="list-decimal pl-5">{ai.recommended_sequence.map((s: string) => <li key={s}>{s}</li>)}</ol></div>
              {ai.knowledge.length > 0 && <div><p className="font-semibold">Documentation</p>{ai.knowledge.map((k: any) => <p key={k.document_id} className="mt-1"><b>{k.title}</b> — {k.excerpt.slice(0, 160)}…</p>)}</div>}
              {ai.previous_jobs_at_site.length > 0 && <div><p className="font-semibold">Previous jobs here</p>{ai.previous_jobs_at_site.map((p: any) => <p key={p.number}>{p.number}: {p.completion_report?.slice(0, 100)}</p>)}</div>}
              <p className="text-xs text-slate-500">Report template: {ai.documentation_template}</p>
            </div>}
          </Card>
        </div>
      </div>
    </div>
  );
}

function FieldDetails({ j, id, reload }: { j: any; id: any; reload: () => void }) {
  const [m, setM] = useState<string>(String(j.cable_meters || ""));
  const [onu, setOnu] = useState<string>(j.onu_serial || "");
  const closed = ["completed", "cancelled"].includes(j.status);
  return (
    <Card title="Installation details">
      {j.area && <p className="mb-2 flex items-center gap-1 text-sm"><MapPin className="h-4 w-4" />{j.area}</p>}
      <div className="grid grid-cols-2 gap-2">
        <Field label="Cable used (m)"><Input type="number" min={0} value={m} onChange={(e) => setM(e.target.value)} disabled={closed} /></Field>
        <Field label="ONU serial"><Input value={onu} onChange={(e) => setOnu(e.target.value)} disabled={closed} /></Field>
      </div>
      {!closed && <Button className="mt-2" size="sm" variant="outline" onClick={async () => { await patch(`/support/work-orders/${id}/`, { cable_meters: Number(m) || 0, onu_serial: onu }); reload(); }}>Save details</Button>}
    </Card>
  );
}
