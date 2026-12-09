"use client";
import { confirmAction } from "@/components/Dialogs";
import { accountHref } from "@/lib/portals";
import { useState } from "react";
import { QRCodeSVG } from "qrcode.react";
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

export const waLink = (num: string, text = "hi") => `https://wa.me/${num}?text=${encodeURIComponent(text)}`;

/** QR that opens a WhatsApp chat with NetPilot. Built from the business number, so it updates by itself when the number changes. */
export function WhatsAppQR({ value, size = 168, caption }: { value?: string; size?: number; caption?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center text-center">
      <div className={`relative rounded-2xl border border-slate-200 bg-white p-3 shadow-sm ${value ? "" : "opacity-40"}`}>
        <QRCodeSVG value={value || "https://wa.me/"} size={size} level="M" fgColor="#0b1f3a"
          imageSettings={value ? { src: WA_LOGO, height: Math.round(size / 5), width: Math.round(size / 5), excavate: true } : undefined} />
        {!value && <span className="absolute inset-0 flex items-center justify-center"><span className="rounded-lg bg-white/90 px-2 py-1 text-xs font-semibold text-slate-600">Coming soon</span></span>}
      </div>
      {caption && <p className="mt-2 max-w-[13rem] text-xs text-slate-500">{caption}</p>}
    </div>
  );
}

const WA_LOGO = "data:image/svg+xml;utf8," + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><circle cx="16" cy="16" r="16" fill="#25D366"/><path fill="#fff" d="M16 6.5a9.4 9.4 0 0 0-8.1 14.2L6.6 25.5l4.9-1.3A9.4 9.4 0 1 0 16 6.5zm5.5 13.3c-.2.6-1.3 1.2-1.8 1.3-.5.1-1 .1-3.3-.8-2.8-1.1-4.5-3.9-4.7-4.1-.1-.2-1.1-1.5-1.1-2.9s.7-2.1 1-2.4c.3-.3.6-.3.8-.3h.6c.2 0 .4 0 .6.5l.9 2.1c.1.2.1.4 0 .5l-.4.6-.4.5c-.1.1-.3.3-.1.6.2.3.8 1.3 1.6 2.1 1.1 1 2 1.3 2.3 1.4.3.1.5.1.6-.1l.9-1c.2-.3.4-.2.6-.1l2 .9c.3.1.5.2.5.4.1.1.1.7-.1 1.3z"/></svg>');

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
    if (!(await confirmAction(`Stop using ${pretty(phone)} for NetPilot on WhatsApp?`, { okLabel: "Stop using it" }))) return;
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
      <div className="grid gap-6 text-sm md:grid-cols-[1fr_auto]">
      <div className="space-y-5">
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
              <Button size="sm" variant="ghost" href={accountHref(typeof window !== "undefined" ? window.location.pathname : "/portal", "whatsapp")}>{data.registered_phone ? "Change" : "Add phone"}</Button>
            </li>
            {others.map((l) => (
              <li key={l.phone} className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 px-3 py-2 dark:border-white/10">
                <span className="flex items-center gap-2"><Phone className="h-4 w-4 text-slate-400" />{pretty(l.phone)} <Badge tone="green">linked</Badge></span>
                <Button size="sm" variant="ghost" onClick={() => unlink(l.phone)}>Unlink</Button></li>))}
          </ul>
          <p className="mt-2 text-slate-500">Messages from these numbers are recognised as you — no password needed.</p>
          <div className="mt-3">
            {code ? (
              <Alert tone="success"><div className="flex flex-wrap items-center gap-4">
                {code.chat_link && <WhatsAppQR value={code.chat_link} size={120} />}
                <span className="flex-1">Send <b className="font-mono">LINK {code.code}</b> from the WhatsApp number you want to add (valid for 30 minutes).
                  {code.chat_link && <> Scan this code with that phone, or <a className="link" href={code.chat_link} target="_blank" rel="noopener noreferrer">open WhatsApp with the code filled in</a>.</>}</span>
              </div></Alert>
            ) : data.available ? <Button variant="outline" size="sm" onClick={getCode}>Add another WhatsApp number</Button>
              : <p className="text-xs text-slate-500">You can add another WhatsApp number once the chat is live.</p>}
          </div>
        </section>

        <section>
          <h3 className="mb-2 font-semibold">Alerts</h3>
          <AlertsToggle />
        </section>
      </div>
      <aside className="flex flex-col items-center gap-2 md:border-l md:border-slate-100 md:pl-6 dark:md:border-white/10">
        <h3 className="font-semibold">Scan to chat with us</h3>
        <WhatsAppQR value={data.available ? waLink(data.business_number) : ""}
          caption={data.available ? <>Point your phone camera (or WhatsApp → camera icon) at the code. Our chat opens — just press send.</> : "The code appears here as soon as our WhatsApp chat is live."} />
        {data.available && <span className="text-xs font-medium text-slate-600 dark:text-slate-300">{pretty(data.business_number)}</span>}
      </aside>
      </div>
    </Card>
  );
}
