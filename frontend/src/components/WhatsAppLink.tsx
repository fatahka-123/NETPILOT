"use client";
import { useState } from "react";
import { MessageCircle } from "lucide-react";
import { Alert, Badge, Button, Card, useToast } from "@/components/ui";
import { del, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { CUSTOMER_ROLES } from "@/lib/portals";
import { useApi } from "@/lib/hooks";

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
  if (!data.available) {
    return compact ? null : (
      <Card title={<span className="flex items-center gap-2"><MessageCircle className="h-5 w-5 text-green-600" />WhatsApp</span>}>
        <p className="text-sm text-slate-500">WhatsApp chat is being set up and will be available here soon. Until then, use Support for tickets and live chat.</p>
      </Card>);
  }
  return (
    <Card title={<span className="flex items-center gap-2"><MessageCircle className="h-5 w-5 text-green-600" />NetPilot on WhatsApp</span>}
      subtitle="Check your plan, renew with M-Pesa, report a problem and track your technician — just send “hi”.">
      <div className="space-y-3 text-sm">
        <div className="flex flex-wrap items-center gap-3">
          <a href={data.chat_link} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-2 rounded-xl bg-[#25D366] px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-[#1ebe5b]"><MessageCircle className="h-4 w-4" />Chat on WhatsApp</a>
          <span className="text-slate-500">{pretty(data.business_number)}</span>
          {data.demo && <Badge tone="violet">demo</Badge>}
        </div>
        {!compact && <>
          <p className="text-slate-500">Messages from your registered number{data.registered_phone ? ` (${pretty(data.registered_phone)})` : ""} are recognised automatically.</p>
          {linked.length > 0 && <ul className="space-y-1">{linked.map((l) => (
            <li key={l.phone} className="flex items-center justify-between rounded-xl border border-slate-200 px-3 py-2 dark:border-white/10">
              <span>{pretty(l.phone)} <Badge tone="green">linked</Badge></span>
              <Button size="sm" variant="ghost" onClick={() => unlink(l.phone)}>Unlink</Button></li>))}</ul>}
          {code ? (
            <Alert tone="success">Send <b className="font-mono">LINK {code.code}</b> from the WhatsApp number you want to use (valid for 30 minutes).{" "}
              <a className="link" href={code.chat_link} target="_blank" rel="noopener noreferrer">Open WhatsApp with the code filled in</a></Alert>
          ) : <Button variant="outline" size="sm" onClick={getCode}>Use a different WhatsApp number</Button>}
        </>}
      </div>
    </Card>
  );
}
