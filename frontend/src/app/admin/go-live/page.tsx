"use client";
import { useState } from "react";
import { CheckCircle2, CircleAlert, CircleX } from "lucide-react";
import { Alert, Button, Card, ErrorState, Loading, PageHeader } from "@/components/ui";
import { useApi } from "@/lib/hooks";
import { post } from "@/lib/api";

/** Owner-only: what still needs doing before real customers, and the switch to live. */
export default function GoLivePage() {
  const { data, error, loading, reload } = useApi<any>("/core/go-live/");
  const sum = useApi<any>("/core/security-alerts/summary/");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  if (error && !loading) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  const report = sum.data?.last_report;

  async function goLive() {
    setBusy(true); setMsg(null);
    try { await post("/core/go-live/", { confirm }); setMsg("NetPilot is now live."); reload(); }
    catch (e: any) { setMsg(e?.message || "Couldn't switch to live."); }
    finally { setBusy(false); }
  }

  return (
    <div className="space-y-6">
      <PageHeader title="Go live" subtitle="Everything that must be true before real customers pay and connect." />
      {data.live
        ? <Alert tone="success">NetPilot is <b>live</b>. Simulated payments are refused and the demo accounts are switched off.</Alert>
        : <Alert tone="warning">NetPilot is in <b>demo mode</b>. Anyone can complete a simulated payment and the demo accounts (public passwords) can sign in.</Alert>}
      <Card>
        <ul className="divide-y divide-slate-100 dark:divide-slate-800">
          {data.items.map((i: any) => (
            <li key={i.key} className="flex gap-3 py-3">
              {i.ok ? <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600" /> : i.blocking ? <CircleX className="mt-0.5 h-5 w-5 shrink-0 text-red-600" /> : <CircleAlert className="mt-0.5 h-5 w-5 shrink-0 text-amber-500" />}
              <div><p className="font-medium">{i.label}{i.blocking && " (must fix)"}</p><p className="text-sm text-slate-500">{i.detail}</p></div>
            </li>
          ))}
        </ul>
      </Card>
      {!data.live && (
        <Card>
          <p className="text-sm text-slate-600 dark:text-slate-300">Switching to live can't be undone from here. It refuses simulated payments and switches off every demo account.
            For extra safety also set <code>NETPILOT_LIVE=true</code> in Render, so it stays live even if the database is replaced.</p>
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <input value={confirm} onChange={(e) => setConfirm(e.target.value)} placeholder='Type GO LIVE' className="rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900" />
            <Button onClick={goLive} disabled={busy || !data.can_go_live || confirm.toUpperCase() !== "GO LIVE"}>Switch to live</Button>
          </div>
          {!data.can_go_live && <p className="mt-2 text-sm text-red-600">Fix the items marked “must fix” first.</p>}
          {msg && <p className="mt-2 text-sm">{msg}</p>}
        </Card>
      )}
      {report && (
        <Card>
          <h3 className="font-semibold">Latest daily report ({report.date})</h3>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-600 dark:text-slate-300">{report.lines.map((l: string) => <li key={l}>{l}</li>)}</ul>
        </Card>
      )}
    </div>
  );
}
