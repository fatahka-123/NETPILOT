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

const SAMPLE: [string, string][] = [
  ["me", "hi"],
  ["bot", "Hi John 👋 This is NetPilot. Reply with a number:\n1 · My plan & balance\n2 · Renew / pay with M-Pesa\n3 · Report a problem\n4 · Track my request or technician\n5 · Talk to a person"],
  ["me", "5"],
  ["bot", "Connecting you to our team 🙋 A person will reply here shortly."],
  ["agent", "Hi John, Faith from NetPilot support here. How can I help?"],
];

function SampleChat() {
  return (
    <Card title="How asking for help works" subtitle="Everything happens in the WhatsApp app on your phone — here's an example.">
      <div className="max-w-md space-y-2 rounded-xl bg-[#efeae2] p-3 text-sm dark:bg-white/5">
        {SAMPLE.map(([who, text], i) => (
          <div key={i} className={`flex ${who === "me" ? "justify-end" : "justify-start"}`}>
            <p className={`max-w-[85%] whitespace-pre-line rounded-xl px-3 py-2 shadow-sm ${who === "me" ? "bg-[#d9fdd3] dark:bg-green-900/40" : "bg-white dark:bg-slate-800"}`}>
              {who === "agent" && <b className="block text-[11px] text-green-700">Faith · NetPilot support</b>}{text}</p>
          </div>))}
      </div>
      <ol className="mt-4 list-decimal space-y-1 pl-5 text-sm text-slate-600 dark:text-slate-300">
        <li>Save our WhatsApp number, or tap <b>Chat on WhatsApp</b> above.</li>
        <li>Send <b>hi</b> from your registered phone (or a number you added above) — you'll get the menu.</li>
        <li>Reply <b>5</b> to talk to a person, or <b>3</b> to report a problem. A member of our team answers in the same chat.</li>
        <li>Send <b>menu</b> any time to start again.</li>
      </ol>
    </Card>
  );
}

export default function PortalWhatsApp() {
  return (
    <div className="space-y-6">
      <PageHeader title="WhatsApp" subtitle="Manage your internet from WhatsApp — just send “hi”." />
      <WhatsAppLink />
      <SampleChat />
      <Card title="What you can do on WhatsApp">
        <ul className="grid gap-4 sm:grid-cols-2">{CAN.map(({ icon: Icon, title, text }) => (
          <li key={title} className="flex gap-3"><Icon className="mt-0.5 h-5 w-5 shrink-0 text-green-600" /><span><b className="block text-sm">{title}</b><span className="text-sm text-slate-500">{text}</span></span></li>))}</ul>
      </Card>
    </div>
  );
}
