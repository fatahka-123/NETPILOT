import type { Metadata } from "next";
export const metadata: Metadata = { title: "About NetPilot", description: "NetPilot is an intelligent ISP and digital services platform built in Kenya." };

export default function About() {
  return (
    <div className="mx-auto max-w-3xl px-4 py-16 sm:px-6">
      <h1 className="text-4xl font-bold">About NetPilot</h1>
      <p className="mt-6 text-lg text-slate-600 dark:text-slate-300">NetPilot is an Internet Service Provider and digital services ecosystem. We combine satellite upstream capacity (Starlink) with our own managed MikroTik network to deliver dependable internet to homes, businesses, schools and public spaces.</p>
      <h2 className="mt-10 text-2xl font-bold">What makes us different</h2>
      <ul className="mt-4 list-disc space-y-2 pl-5 text-slate-600 dark:text-slate-300">
        <li>Transparency — a live network status page, an Internet Health Score and honest speed testing that separates Wi-Fi issues from network issues.</li>
        <li>Instant, automatic activation after confirmed M-Pesa payment — no waiting for an agent.</li>
        <li>Service protection — published service credits for qualifying outages.</li>
        <li>More than internet — smart home control, security, cloud backup, learning, a marketplace and community services.</li>
        <li>Privacy by design — aligned with the Kenya Data Protection Act, 2019. We never inspect your browsing content.</li>
      </ul>
      <h2 className="mt-10 text-2xl font-bold">Licensing</h2>
      <p className="mt-3 text-slate-600 dark:text-slate-300">Commercial services are offered subject to the applicable Communications Authority of Kenya licensing, upstream provider terms and data protection requirements.</p>
    </div>
  );
}
