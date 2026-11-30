"use client";
import { CheckCircle2, KeyRound, Link2, PlugZap, Smartphone } from "lucide-react";
import { useEffect, useState } from "react";
import { Alert, Badge, Button, Card, ErrorState, Field, Input, Loading, Select, useToast } from "@/components/ui";
import { ApiError, api, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const SECRET_LABELS: Record<string, { label: string; hint: string }> = {
  consumer_key: { label: "Consumer key", hint: "From your app on developer.safaricom.co.ke" },
  consumer_secret: { label: "Consumer secret", hint: "From the same Daraja app" },
  passkey: { label: "Lipa na M-Pesa passkey", hint: "Safaricom emails this when your Paybill goes live on Daraja" },
  security_credential: { label: "Security credential (optional)", hint: "Only needed for M-Pesa reversals/refunds" },
};
const MODE_HELP: Record<string, string> = {
  demo: "Practice mode. No real money moves; payments are simulated.",
  sandbox: "Safaricom's test system with test credentials. No real money moves.",
  live: "Real payments to your Paybill.",
};

/** NetPilot Pay & Finance → M-Pesa settings. One place to set the Paybill; every account uses it straight away. */
export default function MpesaSettings() {
  const toast = useToast();
  const { can } = useAuth();
  const editable = can("payments.manage");
  const { data, error, reload } = useApi<any>("/payments/mpesa-settings/");
  const [form, setForm] = useState<any>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState("");

  useEffect(() => {
    if (data) setForm({ mode: data.mode, paybill_number: data.paybill_number, transaction_type: data.transaction_type,
      account_name: data.account_name, callback_base_url: data.callback_base_url, initiator_name: data.initiator_name,
      consumer_key: "", consumer_secret: "", passkey: "", security_credential: "" });
  }, [data]);

  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data || !form) return <Loading />;
  const set = (k: string, v: any) => setForm((f: any) => ({ ...f, [k]: v }));
  const isTill = form.transaction_type === "CustomerBuyGoodsOnline";

  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy("save"); setErrors({});
    try {
      await api("/payments/mpesa-settings/", { method: "PUT", json: form });
      toast("M-Pesa settings saved. Every account now uses them.");
      reload();
    } catch (x: any) {
      if (x instanceof ApiError && x.data && typeof x.data === "object") {
        const fe: Record<string, string> = {};
        for (const [k, v] of Object.entries(x.data)) fe[k] = Array.isArray(v) ? String(v[0]) : String(v);
        setErrors(fe);
      }
      toast(x.message, "error");
    }
    setBusy("");
  };
  const action = async (a: string) => {
    setBusy(a);
    try { const r = await post(`/payments/mpesa-settings/${a}/`); toast(r.message); reload(); }
    catch (x: any) { toast(x.data?.message || x.message, "error"); reload(); }
    setBusy("");
  };

  return (
    <form onSubmit={save} className="space-y-6">
      {data.storage_resets_on_restart && (
        <Alert tone="warning">This server is on Render's free plan, which erases saved data whenever it restarts or sleeps — including these settings. Connect a permanent database before going live, or ask your developer to also store them as server environment values.</Alert>
      )}
      <div className="grid gap-4 md:grid-cols-3">
        <StatusTile icon={Smartphone} label={isTill ? "Till number" : "Paybill number"} value={data.paybill_number || "Not set"} />
        <StatusTile icon={PlugZap} label="Mode" value={<Badge tone={data.mode === "live" ? "green" : data.mode === "sandbox" ? "blue" : "amber"}>{data.mode}</Badge>}
          hint={data.status === "error" ? <span className="text-red-600">{data.last_error}</span> : data.last_success_at ? `Last checked ${dt(data.last_success_at)}` : undefined} />
        <StatusTile icon={Link2} label="Paybill confirmations" value={data.c2b_registered_at ? <span className="flex items-center gap-1 text-emerald-600"><CheckCircle2 className="h-4 w-4" />Registered</span> : "Not registered yet"}
          hint={data.c2b_registered_at ? dt(data.c2b_registered_at) : "Register after saving live keys"} />
      </div>

      <Card title="Paybill" subtitle="Customers pay here. Changing it updates every customer's payment instructions immediately.">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Mode" hint={MODE_HELP[form.mode]} error={errors.mode}>
            <Select disabled={!editable} value={form.mode} onChange={(e) => set("mode", e.target.value)} options={[{ value: "demo", label: "Demo (simulated)" }, { value: "sandbox", label: "Sandbox (Safaricom test)" }, { value: "live", label: "Live (real money)" }]} />
          </Field>
          <Field label="Payment type" error={errors.transaction_type} hint={isTill ? "A Till can't take account numbers, so payments can't renew service automatically. Use a Paybill for that." : "Customers enter their NetPilot account number, and service renews automatically."}>
            <Select disabled={!editable} value={form.transaction_type} onChange={(e) => set("transaction_type", e.target.value)} options={data.transaction_types} />
          </Field>
          <Field label={isTill ? "Till number" : "Paybill (business) number"} error={errors.paybill_number} hint="5–7 digits, as registered with Safaricom">
            <Input disabled={!editable} inputMode="numeric" value={form.paybill_number} onChange={(e) => set("paybill_number", e.target.value)} placeholder="e.g. 4123456" />
          </Field>
          <Field label="Name customers see" error={errors.account_name} hint="Shown next to the number, e.g. NETPILOT LTD">
            <Input disabled={!editable} value={form.account_name} onChange={(e) => set("account_name", e.target.value)} placeholder="NetPilot" />
          </Field>
        </div>
      </Card>

      <Card title={<span className="flex items-center gap-2"><KeyRound className="h-5 w-5" />Daraja API keys</span>} subtitle="Needed for sandbox and live. Stored encrypted; leave a box empty to keep the saved value.">
        <div className="grid gap-4 sm:grid-cols-2">
          {Object.entries(SECRET_LABELS).map(([k, m]) => (
            <Field key={k} label={m.label} error={errors[k]} hint={data.secrets[k].set ? `Saved (${data.secrets[k].hint}). Type a new value to replace it.` : m.hint}>
              <Input disabled={!editable} type="password" autoComplete="off" value={form[k]} onChange={(e) => set(k, e.target.value)} placeholder={data.secrets[k].set ? "•••••••• (saved)" : ""} />
            </Field>
          ))}
          <Field label="Initiator name (optional)" error={errors.initiator_name} hint="Only needed for reversals/refunds">
            <Input disabled={!editable} value={form.initiator_name} onChange={(e) => set("initiator_name", e.target.value)} />
          </Field>
          <Field label="Your website address" error={errors.callback_base_url} hint="Safaricom sends payment confirmations here. Use your own domain once you have it.">
            <Input disabled={!editable} value={form.callback_base_url} onChange={(e) => set("callback_base_url", e.target.value)} placeholder="https://netpilot.co.ke" />
          </Field>
        </div>
        {data.mode !== "demo" && data.missing_for_live.length > 0 && <Alert tone="warning" className="mt-4">Still needed: {data.missing_for_live.map((m: string) => m.replace(/_/g, " ")).join(", ")}.</Alert>}
      </Card>

      {editable ? (
        <div className="flex flex-wrap gap-2">
          <Button type="submit" loading={busy === "save"}>Save settings</Button>
          <Button type="button" variant="outline" loading={busy === "test"} onClick={() => action("test")}>Test connection</Button>
          <Button type="button" variant="outline" loading={busy === "register-urls"} onClick={() => action("register-urls")} disabled={isTill}>Register Paybill confirmations</Button>
        </div>
      ) : <Alert tone="info">You can view these settings. Only finance managers and the owner can change them.</Alert>}

      <Card title="Going live — checklist">
        <ol className="list-decimal space-y-1 pl-5 text-sm text-slate-600 dark:text-slate-300">
          <li>Create an app on developer.safaricom.co.ke and request "Go Live" for your Paybill.</li>
          <li>Enter the Paybill number, consumer key, consumer secret and passkey above, choose <b>Live</b>, and save.</li>
          <li>Click <b>Test connection</b>. It should say your keys work.</li>
          <li>Click <b>Register Paybill confirmations</b>, so payments with account numbers reach NetPilot and renew service.</li>
          <li>Make a small real payment to your own account number and check it under Payments.</li>
        </ol>
      </Card>
    </form>
  );
}

function StatusTile({ icon: Icon, label, value, hint }: { icon: any; label: string; value: React.ReactNode; hint?: React.ReactNode }) {
  return (
    <div className="card p-4">
      <p className="flex items-center gap-2 text-xs text-slate-500"><Icon className="h-4 w-4" />{label}</p>
      <div className="mt-1 font-mono text-lg font-bold">{value}</div>
      {hint && <p className="mt-0.5 text-xs text-slate-500">{hint}</p>}
    </div>
  );
}
