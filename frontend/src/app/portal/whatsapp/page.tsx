"use client";
import { CreditCard, Headphones, Package, Search, Wrench } from "lucide-react";
import WhatsAppLink from "@/components/WhatsAppLink";
import { Card, PageHeader } from "@/components/ui";

const CAN = [
  { icon: Package, title: "My plan & balance", text: "See your package, when it expires and your account balance." },
  { icon: CreditCard, title: "Renew with M-Pesa", text: "Reply YES and an M-Pesa prompt pops up on your phone. You get the receipt in the chat." },
  { icon: Wrench, title: "Report a problem", text: "Tell us what's wrong and a support ticket opens straight away." },
  { icon: Search, title: "Track requests", text: "Check your tickets, installation and when the technician is coming." },
  { icon: Headphones, title: "Talk to a person", text: "Reply 5 any time to chat with our support team." },
];

export default function PortalWhatsApp() {
  return (
    <div className="space-y-6">
      <PageHeader title="WhatsApp" subtitle="Manage your internet from WhatsApp — just send “hi”." />
      <WhatsAppLink />
      <Card title="What you can do on WhatsApp">
        <ul className="grid gap-4 sm:grid-cols-2">{CAN.map(({ icon: Icon, title, text }) => (
          <li key={title} className="flex gap-3"><Icon className="mt-0.5 h-5 w-5 shrink-0 text-green-600" /><span><b className="block text-sm">{title}</b><span className="text-sm text-slate-500">{text}</span></span></li>))}</ul>
      </Card>
    </div>
  );
}
