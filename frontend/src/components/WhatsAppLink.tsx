"use client";
import { useState } from "react";
import { Bell, CreditCard, Headphones, MessageCircle, Package, Phone, Search, Wrench } from "lucide-react";
import { Alert, Badge, Button, Card, useToast } from "@/components/ui";
import { del, patch, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { CUSTOMER_ROLES } from "@/lib/portals";
import { useApi } from "@/lib/hooks";

const QUICK = [
  { text: "5", label: "Talk to a person", hint: "Our support team replies in the chat", icon: Headphones },
  { text: "3", label: "Report a problem", hint: "Opens a support ticket", icon: Wrench },
  { text: "4", label: "Track my request", hint: "Tickets, installation, technician visit", icon: Search },
  { text: "2", label: "Renew / pay", hint: "M-Pesa prompt on your phone", icon: CreditCard },
  { text: "1", label: "My plan & balance", hint: "Package, expiry and balance", icon: Package },
];

const pretty = (p: string) => (p?.startsWith("254") ? `0${p.slice(3, 6)} ${p.slice(6, 9)} ${p.slice(9)}` : `+${p}`);

/** Customer card: chat with NetPilot on WhatsApp, and link a WhatsApp number that isn't the registered phone. */
export default function WhatsAppLink({ compact = false }: { compact?: boolean }) {
  const { user } = useAuth();
  const toast = useToast();
  const isCustomer = !!user && CUSTOMER_ROLES.includes(user.role);
  const { data, reload } = useApi<any>(isCustomer ? "/notifications/whatsapp/link/" : null);
  const [code, setCode] = useState<any>(null);
  if (!isCustomer || !data) return null;
  const linked: any[] = data.linked ?? [];
  const getCode = async () => { try { setCode(await post("/notifications/whatsapp/link/")); } catch (e: any) { toast(e.message, "error"); } };
  const unlink = async (phone: string) => {
    if (!confirm(`Stop using ${pretty(phone)} for NetPilot on WhatsApp?`)) return;
    try { await del(`/notifications/whatsapp/link/?phone=${phone}`); toast("WhatsApp number unlinked"); reload(); } catch (e: any) { toast(e.message, "error"); }
  };
  if (!data.available && compact) return null;
  if (!compact) return <WhatsAppSettingsCard data={data} linked={linked} code={code} getCode={getCode} unlink={unlink} />;
  return (
    <Card title={<span className="flex items-center gap-2"><MessageCircle className="h-5 w-5 text-green-600" />NetPilot on WhatsApp</span>}
      subtitle="Check your plan, renew with M-Pesa, report a problem and track your technician — just send “hi”.">
      <div className="space-y-3 text-sm">
        <div className="flex flex-wrap items-center gap-3">
          <a href={data.chat_link} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-2 rounded-xl bg-[#25D366] px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-[#1ebe5b]"><MessageCircle className="h-4 w-4" />Chat on WhatsApp</a>
          <span className="text-slate-500">{pretty(data.business_number)}</span>
          {data.demo && <Badge tone="violet">demo</Badge>}
        </div>
      </div>
    </Card>
  );
}

function AlertsToggle() {
  const toast = useToast();
  const { data, setData } = useApi<any>("/notifications/preferences/");
  if (!data) return null;
  const toggle = async () => {
    try { setData(await patch("/notifications/preferences/", { whatsapp_enabled: !data.whatsapp_enabled })); toast("Preference saved"); }
    catch (e: any) { toast(e.message, "error"); }
  };
  return (
    <label className="flex cursor-pointer items-center justify-between gap-3 rounded-xl border border-slate-200 p-3 dark:border-white/10">
      <span className="flex items-start gap-2"><Bell className="mt-0.5 h-4 w-4 shrink-0 text-green-600" />
        <span><b className="block">Send me alerts on WhatsApp</b><span className="text-slate-500">Payment receipts, renewal reminders and outage updates.</span></span></span>
      <input type="checkbox" className="h-5 w-5" checked={!!data.whatsapp_enabled} onChange={toggle} />
    </label>
  );
}

function WhatsAppSettingsCard({ data, linked, code, getCode, unlink }: { data: any; linked: any[]; code: any; getCode: () => void; unlink: (p: string) => void }) {
  const others = linked.filter((l) => l.phone !== data.registered_phone);
  return (
    <Card title={<span className="flex items-center gap-2"><MessageCircle className="h-5 w-5 text-green-600" />NetPilot on WhatsApp</span>}
      subtitle="Check your plan, renew with M-Pesa, report a problem and track your technician — just send “hi”.">
      <div className="space-y-5 text-sm">
        {data.available ? (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-3">
              <a href={data.chat_link} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-2 rounded-xl bg-[#25D366] px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-[#1ebe5b]"><MessageCircle className="h-4 w-4" />Chat on WhatsApp</a>
              <span className="text-slate-500">{pretty(data.business_number)}</span>
              {data.demo && <Badge tone="violet">demo</Badge>}
            </div>
            <div>
              <h3 className="mb-2 font-semibold">Need help? Tap what you need — WhatsApp opens with your request ready to send</h3>
              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {QUICK.map(({ text, label, hint, icon: Icon }) => (
                  <a key={text} href={`https://wa.me/${data.business_number}?text=${encodeURIComponent(text)}`} target="_blank" rel="noopener noreferrer"
                    className="flex items-start gap-2 rounded-xl border border-slate-200 p-3 hover:border-green-500 hover:bg-green-50 dark:border-white/10 dark:hover:bg-green-900/20">
                    <Icon className="mt-0.5 h-4 w-4 shrink-0 text-green-600" /><span><b className="block">{label}</b><span className="text-xs text-slate-500">{hint}</span></span></a>))}
              </div>
            </div>
          </div>
        ) : (
          <Alert tone="info">WhatsApp chat is being switched on. You can set up your number and alerts below now; the chat button appears here as soon as it's live.
            {data.demo && <span className="mt-1 block text-xs">Admins: add the WhatsApp business number under Admin → WhatsApp → Settings, or as WHATSAPP_BUSINESS_NUMBER in Render.</span>}</Alert>
        )}

        <section>
          <h3 className="mb-2 font-semibold">Your WhatsApp numbers</h3>
          <ul className="space-y-2">
            <li className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 px-3 py-2 dark:border-white/10">
              <span className="flex items-center gap-2"><Phone className="h-4 w-4 text-slate-400" />
                {data.registered_phone ? <>{pretty(data.registered_phone)} <Badge tone="blue">registered phone</Badge></> : <span className="text-slate-500">No phone number on your account yet</span>}</span>
              <Button size="sm" variant="ghost" href="/account">{data.registered_phone ? "Change" : "Add phone"}</Button>
            </li>
            {others.map((l) => (
              <li key={l.phone} className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 px-3 py-2 dark:border-white/10">
                <span className="flex items-center gap-2"><Phone className="h-4 w-4 text-slate-400" />{pretty(l.phone)} <Badge tone="green">linked</Badge></span>
                <Button size="sm" variant="ghost" onClick={() => unlink(l.phone)}>Unlink</Button></li>))}
          </ul>
          <p className="mt-2 text-slate-500">Messages from these numbers are recognised as you — no password needed.</p>
          <div className="mt-3">
            {code ? (
              <Alert tone="success">Send <b className="font-mono">LINK {code.code}</b> from the WhatsApp number you want to add (valid for 30 minutes).{" "}
                {code.chat_link && <a className="link" href={code.chat_link} target="_blank" rel="noopener noreferrer">Open WhatsApp with the code filled in</a>}</Alert>
            ) : data.available ? <Button variant="outline" size="sm" onClick={getCode}>Add another WhatsApp number</Button>
              : <p className="text-xs text-slate-500">You can add another WhatsApp number once the chat is live.</p>}
          </div>
        </section>

        <section>
          <h3 className="mb-2 font-semibold">Alerts</h3>
          <AlertsToggle />
        </section>
      </div>
    </Card>
  );
}
