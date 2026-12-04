"use client";
import { useRef, useState } from "react";
import { Bot, Copy, MessageCircle, Send } from "lucide-react";
import { Alert, Badge, Button, Card, Field, Input, Loading, Select, Stat, useToast, ErrorState } from "@/components/ui";
import { api, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useApi } from "@/lib/hooks";
import { QRCodeCanvas } from "qrcode.react";
import { WhatsAppQR, waLink } from "@/components/WhatsAppLink";

const SECRET_LABEL: Record<string, string> = { access_token: "Permanent access token", app_secret: "App secret" };

function copy(text: string, toast: (m: string) => void) {
  navigator.clipboard?.writeText(text).then(() => toast("Copied")).catch(() => {});
}

function Simulator() {
  const toast = useToast();
  const [phone, setPhone] = useState("0722000002");
  const [text, setText] = useState("");
  const [log, setLog] = useState<{ from: "me" | "bot"; body: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const say = async (msg: string) => {
    if (!msg.trim()) return;
    setBusy(true);
    setLog((l) => [...l, { from: "me", body: msg }]);
    try {
      const r = await post("/notifications/whatsapp/simulate/", { phone, text: msg });
      const quiet = r.replies.length === 0 && r.state === "handover"
        ? [{ from: "bot" as const, body: "(This number is talking to a staff member, so the bot stays quiet. Send “menu” to hand it back to the bot.)" }] : [];
      setLog((l) => [...l, ...r.replies.map((b: string) => ({ from: "bot" as const, body: b })), ...quiet]);
    } catch (e: any) { toast(e.message, "error"); }
    setText(""); setBusy(false);
  };
  return (
    <Card title={<span className="flex items-center gap-2"><Bot className="h-5 w-5 text-electric-500" />Try the bot</span>}
      subtitle="Chat as any WhatsApp number to see exactly what customers get. Replies are shown here and never sent; a renewal still sends a real M-Pesa prompt to that number.">
      <div className="mb-3 flex flex-wrap items-end gap-2" data-no-edit-pause>
        <Field label="Customer's WhatsApp number" className="w-56"><Input value={phone} onChange={(e) => setPhone(e.target.value)} /></Field>
        {["hi", "1", "2", "3", "4", "5", "menu"].map((q) => <Button key={q} size="sm" variant="outline" onClick={() => say(q)} disabled={busy}>{q}</Button>)}
      </div>
      <div className="h-80 space-y-2 overflow-y-auto rounded-xl bg-[#efeae2] p-3 dark:bg-white/5">
        {log.length === 0 && <p className="py-10 text-center text-sm text-slate-500">Send “hi” to start.</p>}
        {log.map((m, i) => (
          <div key={i} className={`flex ${m.from === "me" ? "justify-end" : "justify-start"}`}>
            <p className={`max-w-[80%] whitespace-pre-line rounded-xl px-3 py-2 text-sm shadow-sm ${m.from === "me" ? "bg-[#d9fdd3] dark:bg-green-900/40" : "bg-white dark:bg-slate-800"}`}>{m.body}</p>
          </div>))}
      </div>
      <form className="mt-3 flex gap-2" data-no-edit-pause onSubmit={(e) => { e.preventDefault(); say(text); }}>
        <Input value={text} onChange={(e) => setText(e.target.value)} placeholder="Type a message as the customer…" />
        <Button type="submit" loading={busy}><Send className="h-4 w-4" />Send</Button>
        <Button type="button" variant="ghost" onClick={() => setLog([])}>Clear</Button>
      </form>
    </Card>
  );
}

function CustomerQR({ number }: { number: string }) {
  const toast = useToast();
  const link = number ? waLink(number) : "";
  const download = () => {
    const c = document.getElementById("np-wa-qr") as HTMLCanvasElement | null;
    if (!c) return;
    const a = document.createElement("a");
    a.href = c.toDataURL("image/png"); a.download = "netpilot-whatsapp-qr.png"; a.click();
  };
  return (
    <Card title="Customer QR code" subtitle="Customers scan it with their phone camera or WhatsApp and land straight in your WhatsApp chat. It's also shown on the customer portal's WhatsApp page.">
      <div className="flex flex-wrap items-center gap-6">
        <WhatsAppQR value={link} size={180} />
        <div className="space-y-2 text-sm">
          {number ? <>
            <p>Opens a chat with <b>+{number}</b> with “hi” ready to send, so the bot answers with the menu.</p>
            <p className="break-all text-xs text-slate-500">{link}</p>
            <div className="flex gap-2"><Button size="sm" onClick={download}>Download PNG for printing</Button>
              <Button size="sm" variant="outline" onClick={() => copy(link, toast)}>Copy link</Button></div>
            <p className="text-xs text-slate-500">It follows the business number above: change the number and the code changes with it, so reprint only if you change numbers.</p>
          </> : <p className="text-slate-500">Add the customer-facing WhatsApp number above (or WHATSAPP_BUSINESS_NUMBER in Render) and the QR code appears here.</p>}
        </div>
        {number && <QRCodeCanvas id="np-wa-qr" value={link} size={1024} level="M" marginSize={4} className="hidden" />}
      </div>
    </Card>
  );
}

export default function WhatsAppSettings() {
  const toast = useToast();
  const { can } = useAuth();
  const { data, reload, setData, error } = useApi<any>("/notifications/whatsapp/settings/");
  const [form, setForm] = useState<Record<string, string>>({});
  const touched = useRef(false);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  const manage = can("integrations.manage");
  const val = (k: string) => (k in form ? form[k] : data[k] ?? "");
  const set = (k: string, v: string) => { touched.current = true; setForm((f) => ({ ...f, [k]: v })); };
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      const r = await api("/notifications/whatsapp/settings/", { method: "PUT", json: form });
      setData(r); setForm({}); touched.current = false; toast("WhatsApp settings saved");
    } catch (err: any) { toast(err.message, "error"); }
    setSaving(false);
  };
  const test = async () => {
    setTesting(true);
    try { const r = await post("/notifications/whatsapp/settings/"); toast(r.detail); } catch (e: any) { toast(e.message, "error"); }
    setTesting(false); reload();
  };
  const live = data.mode === "live" || data.mode === "sandbox";
  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-3">
        <Stat label="Conversations" value={data.stats.conversations} icon={MessageCircle} />
        <Stat label="Waiting for a person" value={data.stats.waiting} tone="amber" />
        <Stat label="Linked numbers" value={data.stats.linked} tone="green" />
      </div>
      {data.mode === "demo" && <Alert tone="info">WhatsApp is in <b>demo</b> mode: the bot works (try it below) but nothing is sent to real phones. Save your Meta details and switch to <b>live</b> to go live.</Alert>}
      {live && !data.secrets.app_secret.set && <Alert tone="warning">Add the <b>app secret</b>: without it NetPilot refuses incoming messages, because it can't prove they came from WhatsApp.</Alert>}
      {data.last_error && <Alert tone="error">Last error: {data.last_error}</Alert>}
      <Card title="Connect your WhatsApp Business number" subtitle="From Meta for Developers → your app → WhatsApp → API setup."
        action={<Badge tone={data.status === "ok" ? "green" : data.status === "error" ? "red" : "slate"}>{data.status === "ok" ? "Connected" : data.status === "error" ? "Error" : "Not tested"}</Badge>}>
        <form className="grid gap-4 md:grid-cols-2" onSubmit={save}>
          <Field label="Mode"><Select value={val("mode")} onChange={(e) => set("mode", e.target.value)} disabled={!manage}
            options={[{ value: "demo", label: "Demo (simulated)" }, { value: "sandbox", label: "Meta test number" }, { value: "live", label: "Live" }, { value: "disabled", label: "Off" }]} /></Field>
          <Field label="Customer-facing WhatsApp number" hint="Shown in the customer portal, e.g. 0712 345 678"><Input value={val("business_number")} onChange={(e) => set("business_number", e.target.value)} disabled={!manage} /></Field>
          <Field label="Phone number ID" hint="A long number under API setup (not the phone number itself)"><Input value={val("phone_number_id")} onChange={(e) => set("phone_number_id", e.target.value)} disabled={!manage} /></Field>
          {Object.keys(SECRET_LABEL).map((k) => (
            <Field key={k} label={SECRET_LABEL[k]} hint={data.secrets[k].set ? `Saved ${data.secrets[k].hint}${data.secrets[k].source === "server" ? " (from server settings)" : ""} — leave blank to keep it` : "Not set"}>
              <Input type="password" autoComplete="off" value={form[k] ?? ""} onChange={(e) => set(k, e.target.value)} disabled={!manage} placeholder={data.secrets[k].set ? "••••••••" : ""} />
            </Field>))}
          {manage && <div className="flex gap-2 md:col-span-2"><Button type="submit" loading={saving}>Save</Button><Button type="button" variant="outline" loading={testing} onClick={test}>Test connection</Button></div>}
        </form>
      </Card>
      <Card title="Webhook (paste these into Meta)" subtitle="Meta → your app → WhatsApp → Configuration → Webhook. Then subscribe to the “messages” field.">
        <div className="space-y-3 text-sm">
          {[["Callback URL", data.webhook_url], ["Verify token", data.verify_token]].map(([label, v]) => (
            <div key={label}><p className="text-xs font-semibold text-slate-500">{label}</p>
              <div className="flex items-center gap-2"><code className="flex-1 break-all rounded-lg bg-slate-100 px-3 py-2 dark:bg-white/5">{v}</code>
                <Button size="sm" variant="outline" onClick={() => copy(v, toast)}><Copy className="h-4 w-4" /></Button></div></div>))}
          <p className="text-xs text-slate-500">The verify token stays the same across restarts unless you change the server's secret key.</p>
        </div>
      </Card>
      <CustomerQR number={data.business_number} />
      {manage && <Simulator />}
    </div>
  );
}
