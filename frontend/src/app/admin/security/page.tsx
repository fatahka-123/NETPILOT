"use client";
import { useState } from "react";
import Link from "next/link";
import { AlertTriangle, Ban, BadgeDollarSign, Database, KeyRound, Settings2, ShieldAlert, ShieldCheck } from "lucide-react";
import { Alert, Badge, Button, Card, Empty, Input, Loading, PageHeader, Select, Stat, useToast } from "@/components/ui";
import { post, results } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const SEV: Record<string, { tone: string; label: string }> = {
  critical: { tone: "red", label: "Act now" }, warning: { tone: "amber", label: "Review" }, info: { tone: "slate", label: "For information" },
};
const KIND_ICON: Record<string, any> = { money: BadgeDollarSign, access: KeyRound, settings: Settings2, attack: ShieldAlert, data: Database };

function Row({ a, onDone }: { a: any; onDone: () => void }) {
  const toast = useToast();
  const [note, setNote] = useState("");
  const [open, setOpen] = useState(false);
  const Icon = KIND_ICON[a.kind] ?? ShieldAlert;
  const ack = async () => {
    try { await post(`/core/security-alerts/${a.id}/acknowledge/`, { note }); toast("Marked as reviewed"); onDone(); }
    catch (e: any) { toast(e.message, "error"); }
  };
  return (
    <li className={`rounded-xl border p-4 ${a.acknowledged_at ? "border-slate-200 opacity-70 dark:border-white/10" : a.severity === "critical" ? "border-red-300 bg-red-50/50 dark:border-red-900 dark:bg-red-950/20" : "border-slate-200 dark:border-white/10"}`}>
      <div className="flex flex-wrap items-start gap-3">
        <Icon className={`mt-0.5 h-5 w-5 shrink-0 ${a.severity === "critical" ? "text-red-600" : a.severity === "warning" ? "text-amber-600" : "text-slate-500"}`} />
        <div className="min-w-0 flex-1">
          <p className="flex flex-wrap items-center gap-2 font-semibold">{a.title}
            <Badge tone={SEV[a.severity]?.tone}>{SEV[a.severity]?.label}</Badge><Badge tone="slate">{a.kind_label}</Badge>
            {a.count > 1 && <Badge tone="violet">×{a.count}</Badge>}</p>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">{a.detail}</p>
          <p className="mt-1 text-xs text-slate-500">{dt(a.last_seen_at)}{a.actor_label && ` · by ${a.actor_label}`}{a.ip_address && ` · from ${a.ip_address}`}
            {a.audit && <> · <Link className="link" href={`/admin/audit?id=${a.audit}`}>audit entry</Link></>}</p>
          {a.acknowledged_at && <p className="mt-1 text-xs text-emerald-700 dark:text-emerald-400">Reviewed by {a.acknowledged_by_name} · {dt(a.acknowledged_at)}{a.note && ` — “${a.note}”`}</p>}
        </div>
        {!a.acknowledged_at && (open ? (
          <div className="flex w-full gap-2 sm:w-auto" data-no-edit-pause>
            <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="What did you check? (optional)" />
            <Button size="sm" onClick={ack}>Done</Button>
          </div>) : <Button size="sm" variant="outline" onClick={() => setOpen(true)}>Mark reviewed</Button>)}
      </div>
    </li>
  );
}

/** Addresses NetPilot's own firewall is blocking (probing for weak spots, repeated failed sign-ins, request floods). */
function BlockedAddresses() {
  const { user } = useAuth();
  const toast = useToast();
  const [show, setShow] = useState("active");
  const [ip, setIp] = useState("");
  const [reason, setReason] = useState("");
  const list = useApi<any>(`/core/firewall/?state=${show}`, [show]);
  const owner = ["isp_owner", "super_admin"].includes(user?.role || "");
  const rows = results<any>(list.data);
  const lift = async (id: number) => {
    try { await post(`/core/firewall/${id}/lift/`, {}); toast("Unblocked"); list.reload(); } catch (e: any) { toast(e.message, "error"); }
  };
  const block = async (e: React.FormEvent) => {
    e.preventDefault();
    try { await post("/core/firewall/", { ip_address: ip.trim(), reason: reason.trim() || "Blocked by the owner", days: 30 }); toast("Blocked for 30 days"); setIp(""); setReason(""); list.reload(); }
    catch (x: any) { toast(x?.data?.detail || x?.data?.ip_address?.[0] || x.message, "error"); }
  };
  return (
    <Card title={<span className="flex items-center gap-2"><Ban className="h-5 w-5 text-red-500" />Blocked addresses</span>}
      subtitle="NetPilot's firewall blocks an address for a while when it probes for weak spots, keeps failing to sign in or floods requests: 1 hour, then longer if it comes back. Signed-in customers and staff, M-Pesa, routers and the hotspot page are never blocked."
      action={<Select value={show} onChange={(e) => setShow(e.target.value)} options={[{ value: "active", label: "Blocked now" }, { value: "", label: "History" }]} />}>
      <div data-testid="blocked-addresses">
        {list.loading && !list.data ? <Loading /> : rows.length === 0
          ? <Empty title={show === "active" ? "Nobody is blocked right now" : "No blocks yet"} icon={ShieldCheck}>Attackers that get blocked appear here, and you get a phone alert.</Empty>
          : <ul className="divide-y divide-slate-100 dark:divide-white/10">{rows.map((b) => (
            <li key={b.id} className="flex flex-wrap items-center gap-3 py-3 text-sm">
              <code className="rounded bg-slate-100 px-2 py-0.5 font-mono dark:bg-white/10">{b.ip_address}</code>
              <span className="min-w-0 flex-1 text-slate-600 dark:text-slate-300">{b.reason}<span className="block text-xs text-slate-500">
                {b.automatic ? "Automatic" : `By ${b.by}`} · {dt(b.created_at)} · {b.active ? `until ${dt(b.expires_at)}` : b.lifted_at ? `unblocked ${dt(b.lifted_at)}` : "ended"}</span></span>
              {b.active ? <Badge tone="red">Blocked</Badge> : <Badge tone="slate">Ended</Badge>}
              {owner && b.active && <Button size="sm" variant="outline" onClick={() => lift(b.id)}>Unblock</Button>}
            </li>))}</ul>}
        {owner && <form onSubmit={block} className="mt-4 flex flex-wrap items-end gap-2 border-t border-slate-100 pt-4 dark:border-white/10">
          <Input value={ip} onChange={(e) => setIp(e.target.value)} placeholder="Address to block, e.g. 45.9.9.9" required className="w-56" data-testid="block-ip" />
          <Input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why (optional)" className="min-w-[12rem] flex-1" />
          <Button type="submit" variant="outline">Block for 30 days</Button>
        </form>}
      </div>
    </Card>
  );
}

export default function SecurityCentre() {
  const { can } = useAuth();
  const toast = useToast();
  const [state, setState] = useState("open");
  const [severity, setSeverity] = useState("");
  const [kind, setKind] = useState("");
  const qs = new URLSearchParams({ state, ...(severity ? { severity } : {}), ...(kind ? { kind } : {}) }).toString();
  const list = useApi<any>(`/core/security-alerts/?${qs}`, [qs]);
  const sum = useApi<any>("/core/security-alerts/summary/");
  if (!can("audit.view")) return <Alert tone="warning">You don't have access to security alerts.</Alert>;
  const rows = results<any>(list.data);
  const reload = () => { list.reload(); sum.reload(); };
  const s = sum.data;
  return (
    <div className="space-y-6">
      <PageHeader title="Security & fraud" subtitle="Everything risky that happens in NetPilot — money moved by hand, free service, staff access changes, payment settings and attacks. Serious alerts are also sent to you by notification and email." />
      {s && <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat icon={AlertTriangle} label="Act now" value={s.open_critical} tone={s.open_critical ? "red" : "green"} hint="Critical, not yet reviewed" />
        <Stat icon={ShieldAlert} label="To review" value={s.open_warning} tone={s.open_warning ? "amber" : "green"} />
        <Stat icon={ShieldCheck} label="For information" value={s.open_info} />
        <Stat icon={ShieldAlert} label="Last 24 hours" value={s.last_24h} hint="All alerts, reviewed or not" />
      </div>}
      <Card title="Alerts" action={<div className="flex flex-wrap gap-2" data-no-edit-pause>
        <Select value={state} onChange={(e) => setState(e.target.value)} options={[{ value: "open", label: "Not reviewed" }, { value: "done", label: "Reviewed" }, { value: "", label: "All" }]} />
        <Select value={severity} onChange={(e) => setSeverity(e.target.value)} placeholder="Any severity" options={[{ value: "critical", label: "Act now" }, { value: "warning", label: "Review" }, { value: "info", label: "For information" }]} />
        <Select value={kind} onChange={(e) => setKind(e.target.value)} placeholder="Any type" options={[{ value: "money", label: "Money & free service" }, { value: "access", label: "Staff access" }, { value: "settings", label: "Payment settings" }, { value: "attack", label: "Possible attack" }, { value: "data", label: "Customer data" }]} />
        {state === "open" && s && s.open_info > 0 && <Button size="sm" variant="ghost" onClick={async () => { const r = await post("/core/security-alerts/acknowledge_all/", { severity: "info" }); toast(`${r.acknowledged} marked reviewed`); reload(); }}>Mark all “for information” reviewed</Button>}
      </div>}>
        {list.loading && !list.data ? <Loading /> : rows.length === 0
          ? <Empty title={state === "open" ? "Nothing to review" : "No alerts"} icon={ShieldCheck}>New alerts appear here as soon as something risky happens.</Empty>
          : <ul className="space-y-3">{rows.map((a) => <Row key={a.id} a={a} onDone={reload} />)}</ul>}
      </Card>
      <BlockedAddresses />
      <Card title="What raises an alert">
        <ul className="grid gap-2 text-sm text-slate-600 sm:grid-cols-2 dark:text-slate-300">
          <li>• Service activated without payment, cash/bank payments recorded by hand, account credit given</li>
          <li>• Wi-Fi voucher batches, refunds, voided invoices, partner payouts</li>
          <li>• M-Pesa switched to demo/off, or Paybill/keys changed (where money goes)</li>
          <li>• Staff created, role or password changed, permissions changed, blocked takeover attempts</li>
          <li>• Fake payment confirmations, payments that didn't match, blocked free-payment attempts</li>
          <li>• Accounts locked after wrong passwords, router passwords viewed, customer list downloads</li>
        </ul>
      </Card>
    </div>
  );
}
