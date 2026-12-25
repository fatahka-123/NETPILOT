"use client";
import { ask } from "@/components/Dialogs";
/** Staff & roles (add staff, role chips, team list) and the Tickets section (field tickets & installations,
 *  support tickets with Speedwave's categories). */
import { useEffect, useState } from "react";
import { KeyRound, Lock, UserCheck, UserX } from "lucide-react";
import { confirmAction } from "@/components/Dialogs";
import { TicketPanel } from "@/components/support/TicketPanel";
import { Badge, Button, Card, ErrorState, Field, Input, Loading, Modal, PageHeader, Select, Stat, Table, Textarea, useToast } from "@/components/ui";
import { patch, post, results } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";

/* =============================================================== Staff & roles */
export function StaffRoles() {
  const { can, user } = useAuth();
  const toast = useToast();
  const cat = useApi<any[]>("/accounts/users/role-catalog/");
  const team = useApi<any>("/accounts/users/?staff=1&page_size=200&ordering=first_name");
  const empty = { first_name: "", last_name: "", email: "", phone: "", password: "", role: "" };
  const [form, setForm] = useState<any>(empty);
  const [busy, setBusy] = useState(false);
  const [pwFor, setPwFor] = useState<any>(null);
  const [pw, setPw] = useState("");
  const manage = can("staff.manage");
  const assignable = (cat.data || []).filter((r) => r.assignable);
  const roleLabel = (c: string) => (cat.data || []).find((r) => r.code === c)?.label || c;
  if (cat.error) return <ErrorState error={cat.error} retry={cat.reload} />;
  if (!cat.data) return <Loading />;
  const chosen = (cat.data || []).find((r) => r.code === form.role);

  const add = async (e: React.FormEvent) => {
    e.preventDefault();
    if (form.password.length < 8) return toast("Password must be at least 8 characters", "error");
    setBusy(true);
    try {
      const [first, ...rest] = form.full_name.trim().split(/\s+/);
      await post("/accounts/users/", { first_name: first, last_name: rest.join(" "), email: form.email, phone: form.phone || "", password: form.password, role: form.role, is_active: true });
      toast(`${form.full_name} added as ${roleLabel(form.role)}`, "success");
      setForm(empty); team.reload(); cat.reload();
    } catch (err: any) { toast(err.message, "error"); }
    setBusy(false);
  };
  const changeRole = async (u: any, role: string) => {
    if (!(await confirmAction(`Change ${u.full_name || u.email} to ${roleLabel(role)}?`))) return;
    try { await patch(`/accounts/users/${u.id}/`, { role }); toast("Role changed", "success"); team.reload(); cat.reload(); } catch (e: any) { toast(e.message, "error"); }
  };
  const resetPw = (u: any) => { setPwFor(u); setPw(""); };
  const savePw = async (e: React.FormEvent) => {
    e.preventDefault();
    if (pw.length < 8) return toast("Password must be at least 8 characters", "error");
    try { await patch(`/accounts/users/${pwFor.id}/`, { password: pw }); toast("Password changed. Share it with them privately.", "success"); setPwFor(null); } catch (err: any) { toast(err.message, "error"); }
  };
  const suspend = async (u: any) => {
    const on = !u.is_active;
    if (!(await confirmAction(on ? `Allow ${u.full_name || u.email} to sign in again?` : `Suspend ${u.full_name || u.email}? They won't be able to sign in.`, { danger: !on }))) return;
    try { await patch(`/accounts/users/${u.id}/`, { is_active: on }); toast(on ? "Account re-activated" : "Account suspended", "success"); team.reload(); } catch (e: any) { toast(e.message, "error"); }
  };
  const members = results(team.data);
  return (
    <div className="space-y-6">
      <PageHeader title="Staff & roles" subtitle="Add team members and give each one only the areas they need. Payouts and owner controls stay with the owner." />
      <Card title="Roles and what each can open">
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3" data-testid="role-cards">{cat.data.map((r) => (
          <div key={r.code} className="rounded-xl border border-slate-200 p-4 dark:border-white/10">
            <div className="flex items-center justify-between"><p className="font-semibold">{r.label}</p>
              {r.protected ? <Badge tone="amber"><Lock className="mr-1 inline h-3 w-3" />Protected</Badge> : <Badge>{r.members} member{r.members === 1 ? "" : "s"}</Badge>}</div>
            <div className="mt-2 flex flex-wrap gap-1">{r.areas.map((a: string) => <span key={a} className="rounded-full bg-slate-100 px-2 py-0.5 text-xs dark:bg-white/10">{a}</span>)}</div>
          </div>))}</div>
      </Card>
      {manage && (
        <Card title="Add staff" subtitle="They sign in at the normal login page with the email and password you set here.">
          <form className="grid gap-3 md:grid-cols-2" onSubmit={add} data-testid="add-staff">
            <Field label="Full name"><Input required value={form.full_name || ""} onChange={(e) => setForm({ ...form, full_name: e.target.value })} placeholder="Jane Wanjiku" /></Field>
            <Field label="Work email"><Input required type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} placeholder="jane@yourcompany.co.ke" /></Field>
            <Field label="Phone (optional)"><Input value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} placeholder="07XX XXX XXX" /></Field>
            <Field label="Initial password" hint="At least 8 characters"><Input required type="password" autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /></Field>
            <Field label="Role" className="md:col-span-2"><Select required value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })} placeholder="Pick a role" options={assignable.map((r) => ({ value: r.code, label: r.label }))} /></Field>
            {chosen && <div className="flex flex-wrap gap-1 md:col-span-2"><span className="text-xs text-slate-500">Can open:</span>{chosen.areas.map((a: string) => <span key={a} className="rounded-full bg-electric-50 px-2 py-0.5 text-xs text-electric-700 dark:bg-electric-500/10">{a}</span>)}</div>}
            <div className="md:col-span-2"><Button type="submit" loading={busy}>Add staff member</Button></div>
          </form>
        </Card>)}
      <Card title="Team members" subtitle={`${members.length} staff account${members.length === 1 ? "" : "s"}`}>
        {team.error ? <ErrorState error={team.error} retry={team.reload} /> : !team.data ? <Loading /> : (
          <Table rows={members} noDetails empty="No staff yet." columns={[
            { key: "full_name", label: "Name", render: (u: any) => <span>{u.full_name || `${u.first_name} ${u.last_name}`}{u.id === user?.id && <Badge tone="blue" >you</Badge>}</span> },
            { key: "email", label: "Email" }, { key: "phone", label: "Phone" },
            { key: "role", label: "Role", render: (u: any) => {
              const prot = (cat.data || []).find((r) => r.code === u.role)?.protected;
              if (!manage || prot || u.id === user?.id) return <Badge>{roleLabel(u.role)}</Badge>;
              return <div className="w-44"><Select aria-label={`Role for ${u.email}`} value={u.role} onChange={(e) => changeRole(u, e.target.value)} options={[...assignable.map((r) => ({ value: r.code, label: r.label })), ...(assignable.some((r) => r.code === u.role) ? [] : [{ value: u.role, label: roleLabel(u.role) }])]} /></div>;
            } },
            { key: "is_active", label: "Status", render: (u: any) => <Badge tone={u.is_active ? "green" : "red"}>{u.is_active ? "Active" : "Suspended"}</Badge> },
            { key: "last_login", label: "Last sign-in", render: (u: any) => dt(u.last_login) },
            { key: "actions", label: "", render: (u: any) => manage && u.id !== user?.id && !(cat.data || []).find((r) => r.code === u.role)?.protected ? (
              <div className="flex gap-1">
                <Button size="sm" variant="outline" onClick={() => resetPw(u)}><KeyRound className="h-3.5 w-3.5" />Password</Button>
                <Button size="sm" variant="outline" onClick={() => suspend(u)}>{u.is_active ? <><UserX className="h-3.5 w-3.5" />Suspend</> : <><UserCheck className="h-3.5 w-3.5" />Activate</>}</Button>
              </div>) : null },
          ]} />)}
      </Card>
      <Modal open={!!pwFor} onClose={() => setPwFor(null)} title={pwFor ? `New password for ${pwFor.full_name || pwFor.email}` : ""}>
        <form className="space-y-3" onSubmit={savePw}>
          <Field label="New password" hint="At least 8 characters"><Input required type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} /></Field>
          <Button type="submit">Save password</Button>
        </form>
      </Modal>
    </div>
  );
}

/* =============================================================== Field tickets & installations */
const FIELD_TYPES = [{ value: "installation", label: "Installation" }, { value: "fault", label: "Fault / outage" }, { value: "billing", label: "Billing visit" }, { value: "upgrade", label: "Upgrade" },
  { value: "repair", label: "Repair" }, { value: "relocation", label: "Relocation" }, { value: "site_survey", label: "Site survey" }];
const PRIORITIES = [{ value: "low", label: "Low" }, { value: "medium", label: "Medium" }, { value: "high", label: "High" }, { value: "urgent", label: "Urgent" }];
const FILTERS: [string, string, string][] = [["all", "All", ""], ["open", "Open", "open,scheduled"], ["progress", "In progress", "en_route,on_site,awaiting_parts"], ["resolved", "Resolved", "completed"]];

export function FieldTickets() {
  const { can } = useAuth();
  const toast = useToast();
  const manage = can("fieldops.manage");
  const [filter, setFilter] = useState("all");
  const [view, setView] = useState<any>(null);
  const sum = useApi<any>("/support/work-orders/field-summary/");
  const st = FILTERS.find((f) => f[0] === filter)![2];
  const list = useApi<any>(`/support/work-orders/?ordering=-created_at&page_size=100`, []);
  const techs = useApi<any[]>(manage ? "/support/work-orders/technicians/" : null);
  const empty = { work_type: "installation", priority: "medium", contact_name: "", contact_phone: "", technician: "", area: "", cable_meters: "", onu_serial: "", notes: "" };
  const [f, setF] = useState<any>(empty);
  const [busy, setBusy] = useState(false);
  const rows = results(list.data).filter((w: any) => !st || st.split(",").includes(w.status));
  const create = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true);
    try { const w = await post("/support/work-orders/field-ticket/", { ...f, technician: f.technician || null }); toast(`Ticket ${w.number} created${w.technician ? " and sent to the technician" : ""}`, "success"); setF(empty); list.reload(); sum.reload(); }
    catch (err: any) { toast(err.message, "error"); }
    setBusy(false);
  };
  const setStatus = async (w: any, status: string) => {
    try { await patch(`/support/work-orders/${w.id}/`, { status }); toast("Updated", "success"); list.reload(); sum.reload(); setView(null); } catch (e: any) { toast(e.message, "error"); }
  };
  // Finishing goes through "complete" (report + photo + the customer's code, or a manager's reason) — never a plain edit.
  const finish = async (w: any) => {
    const report = await ask("What was done? (completion report)", { multiline: true, okLabel: "Next" });
    if (!report?.trim()) return;
    const reason = await ask("You're closing this from the office, without the customer's code. Why? (saved on the job)", { okLabel: "Mark resolved" });
    if (reason === null) return;
    try { await post(`/support/work-orders/${w.id}/complete/`, { report, override_reason: reason, force: true }); toast("Job closed", "success"); list.reload(); sum.reload(); setView(null); }
    catch (e: any) { toast(e.message, "error"); }
  };
  const s = sum.data || {};
  return (
    <div className="space-y-6">
      <PageHeader title="Field tickets & installations" subtitle="Log installations and faults, assign a technician, track cable used and ONU serials." />
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4" data-testid="field-counters">
        <Stat label="Open" value={s.open ?? "—"} tone="amber" /><Stat label="In progress" value={s.in_progress ?? "—"} tone="blue" />
        <Stat label="Resolved" value={s.resolved ?? "—"} tone="green" /><Stat label="Installations" value={s.installations ?? "—"} tone="slate" />
      </div>
      {manage && (
        <Card title="New field ticket">
          <form className="grid gap-3 md:grid-cols-3" onSubmit={create} data-testid="field-form">
            <Field label="Type"><Select value={f.work_type} onChange={(e) => setF({ ...f, work_type: e.target.value })} options={FIELD_TYPES} /></Field>
            <Field label="Priority"><Select value={f.priority} onChange={(e) => setF({ ...f, priority: e.target.value })} options={PRIORITIES} /></Field>
            <Field label="Assigned technician"><Select value={f.technician} onChange={(e) => setF({ ...f, technician: e.target.value })} placeholder="Unassigned" options={(techs.data || []).map((t) => ({ value: String(t.id), label: t.label }))} /></Field>
            <Field label="Customer name"><Input value={f.contact_name} onChange={(e) => setF({ ...f, contact_name: e.target.value })} /></Field>
            <Field label="Customer phone" hint="If they're already a customer, we link the ticket to their account"><Input value={f.contact_phone} onChange={(e) => setF({ ...f, contact_phone: e.target.value })} placeholder="07XX XXX XXX" /></Field>
            <Field label="Estate / location"><Input value={f.area} onChange={(e) => setF({ ...f, area: e.target.value })} /></Field>
            <Field label="Cable (metres)"><Input type="number" min={0} value={f.cable_meters} onChange={(e) => setF({ ...f, cable_meters: e.target.value })} /></Field>
            <Field label="ONU serial (optional)"><Input value={f.onu_serial} onChange={(e) => setF({ ...f, onu_serial: e.target.value })} /></Field>
            <div />
            <Field label="Issue / installation notes" className="md:col-span-3"><Textarea value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} /></Field>
            <div className="md:col-span-3"><Button type="submit" loading={busy}>Create ticket</Button></div>
          </form>
        </Card>)}
      <Card title="Tickets" action={<div className="flex gap-1">{FILTERS.map(([k, l]) => <Button key={k} size="sm" variant={filter === k ? "primary" : "outline"} onClick={() => setFilter(k)}>{l}</Button>)}</div>}>
        {list.error ? <ErrorState error={list.error} retry={list.reload} /> : !list.data ? <Loading /> : (
          <Table rows={rows} noDetails onRowClick={setView} empty="No tickets here." columns={[
            { key: "number", label: "Ticket" }, { key: "work_type", label: "Type", render: (w: any) => FIELD_TYPES.find((t) => t.value === w.work_type)?.label || w.work_type.replace(/_/g, " ") },
            { key: "contact_name", label: "Customer", render: (w: any) => w.contact_name || w.customer_contact?.name || "—" },
            { key: "contact_phone", label: "Phone", render: (w: any) => w.contact_phone || w.customer_contact?.phone || "—" },
            { key: "area", label: "Location", render: (w: any) => w.area || w.site?.estate || "—" },
            { key: "technician_name", label: "Technician", render: (w: any) => w.technician_name || <span className="text-slate-400">Unassigned</span> },
            { key: "priority", label: "Priority", render: (w: any) => <Badge tone={w.priority === "urgent" ? "red" : w.priority === "high" ? "amber" : "slate"}>{w.priority === "normal" ? "medium" : w.priority}</Badge> },
            { key: "status", label: "Status", render: (w: any) => <Badge tone={w.status === "completed" ? "green" : ["open", "scheduled"].includes(w.status) ? "amber" : "blue"}>{w.status.replace(/_/g, " ")}</Badge> },
            { key: "created_at", label: "Created", render: (w: any) => dt(w.created_at) }]} />)}
      </Card>
      <Modal open={!!view} onClose={() => setView(null)} title={view ? `Ticket ${view.number}` : ""} wide>{view && (
        <div className="space-y-3 text-sm">
          <dl className="grid gap-2 sm:grid-cols-3">
            {[["Type", view.work_type.replace(/_/g, " ")], ["Status", view.status.replace(/_/g, " ")], ["Technician", view.technician_name || "Unassigned"],
              ["Customer", view.contact_name || view.customer_contact?.name || "—"], ["Phone", view.contact_phone || view.customer_contact?.phone || "—"], ["Location", view.area || view.site?.estate || "—"],
              ["Cable used", `${view.cable_meters || 0} m`], ["ONU serial", view.onu_serial || "—"], ["Created", dt(view.created_at)]].map(([k, v]) => (
              <div key={k as string}><dt className="text-xs text-slate-500">{k}</dt><dd className={`font-medium ${["Type", "Status"].includes(k as string) ? "capitalize" : ""}`}>{v}</dd></div>))}
          </dl>
          {view.description && <p className="whitespace-pre-line rounded-lg bg-slate-50 p-3 dark:bg-white/5">{view.description}</p>}
          {manage && <div className="flex flex-wrap gap-2">
            {view.status !== "on_site" && view.status !== "completed" && <Button size="sm" variant="outline" onClick={() => setStatus(view, "on_site")}>Mark in progress</Button>}
            {view.status !== "completed" && view.status !== "cancelled" && <Button size="sm" onClick={() => finish(view)}>Mark resolved</Button>}
            {view.status !== "completed" && view.technician && <a className="link self-center text-sm" href={`/tech/${view.id}`}>Open the technician's job page</a>}
            {view.status === "completed" && <Button size="sm" variant="outline" onClick={() => setStatus(view, "open")}>Reopen</Button>}
          </div>}
        </div>)}</Modal>
    </div>
  );
}

/* =============================================================== Support tickets */
export const SUPPORT_CATEGORIES = [
  { value: "general", label: "General" }, { value: "billing", label: "Billing / invoices" }, { value: "router", label: "Routers / MikroTik" },
  { value: "payments", label: "Payments / M-Pesa" }, { value: "hotspot", label: "Hotspot / vouchers" }, { value: "pppoe", label: "PPPoE / Static / OLT" },
  { value: "sms", label: "SMS" }, { value: "account", label: "Account / login" }, { value: "no_internet", label: "No internet" }, { value: "slow", label: "Slow internet" },
  { value: "intermittent", label: "Keeps dropping" }, { value: "installation", label: "Installation" }, { value: "relocation", label: "Moving house" },
  { value: "complaint", label: "Complaint" }, { value: "feature", label: "Feature request" }, { value: "other", label: "Other" },
];
export const CONTACT_PREFS = [{ value: "", label: "Any way" }, { value: "call", label: "Phone call" }, { value: "whatsapp", label: "WhatsApp" }, { value: "sms", label: "SMS" }, { value: "email", label: "Email" }];
const catLabel = (c: string) => SUPPORT_CATEGORIES.find((x) => x.value === c)?.label || c;

export function SupportTickets() {
  const { can } = useAuth();
  const toast = useToast();
  const [status, setStatus] = useState("");
  const [view, setView] = useState<number | null>(null);
  // Opened from the top search (?ticket=<id>): show that ticket straight away.
  useEffect(() => { const t = Number(new URLSearchParams(window.location.search).get("ticket")); if (t) setView(t); }, []);
  const list = useApi<any>(`/support/tickets/?ordering=-created_at&page_size=100${status ? `&status=${status}` : ""}`, [status]);
  const [q, setQ] = useState("");
  const custs = useApi<any>(q.length >= 2 ? `/customers/customers/?search=${encodeURIComponent(q)}&page_size=8` : null, [q]);
  const empty = { customer: "", category: "general", priority: "normal", subject: "", description: "", contact_preference: "" };
  const [f, setF] = useState<any>(empty);
  const [busy, setBusy] = useState(false);
  const picked: any = results<any>(custs.data).find((c: any) => String(c.id) === String(f.customer));
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!f.customer) return toast("Pick the customer this ticket is for", "error");
    setBusy(true);
    try { const t = await post("/support/tickets/", { ...f, customer: Number(f.customer), channel: "phone" }); toast(`Ticket ${t.number} opened`, "success"); setF(empty); setQ(""); list.reload(); }
    catch (err: any) { toast(err.message, "error"); }
    setBusy(false);
  };
  const rows = results(list.data);
  return (
    <div className="space-y-6">
      <PageHeader title="Support tickets" subtitle="Customer problems and questions, by category, with who they are and how they'd like to be contacted." />
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Open" value={rows.filter((t: any) => ["open", "assigned"].includes(t.status)).length} tone="amber" />
        <Stat label="In progress" value={rows.filter((t: any) => ["in_progress", "waiting_customer", "escalated"].includes(t.status)).length} tone="blue" />
        <Stat label="Resolved" value={rows.filter((t: any) => ["resolved", "closed"].includes(t.status)).length} tone="green" />
        <Stat label="Urgent" value={rows.filter((t: any) => t.priority === "urgent" && !["resolved", "closed"].includes(t.status)).length} tone="red" />
      </div>
      {can("support.manage") && (
        <Card title="Open a ticket for a customer" subtitle="Their account number, phone and email are attached automatically.">
          <form className="grid gap-3 md:grid-cols-2" onSubmit={submit} data-testid="support-form">
            <Field label="Customer" className="md:col-span-2">
              <Input placeholder="Search by name, phone or account number" value={picked ? `${picked.display_name} · ${picked.account_number}` : q} onChange={(e) => { setQ(e.target.value); setF({ ...f, customer: "" }); }} />
              {!f.customer && q.length >= 2 && (
                <div className="mt-1 max-h-48 overflow-y-auto rounded-lg border border-slate-200 dark:border-white/10">{results(custs.data).map((c: any) => (
                  <button type="button" key={c.id} className="block w-full px-3 py-2 text-left text-sm hover:bg-slate-50 dark:hover:bg-white/5" onClick={() => setF({ ...f, customer: c.id })}>{c.display_name} · {c.account_number} {c.phone && `· ${c.phone}`}</button>))}
                  {custs.data && !results(custs.data).length && <p className="px-3 py-2 text-sm text-slate-500">No match.</p>}</div>)}
            </Field>
            {picked && <div className="rounded-lg bg-slate-50 p-3 text-xs md:col-span-2 dark:bg-white/5"><b>Attached:</b> {picked.display_name} · account {picked.account_number} {picked.phone && `· ${picked.phone}`} {picked.email && `· ${picked.email}`}</div>}
            <Field label="Category"><Select value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })} options={SUPPORT_CATEGORIES} /></Field>
            <Field label="Priority"><Select value={f.priority} onChange={(e) => setF({ ...f, priority: e.target.value })} options={[{ value: "low", label: "Low" }, { value: "normal", label: "Medium" }, { value: "high", label: "High" }, { value: "urgent", label: "Urgent" }]} /></Field>
            <Field label="Subject" className="md:col-span-2"><Input required maxLength={200} value={f.subject} onChange={(e) => setF({ ...f, subject: e.target.value })} /></Field>
            <Field label="Message" hint={`${f.description.length}/5000`} className="md:col-span-2"><Textarea required maxLength={5000} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></Field>
            <Field label="Prefer call / WhatsApp?"><Select value={f.contact_preference} onChange={(e) => setF({ ...f, contact_preference: e.target.value })} options={CONTACT_PREFS} /></Field>
            <div className="flex items-end"><Button type="submit" loading={busy}>Send ticket</Button></div>
          </form>
        </Card>)}
      <Card title="Tickets" action={<div className="w-44"><Select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)} options={[{ value: "", label: "All statuses" }, "open", "assigned", "in_progress", "waiting_customer", "escalated", "resolved", "closed"]} /></div>}>
        {list.error ? <ErrorState error={list.error} retry={list.reload} /> : !list.data ? <Loading /> : (
          <Table rows={rows} noDetails onRowClick={(t: any) => setView(t.id)} empty="No tickets." columns={[
            { key: "number", label: "Ticket" }, { key: "subject", label: "Subject" }, { key: "customer_name", label: "Customer" },
            { key: "category", label: "Category", render: (t: any) => <Badge tone="blue">{catLabel(t.category)}</Badge> },
            { key: "priority", label: "Priority", render: (t: any) => <Badge tone={t.priority === "urgent" ? "red" : t.priority === "high" ? "amber" : "slate"}>{t.priority === "normal" ? "medium" : t.priority}</Badge> },
            { key: "contact_preference", label: "Contact by", render: (t: any) => CONTACT_PREFS.find((c) => c.value === (t.contact_preference || ""))?.label },
            { key: "status", label: "Status", render: (t: any) => <Badge>{t.status.replace(/_/g, " ")}</Badge> },
            { key: "created_at", label: "Opened", render: (t: any) => dt(t.created_at) }]} />)}
      </Card>
      <Modal open={!!view} onClose={() => { setView(null); list.reload(); }} title="Ticket" wide>{view && <TicketPanel id={view} close={() => { setView(null); list.reload(); }} />}</Modal>
    </div>
  );
}
