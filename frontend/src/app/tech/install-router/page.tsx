"use client";
import { CheckCircle2, Router as RouterIcon } from "lucide-react";
import { useState } from "react";
import { Alert, Button, Card, Field, Input, PageHeader, useToast } from "@/components/ui";
import { post } from "@/lib/api";

export default function Page() {
  const toast = useToast();
  const [serial, setSerial] = useState("");
  const [acct, setAcct] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<any>(null);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try { setDone(await post("/network/customer-routers/install/", { serial_number: serial, account_number: acct })); }
    catch (x: any) { toast(x.message, "error"); }
    setBusy(false);
  };
  return (
    <div className="mx-auto max-w-xl space-y-6">
      <PageHeader title="Install a router" subtitle="Connect a registered router to the customer on your job. It sets itself up — you never type internet passwords." />
      {done ? (
        <Card>
          <div className="flex items-start gap-3">
            <CheckCircle2 className={`mt-0.5 h-6 w-6 ${done.paid ? "text-emerald-500" : "text-amber-500"}`} />
            <div>
              <p className="font-semibold">Router {done.serial_number} → {done.customer}</p>
              <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">{done.message}</p>
              {!done.has_setup_key && <Alert tone="warning" className="mt-3">This router has no setup script loaded. Ask the store to issue a setup key and paste it into the router.</Alert>}
              <Button className="mt-4" variant="outline" onClick={() => { setDone(null); setSerial(""); setAcct(""); }}>Install another</Button>
            </div>
          </div>
        </Card>
      ) : (
        <Card>
          <form onSubmit={submit} className="space-y-4">
            <Field label="Router serial number" hint="On the label under the router"><Input required value={serial} onChange={(e) => setSerial(e.target.value)} autoComplete="off" /></Field>
            <Field label="Customer account number" hint="From the job card"><Input required value={acct} placeholder="NP26…" onChange={(e) => setAcct(e.target.value)} /></Field>
            <Button type="submit" loading={busy}><RouterIcon className="h-4 w-4" />Connect router to customer</Button>
            <p className="text-xs text-slate-500">Only works for a customer on one of your open jobs. The router gets its settings only after the customer has paid.</p>
          </form>
        </Card>
      )}
    </div>
  );
}
