"use client";
import { useApi } from "@/lib/hooks";

const STATIC = [
  ["How do I pay?", "Use M-Pesa STK Push from the portal (enter your PIN on your phone), or Paybill using your NetPilot account number as the account reference. Service activates automatically after Safaricom confirms the payment."],
  ["Is there a contract?", "No. Packages are prepaid — monthly, weekly or daily. Turn auto-renew from promotional credit on or off any time."],
  ["What happens when my package expires?", "You get reminders before expiry. Many packages include a short grace period, then service pauses until you renew. Renewing reconnects you instantly."],
  ["Why is my speed lower than my plan?", "Wi-Fi range, interference and older devices often limit speed. Test near the router or with a cable. If wired tests are also slow, run diagnostics in the portal or contact support."],
  ["Do you see what I browse?", "No. We only see the network information needed to deliver the service (for example, connection status and data usage). We never display browsing history or inspect encrypted traffic."],
  ["What if there's an outage?", "We publish incidents on the status page and notify affected customers. Qualifying outages earn service credits under our service protection policy."],
];

export default function FAQ() {
  const { data } = useApi<any>("/ai/knowledge/?category=faq");
  const kb = (data?.results ?? []).map((d: any) => [d.title, d.content]);
  return (
    <div className="mx-auto max-w-3xl px-4 py-16 sm:px-6">
      <h1 className="text-4xl font-bold">Frequently asked questions</h1>
      <div className="mt-8 divide-y divide-slate-200 dark:divide-white/10">
        {[...STATIC, ...kb].map(([q, a]) => (
          <details key={q} className="group py-4"><summary className="cursor-pointer list-none font-semibold text-navy-800 dark:text-white">{q}</summary><p className="mt-2 text-slate-600 dark:text-slate-300">{a}</p></details>
        ))}
      </div>
    </div>
  );
}
