import { Camera, Cloud, Lightbulb, Lock, QrCode, Shield, Timer, Users } from "lucide-react";
import type { Metadata } from "next";
import { Button } from "@/components/ui";
export const metadata: Metadata = { title: "Smart home, security & cloud" };

export default function SmartHome() {
  const blocks = [
    { id: "home", title: "NetPilot Home", items: [[Users, "Family profiles", "Assign devices to family members and pause internet with one tap."], [Timer, "Smart schedules", "Bedtime, study and work schedules enforced on your router."], [QrCode, "Guest Wi-Fi passes", "Time-limited guest access shared by QR code."]] },
    { id: "security", title: "NetPilot Secure", items: [[Camera, "CCTV packages", "Home and business cameras, professionally installed."], [Lock, "Private by design", "Strong authentication, access you control, every view logged."], [Shield, "Cybersecurity checks", "Router and account security recommendations."]] },
    { id: "living", title: "Smart Living", items: [[Lightbulb, "Lights, plugs & sensors", "Matter, Wi-Fi and Zigbee devices in one dashboard."], [Timer, "Automations", "Motion-triggered lights, plug schedules, door alerts."], [Users, "Multiple properties", "Rentals and offices with guest and tenant permissions."]] },
    { id: "cloud", title: "NetPilot Cloud", items: [[Cloud, "Encrypted storage", "Files encrypted in transit and at rest."], [Shield, "Verified backups", "Backups are only marked complete after checksum verification."], [Users, "Team folders", "Shared business folders with permissions and audit logs."]] },
  ];
  return (
    <div className="mx-auto max-w-7xl px-4 py-16 sm:px-6">
      <h1 className="text-4xl font-bold">Smart home, security & cloud</h1>
      <p className="mt-3 max-w-2xl text-lg text-slate-500">Add-on services managed from the same NetPilot account as your internet.</p>
      {blocks.map((b) => (
        <section key={b.id} id={b.id} className="mt-14 scroll-mt-20">
          <h2 className="text-2xl font-bold">{b.title}</h2>
          <div className="mt-6 grid gap-6 md:grid-cols-3">{b.items.map(([I, t, d]: any) => <div key={t} className="card p-6"><I className="h-6 w-6 text-electric-500" /><h3 className="mt-3 font-semibold">{t}</h3><p className="mt-1 text-sm text-slate-500">{d}</p></div>)}</div>
        </section>
      ))}
      <p className="mt-10 text-sm text-slate-500">NetPilot shows legitimate device and network information only. We never display browsing history or inspect encrypted traffic.</p>
      <div className="mt-6"><Button href="/join">Get started</Button></div>
    </div>
  );
}
