"use client";
import { confirmAction } from "@/components/Dialogs";
import { Activity, CheckCircle2, FlaskConical, KeyRound, Link2, PlugZap, Power, RefreshCw, Send, Smartphone } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import clsx from "clsx";
import { Alert, Badge, Button, Card, ErrorState, Field, Input, Loading, Select, useToast } from "@/components/ui";
import { ApiError, api, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const SECRETS: [string, string, string][] = [
  ["consumer_key", "Consumer key", "From your app on developer.safaricom.co.ke"],
  ["consumer_secret", "Consumer secret", "From the same Daraja app"],
  ["passkey", "Lipa na M-Pesa passkey", "Sandbox: filled in for you. Live: Safaricom emails it after Go Live"],
  ["security_credential", "Security credential (optional)", "Only for M-Pesa reversals/refunds"],
];
const ENV_LABEL: Record<string, string> = { sandbox: "Sandbox (test)", live: "Live (real money)" };
const blankEnv = () => ({ shortcode: "", store_number: "", transaction_type: "CustomerPayBillOnline", initiator_name: "",
  consumer_key: "", consumer_secret: "", passkey: "", security_credential: "" });

/** NetPilot Pay & Finance → M-Pesa settings. Separate sandbox and live credentials; one active environment. */
export default function MpesaSettings() {
  const toast = useToast();
  const { can } = useAuth();
  const editable = can("payments.manage");
  const { data, error, reload } = useApi<any>("/payments/mpesa-settings/");
  const [form, setForm] = useState<any>(null);
  const [tab, setTab] = useState<"sandbox" | "live">("sandbox");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState("");
  // Fill the form from the saved settings only when the user hasn't typed anything since: background refreshes
  // must never wipe a key that is being pasted in.
  const touched = useRef(false);

  useEffect(() => {
    if (!data || touched.current) return;
    const envs: any = {};
    for (const e of ["sandbox", "live"]) {
      const d = data.environments[e];
      envs[e] = { ...blankEnv(), shortcode: d.shortcode, store_number: d.store_number, transaction_type: d.transaction_type, initiator_name: d.initiator_name };
    }
    setForm({ mode: data.mode, account_name: data.account_name, account_reference: data.account_reference,
      transaction_description: data.transaction_description, timeout_minutes: data.timeout_minutes,
      callback_base_url: data.callback_base_url, environments: envs });
    if (data.mode === "live") setTab("live");
  }, [data]);

  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data || !form) return <Loading />;
  const set = (k: string, v: any) => { touched.current = true; setForm((f: any) => ({ ...f, [k]: v })); };
  const setEnv = (e: string, k: string, v: any) => { touched.current = true; setForm((f: any) => ({ ...f, environments: { ...f.environments, [e]: { ...f.environments[e], [k]: v } } })); };
  const env = form.environments[tab];
  const info = data.environments[tab];
  const isTill = env.transaction_type === "CustomerBuyGoodsOnline";
  const err = (k: string) => errors[`${tab}.${k}`] || errors[k];

  const save = async (e?: React.FormEvent) => {
    e?.preventDefault(); setBusy("save"); setErrors({});
    try {
      // Send the environment only if it was changed here, so the server setting stays in charge otherwise.
      const { mode, ...rest } = form;
      const r = await api<any>("/payments/mpesa-settings/", { method: "PUT", json: mode !== data.mode ? form : rest });
      touched.current = false;  // saved: show the stored values again (secret boxes go back to "saved")
      toast(r.persisted?.available && !r.persisted.ok ? "Saved and in use now, but copying to the server settings failed — they may not survive a restart."
        : `Saved. Every account now uses ${r.mode === "disabled" ? "no M-Pesa" : r.mode}.`);
      reload();
    } catch (x: any) {
      if (x instanceof ApiError && x.data && typeof x.data === "object") {
        const fe: Record<string, string> = {};
        for (const [k, v] of Object.entries(x.data)) fe[k] = Array.isArray(v) ? String(v[0]) : String(v);
        setErrors(fe);
        const envErr = Object.keys(fe).find((k) => k.startsWith("live.") || k.startsWith("sandbox."));
        if (envErr) setTab(envErr.split(".")[0] as any);
      }
      toast(x.message, "error");
    }
    setBusy("");
  };
  const action = async (a: string, body: any = {}) => {
    setBusy(a);
    try { const r = await post(`/payments/mpesa-settings/${a}/`, body); toast(r.message); reload(); }
    catch (x: any) { toast(x.data?.message || x.message, "error"); reload(); }
    setBusy("");
  };
  const cb = data.callback_status;

  return (
    <div className="space-y-6">
    <form onSubmit={save} className="space-y-6">
      {data.storage_resets_on_restart && !data.kept_after_restart && (
        <Alert tone="warning"><b>These settings won't survive a restart yet.</b> This server is on Render's free plan, which erases its database when it restarts or sleeps. Fix: in Render open Account settings → API keys, create a key, and add it to the NetPilot service's Environment as <code>RENDER_API_KEY</code>. NetPilot then also keeps everything you save here in the server's settings.</Alert>
      )}
      {data.storage_resets_on_restart && data.kept_after_restart && <Alert tone="success">Saved settings are also kept in the server's settings, so they come back after a restart.</Alert>}

      <div className="grid gap-4 md:grid-cols-4">
        <Tile icon={PlugZap} label="Active environment" value={<Badge tone={({ live: "green", sandbox: "blue", demo: "amber", disabled: "red" } as any)[data.mode]}>{data.mode === "disabled" ? "Off" : data.mode}</Badge>}
          hint={data.status === "error" ? <span className="text-red-600">{data.last_error}</span> : data.last_success_at ? `Last check OK ${dt(data.last_success_at)}` : "Not checked yet"} />
        <Tile icon={Smartphone} label={data.mode === "live" ? "Live Paybill/Till" : "Paybill in use"} value={data.paybill_number || "—"} />
        <Tile icon={Activity} label="Confirmations from Safaricom (24h)" value={cb.last_24h}
          hint={cb.last_received_at ? `Last ${dt(cb.last_received_at)}${cb.rejected_24h ? ` · ${cb.rejected_24h} rejected` : ""}` : "None received yet"} />
        <Tile icon={Link2} label="Paybill confirmations" value={info.c2b_registered_at ? <span className="flex items-center gap-1 text-emerald-600"><CheckCircle2 className="h-4 w-4" />Registered</span> : "Not registered"}
          hint={info.c2b_registered_at ? `${tab} · ${dt(info.c2b_registered_at)}` : `for ${tab}`} />
      </div>

      <Card title="Which M-Pesa to use" subtitle="Changing this switches every customer's payments at once. Sandbox and live keep separate keys, so they can never be mixed.">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Active environment" error={errors.mode} hint={data.mode_source === "server settings" ? "Set by the server settings (Render → Environment → MPESA_ENVIRONMENT). Choosing here overrides it." : data.mode_source === "settings page" ? "Chosen on this page." : undefined}>
            <Select disabled={!editable} value={form.mode} onChange={(e) => set("mode", e.target.value)} options={data.modes} />
          </Field>
          <Field label="Name customers see" hint="Shown with the Paybill number, e.g. NETPILOT LTD" error={errors.account_name}>
            <Input disabled={!editable} value={form.account_name} onChange={(e) => set("account_name", e.target.value)} placeholder="NetPilot" />
          </Field>
          <Field label="Account reference on the prompt" error={errors.account_reference} hint="What the customer sees on the M-Pesa prompt and statement">
            <Select disabled={!editable} value={form.account_reference} onChange={(e) => set("account_reference", e.target.value)}
              options={[{ value: "account_number", label: "Customer's account number (recommended)" }, { value: "payment_reference", label: "NetPilot payment reference" }]} />
          </Field>
          <Field label="Transaction description" hint="Up to 13 characters" error={errors.transaction_description}>
            <Input disabled={!editable} maxLength={13} value={form.transaction_description} onChange={(e) => set("transaction_description", e.target.value)} />
          </Field>
          <Field label="Payment timeout (minutes)" hint="After this, unanswered prompts are checked with Safaricom" error={errors.timeout_minutes}>
            <Input disabled={!editable} type="number" min={1} max={30} value={form.timeout_minutes} onChange={(e) => set("timeout_minutes", e.target.value)} />
          </Field>
          <Field label="Currency"><Input disabled value="KES (Kenyan shilling)" /></Field>
        </div>
      </Card>

      <Card title={<span className="flex items-center gap-2"><KeyRound className="h-5 w-5" />Daraja credentials</span>}
        subtitle="Stored encrypted on the server and never shown again. Leave a box empty to keep what's saved; type a new value to rotate it.">
        <div className="mb-4 flex flex-wrap gap-2">
          {(["sandbox", "live"] as const).map((e) => (
            <button key={e} type="button" onClick={() => setTab(e)} aria-pressed={tab === e} className={clsx("rounded-xl border px-4 py-2 text-sm font-semibold",
              tab === e ? "border-electric-500 bg-electric-50 text-electric-700 dark:bg-electric-500/10 dark:text-electric-300" : "border-slate-200 dark:border-white/10")}>
              {ENV_LABEL[e]} {data.environments[e].missing.length === 0 ? "✓" : ""}
            </button>
          ))}
        </div>
        {tab === "sandbox" && info.using_public_sandbox_values && <Alert tone="info" className="mb-4">Using Safaricom's public sandbox test Paybill 174379 and its passkey. You only need the consumer key and secret from your own Daraja sandbox app.</Alert>}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Payment type" error={err("transaction_type")} hint={isTill ? "A Till can't take account numbers, so Paybill payments can't renew service automatically." : "Customers can also pay by Paybill with their account number."}>
            <Select disabled={!editable} value={env.transaction_type} onChange={(e) => setEnv(tab, "transaction_type", e.target.value)} options={data.transaction_types} />
          </Field>
          <Field label={isTill ? "Till number" : "Business shortcode (Paybill)"} error={err("shortcode")} hint={tab === "sandbox" ? "Sandbox test Paybill: 174379" : "Your live Paybill/Till from Safaricom"}>
            <Input disabled={!editable} inputMode="numeric" value={env.shortcode} onChange={(e) => setEnv(tab, "shortcode", e.target.value)} />
          </Field>
          {isTill && <Field label="Store (head office) number" error={err("store_number")} hint="STK prompts for a Till are sent under this number">
            <Input disabled={!editable} inputMode="numeric" value={env.store_number} onChange={(e) => setEnv(tab, "store_number", e.target.value)} />
          </Field>}
          {SECRETS.map(([k, label, hint]) => (
            <Field key={k} label={label} error={err(k)} hint={info.secrets[k].set ? `${info.secrets[k].source === "server" ? "From server settings" : "Saved"} (${info.secrets[k].hint}). Type a new value to replace it.` : hint}>
              <Input disabled={!editable} type="password" autoComplete="off" value={env[k]} onChange={(e) => setEnv(tab, k, e.target.value)} placeholder={info.secrets[k].set ? "•••••••• (saved)" : ""} />
            </Field>
          ))}
          <Field label="Initiator name (optional)" error={err("initiator_name")} hint="Only for reversals/refunds">
            <Input disabled={!editable} value={env.initiator_name} onChange={(e) => setEnv(tab, "initiator_name", e.target.value)} />
          </Field>
        </div>
        {info.missing.length > 0 && <Alert tone="warning" className="mt-4">{ENV_LABEL[tab]} still needs: {info.missing.join(", ")}.</Alert>}
        {editable && <div className="mt-4 flex flex-wrap gap-2">
          <Button type="button" variant="outline" loading={busy === "test"} onClick={() => action("test", { environment: tab })}><PlugZap className="h-4 w-4" />Test {tab} connection</Button>
          <Button type="button" variant="outline" loading={busy === "register-urls"} disabled={isTill} onClick={() => action("register-urls", { environment: tab })}><Link2 className="h-4 w-4" />Register Paybill confirmations ({tab})</Button>
          {tab === "sandbox" && <Button type="button" variant="ghost" loading={busy === "sandbox-defaults"} onClick={() => action("sandbox-defaults")}><FlaskConical className="h-4 w-4" />Fill Safaricom sandbox test values</Button>}
        </div>}
      </Card>

      <Card title="Where Safaricom sends confirmations" subtitle="Public https addresses with a secret code in them (hidden here). They use your website address below.">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Your website address" error={errors.callback_base_url} hint="Use your own domain once you have one, e.g. https://netpilot.co.ke">
            <Input disabled={!editable} value={form.callback_base_url} onChange={(e) => set("callback_base_url", e.target.value)} />
          </Field>
          <div className="space-y-1 break-all text-xs text-slate-500">
            <p>STK callback: <span className="font-mono">{data.callback_urls.stk}</span></p>
            <p>Paybill confirmation: <span className="font-mono">{data.callback_urls["c2b-confirmation"]}</span></p>
            <p>Paybill validation: <span className="font-mono">{data.callback_urls["c2b-validation"]}</span></p>
          </div>
        </div>
      </Card>

      {editable ? (
        <div className="flex flex-wrap gap-2">
          <Button type="submit" loading={busy === "save"}>Save settings</Button>
          <Button type="button" variant="outline" loading={busy === "rotate-callback-token"} onClick={async () => { if (await confirmAction("Create a new secret confirmation address? Re-register Paybill confirmations afterwards.")) action("rotate-callback-token"); }}><RefreshCw className="h-4 w-4" />Rotate confirmation address</Button>
          {data.mode !== "disabled" && <Button type="button" variant="ghost" loading={busy === "disable"} onClick={async () => { if (await confirmAction("Switch off M-Pesa payments for every customer?", { danger: true, okLabel: "Switch off" })) action("disable"); }}><Power className="h-4 w-4" />Switch off M-Pesa</Button>}
        </div>
      ) : <Alert tone="info">You can view these settings. Only finance managers and the owner can change them.</Alert>}
    </form>

      {editable && <StkTest mode={data.mode} testPhone={data.sandbox_test_phone} />}

      <Card title="Going live — checklist">
        <ol className="list-decimal space-y-1 pl-5 text-sm text-slate-600 dark:text-slate-300">
          <li><b>Sandbox first:</b> on developer.safaricom.co.ke create an app with "Lipa na M-Pesa Sandbox" and copy its consumer key and secret into the <b>Sandbox</b> tab. Click <b>Fill Safaricom sandbox test values</b>, choose <b>Sandbox</b> above, save, click <b>Test sandbox connection</b>, then <b>Send test STK push</b> to your phone.</li>
          <li>Request <b>Go Live</b> on the Daraja portal. Safaricom gives you live keys and a live passkey for your own Paybill.</li>
          <li>Enter them in the <b>Live</b> tab, click <b>Test live connection</b>, then <b>Register Paybill confirmations (live)</b>.</li>
          <li>Choose <b>Live</b> above and save. Pay KES 1 to yourself with <b>Send test STK push</b> and check it appears under M-Pesa payments.</li>
        </ol>
        <p className="mt-2 text-xs text-slate-500">Full guide: docs/MPESA_GUIDE.md in the NetPilot repository.</p>
      </Card>
    </div>
  );
}

function Tile({ icon: Icon, label, value, hint }: { icon: any; label: string; value: React.ReactNode; hint?: React.ReactNode }) {
  return (
    <div className="card p-4">
      <p className="flex items-center gap-2 text-xs text-slate-500"><Icon className="h-4 w-4" />{label}</p>
      <div className="mt-1 font-mono text-lg font-bold">{value}</div>
      {hint && <p className="mt-0.5 text-xs text-slate-500">{hint}</p>}
    </div>
  );
}

/** Send a real (or simulated) STK prompt with the saved settings and follow it until M-Pesa answers. */
function StkTest({ mode, testPhone }: { mode: string; testPhone: string }) {
  const toast = useToast();
  const [phone, setPhone] = useState("");
  const [amount, setAmount] = useState("1");
  const [pay, setPay] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const timer = useRef<any>(null);
  useEffect(() => () => clearInterval(timer.current), []);
  const follow = (id: number) => {
    clearInterval(timer.current);
    let n = 0;
    timer.current = setInterval(async () => {
      n += 1;
      try {
        const s = await api<any>(`/payments/payments/${id}/status/`);
        setPay((p: any) => ({ ...p, ...s }));
        if (!["processing", "pending"].includes(s.status) || n > 40) clearInterval(timer.current);
      } catch { clearInterval(timer.current); }
    }, 3000);
  };
  const send = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setPay(null);
    try { const r = await post("/payments/mpesa-settings/stk-test/", { phone, amount }); setPay(r.payment); toast(r.message); follow(r.payment.id); }
    catch (x: any) { toast(x.data?.message || x.message, "error"); }
    setBusy(false);
  };
  if (mode === "disabled") return null;
  const tone = pay?.status === "completed" ? "success" : ["failed", "cancelled", "timeout", "review"].includes(pay?.status) ? "error" : "info";
  return (
    <Card title={<span className="flex items-center gap-2"><Send className="h-5 w-5" />Send test STK push</span>}
      subtitle={mode === "demo" ? "Demo mode: a simulated prompt so you can see the whole flow." : `Uses the ${mode} settings. A real M-Pesa prompt appears on the phone${mode === "live" ? " and real money moves" : " (sandbox: no real money)"}.`}>
      <form onSubmit={send} className="grid gap-4 sm:grid-cols-[1fr_140px_auto]">
        <Field label="Phone number" hint={mode === "sandbox" ? `Your Safaricom number, or the sandbox test number ${testPhone}` : "Safaricom number that will get the prompt"}>
          <Input type="tel" required value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="0712 345 678" />
        </Field>
        <Field label="Amount (KES)"><Input type="number" min={1} max={1000} required value={amount} onChange={(e) => setAmount(e.target.value)} /></Field>
        <Button type="submit" loading={busy} className="self-end">Send prompt</Button>
      </form>
      {pay && (
        <Alert tone={tone as any} className="mt-4">
          <b>{pay.status === "processing" ? "Waiting for the PIN…" : pay.status_label || pay.status}</b>
          {pay.receipt || pay.mpesa_receipt ? <> · M-Pesa receipt <span className="font-mono">{pay.receipt || pay.mpesa_receipt}</span></> : null}
          <span className="block text-xs">Reference {pay.reference}{pay.result || pay.result_description ? ` · ${pay.result || pay.result_description}` : ""}</span>
          <div className="mt-2 flex flex-wrap gap-2">
            {(pay.demo || pay.is_demo) && pay.status === "processing" && (
              <Button size="sm" variant="outline" onClick={async () => { await post(`/payments/payments/${pay.id}/simulate/`, { success: true }); follow(pay.id); }}>Simulate entering the PIN</Button>
            )}
            {!(pay.demo || pay.is_demo) && ["processing", "pending", "timeout"].includes(pay.status) && (
              <Button size="sm" variant="outline" onClick={async () => { try { const r = await post(`/payments/payments/${pay.id}/verify/`); toast(`Safaricom says: ${r.status}`); follow(pay.id); } catch (x: any) { toast(x.message, "error"); } }}>Check with Safaricom</Button>
            )}
          </div>
        </Alert>
      )}
    </Card>
  );
}
