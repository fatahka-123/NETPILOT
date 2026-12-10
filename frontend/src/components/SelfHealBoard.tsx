"use client";
/**
 * The network fixing itself: what NetPilot restarted, who it told, which jobs it raised — and the on/off switch.
 * It only ever acts for customers whose plan is paid and running, and never switches anyone's internet on.
 */
import { CheckCircle2, Clock, ShieldCheck, Wrench } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { Alert, Badge, Button, Card, ErrorState, Loading, Modal, PageHeader, Select, Stat, Table, useToast } from "./ui";

const TONE: Record<string, any> = { working: "amber", fixed: "green", escalated: "red", resolved: "blue", stopped: "slate" };

export default function SelfHealBoard() {
  const toast = useToast();
  const { can } = useAuth();
  const manage = can("network.manage");
  const [state, setState] = useState("");
  const data = useApi<any>(`/network/self-heal/${state ? `?state=${state}` : ""}`);
  const [open, setOpen] = useState<any>(null);
  const [busy, setBusy] = useState(false);

  if (data.loading && !data.data) return <Loading />;
  if (data.error) return <ErrorState error={data.error} retry={data.reload} />;
  const d = data.data;
  const save = async (body: any) => {
    setBusy(true);
    try { await post("/network/self-heal/", body); data.reload(); toast("Saved", "success"); }
    catch (e: any) { toast(e?.message || "Couldn't save", "error"); }
    setBusy(false);
  };

  return (
    <div className="space-y-6">
      <PageHeader title="Self-healing network" subtitle="NetPilot restarts quiet customer routers and access points by itself, checks the result, and only calls a technician if that didn't work."
        actions={manage && <Button className="whitespace-nowrap" variant={d.enabled ? "outline" : "primary"} loading={busy} onClick={() => save({ enabled: !d.enabled })}>{d.enabled ? "Switch off" : "Switch on"}</Button>} />
      <Alert tone="info"><ShieldCheck className="mr-1 inline h-4 w-4" />Only for customers whose plan is <b>paid and running</b>. It restarts equipment and sends messages — it never switches anyone's internet on. Payment still decides who gets online.</Alert>
      {!d.enabled && <Alert tone="warning">Self-healing is switched off. Problems are still detected and alerted, but nothing is restarted automatically.</Alert>}
      <div className="grid gap-4 sm:grid-cols-4">
        <Stat label="Fixed by itself (30 days)" value={d.last_30_days.fixed} icon={CheckCircle2} />
        <Stat label="Working on now" value={d.last_30_days.working} icon={Clock} />
        <Stat label="Sent to a technician" value={d.last_30_days.escalated} icon={Wrench} />
        <Card className="flex flex-col justify-center gap-1">
          <span className="text-xs text-slate-500">Silent router → technician job after</span>
          {manage ? <Select aria-label="Technician job after" value={String(d.job_after_minutes)} onChange={(e) => save({ job_after_minutes: Number(e.target.value) })}
            options={[30, 60, 120, 240, 480].map((m) => ({ value: String(m), label: m < 60 ? `${m} minutes` : `${m / 60} hour${m > 60 ? "s" : ""}` }))} />
            : <b>{d.job_after_minutes} minutes</b>}
        </Card>
      </div>
      <Card title="What it did" action={<div className="w-56"><Select aria-label="Filter" value={state} onChange={(e) => setState(e.target.value)}
        options={[{ value: "", label: "Everything" }, { value: "working", label: "Working on it" }, { value: "fixed", label: "Fixed by itself" },
          { value: "escalated", label: "Technician job raised" }, { value: "resolved", label: "Back after a job" }, { value: "stopped", label: "Stopped" }]} /></div>}>
        <Table rows={d.results} onRowClick={setOpen} empty="Nothing needed fixing yet. When a paying customer's router or an access point goes quiet, you'll see every step here."
          columns={[
            { key: "created_at", label: "Started", render: (r: any) => dt(r.created_at) },
            { key: "kind_label", label: "Problem" },
            { key: "target", label: "Equipment", render: (r: any) => <div><div>{r.target}</div>{r.who && <div className="text-xs text-slate-500">{r.who}</div>}</div> },
            { key: "steps", label: "Steps taken", render: (r: any) => r.steps.length ? r.steps[r.steps.length - 1].action : "Watching" },
            { key: "state", label: "Result", render: (r: any) => <Badge tone={TONE[r.state]}>{r.state_label}</Badge> },
            { key: "work_order", label: "Job", render: (r: any) => r.work_order || "—" },
          ]} />
      </Card>
      {open && <Modal open title={`${open.kind_label} — ${open.target}`} onClose={() => setOpen(null)}>
        <div className="space-y-3 text-sm">
          {open.who && <p className="text-slate-500">{open.who}</p>}
          <ol className="space-y-2 border-l border-slate-200 pl-4 dark:border-white/10">
            <li><b>{dt(open.created_at)}</b> — problem noticed</li>
            {open.steps.map((s: any, i: number) => <li key={i}><b>{dt(s.at)}</b> — {s.action}{s.result ? <span className="text-slate-500"> ({s.result})</span> : null}</li>)}
            {open.ended_at && <li><b>{dt(open.ended_at)}</b> — {open.outcome || open.state_label}</li>}
          </ol>
          {open.customers_notified > 0 && <p>{open.customers_notified} paying customer(s) were told about it{open.state === "fixed" || open.state === "resolved" ? " and told when it was fixed" : ""}.</p>}
          {open.work_order_id && <p><Link className="link" href="/support-desk/work-orders">Job {open.work_order} in Work orders</Link></p>}
        </div>
      </Modal>}
    </div>
  );
}
