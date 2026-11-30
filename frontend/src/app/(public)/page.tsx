"use client";
import { ArrowRight, BookOpen, Cloud, Gauge, GraduationCap, Headphones, Home, Lock, ShieldCheck, ShoppingBag, Smartphone, Users, Wallet, Wifi, Zap } from "lucide-react";
import Link from "next/link";
import CoverageChecker from "@/components/public/CoverageChecker";
import PackageCard from "@/components/public/PackageCard";
import { Button, Empty } from "@/components/ui";
import { useApi } from "@/lib/hooks";

const SERVICES = [
  { icon: Wifi, title: "Home & business internet", text: "Starlink-backed connectivity distributed over our own managed network.", href: "/residential" },
  { icon: Wallet, title: "M-Pesa payments", text: "Pay and renew in seconds with STK Push or Paybill — service activates automatically.", href: "/packages" },
  { icon: Home, title: "Smart home & Wi-Fi control", text: "See devices, set parental controls and bedtime schedules, share guest Wi-Fi by QR.", href: "/smart-home" },
  { icon: ShieldCheck, title: "Security & CCTV", text: "Professionally installed cameras and alarms with private, audited access.", href: "/smart-home#security" },
  { icon: Cloud, title: "Cloud storage & backup", text: "Encrypted storage for photos, documents and business files.", href: "/smart-home#cloud" },
  { icon: GraduationCap, title: "NetPilot Academy", text: "Digital skills courses from computer literacy to cybersecurity.", href: "/learn" },
  { icon: ShoppingBag, title: "Marketplace", text: "Routers, mesh kits, CCTV and trusted local tech professionals.", href: "/market" },
  { icon: Users, title: "Community & careers", text: "Local news, events, verified businesses and job opportunities.", href: "/community" },
];

export default function HomePage() {
  const { data: pk } = useApi<any>("/catalog/products/?category=internet&is_featured=true");
  const { data: all } = useApi<any>("/catalog/products/?category=internet&audience=residential");
  const { data: testimonials } = useApi<any>("/core/testimonials/");
  const featured = [...(pk?.results ?? []), ...(all?.results ?? [])].filter((p, i, a) => a.findIndex((x) => x.id === p.id) === i).slice(0, 3);
  return (
    <>
      <section className="relative overflow-hidden bg-navy-800 text-white">
        <div className="grid-bg absolute inset-0 opacity-40" aria-hidden />
        <div className="absolute -right-40 -top-40 h-[520px] w-[520px] rounded-full bg-electric-500/30 blur-3xl" aria-hidden />
        <div className="relative mx-auto grid max-w-7xl gap-12 px-4 py-20 sm:px-6 lg:grid-cols-2 lg:py-28">
          <div>
            <p className="mb-4 inline-flex items-center gap-2 rounded-full bg-white/10 px-3 py-1 text-sm text-electric-100"><Zap className="h-4 w-4" />Intelligent Connectivity. Smarter Living.</p>
            <h1 className="text-4xl font-extrabold leading-tight text-white sm:text-5xl lg:text-6xl">Reliable internet, and everything your connected life needs.</h1>
            <p className="mt-5 max-w-xl text-lg text-navy-100">Fast home and business internet with instant M-Pesa renewals, a self-service app, smart home control, security, cloud and learning — from one provider.</p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Button href="/packages" size="lg">See packages <ArrowRight className="h-4 w-4" /></Button>
              <Button href="/coverage" size="lg" variant="outline" className="!border-white/30 !bg-transparent !text-white hover:!bg-white/10">Check coverage</Button>
            </div>
          </div>
          <div className="card self-center p-6 text-slate-800 dark:text-slate-200">
            <h2 className="text-xl font-bold">Is NetPilot in your area?</h2>
            <p className="mb-4 mt-1 text-sm text-slate-500">Check in seconds — no account needed.</p>
            <CoverageChecker compact />
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-7xl px-4 py-20 sm:px-6">
        <div className="mb-10 flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
          <div><h2 className="text-3xl font-bold">Popular home packages</h2><p className="mt-2 text-slate-500">Monthly, weekly and daily options. No contracts.</p></div>
          <Link href="/packages" className="link">Compare all packages →</Link>
        </div>
        {featured.length ? <div className="grid gap-6 md:grid-cols-3">{featured.map((p) => <PackageCard key={p.id} p={p} />)}</div> : <Empty title="Packages are loading" />}
      </section>

      <section className="bg-slate-50 py-20 dark:bg-navy-900">
        <div className="mx-auto max-w-7xl px-4 sm:px-6">
          <h2 className="text-3xl font-bold">One account. A whole digital ecosystem.</h2>
          <p className="mt-2 max-w-2xl text-slate-500">Your NetPilot subscription is the foundation. Add the services you need, when you need them.</p>
          <div className="mt-10 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
            {SERVICES.map((s) => (
              <Link key={s.title} href={s.href} className="card group p-6 transition hover:-translate-y-0.5 hover:shadow-lg">
                <s.icon className="h-7 w-7 text-electric-500" />
                <h3 className="mt-4 font-semibold group-hover:text-electric-600">{s.title}</h3>
                <p className="mt-1 text-sm text-slate-500">{s.text}</p>
              </Link>
            ))}
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-7xl px-4 py-20 sm:px-6">
        <h2 className="text-center text-3xl font-bold">Getting connected is simple</h2>
        <div className="mt-12 grid gap-8 md:grid-cols-4">
          {[[Gauge, "Check coverage", "Confirm we serve your area."], [Smartphone, "Sign up online", "Choose a package and request installation."],
            [Headphones, "Professional install", "A technician installs and tests your connection."], [Lock, "Pay with M-Pesa", "Your service activates the moment payment is confirmed."]].map(([I, t, d]: any, i) => (
            <div key={t} className="text-center">
              <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-electric-50 text-electric-600 dark:bg-electric-500/10"><I className="h-6 w-6" /></div>
              <p className="mt-4 text-sm font-semibold text-electric-600">Step {i + 1}</p><h3 className="mt-1 font-semibold">{t}</h3><p className="mt-1 text-sm text-slate-500">{d}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="bg-slate-50 py-20 dark:bg-navy-900">
        <div className="mx-auto max-w-7xl px-4 sm:px-6">
          <h2 className="text-3xl font-bold">What customers say</h2>
          {testimonials?.results?.length ? (
            <div className="mt-8 grid gap-6 md:grid-cols-3">
              {testimonials.results.map((t: any) => (
                <figure key={t.id} className="card p-6"><blockquote className="text-slate-700 dark:text-slate-300">“{t.quote}”</blockquote>
                  <figcaption className="mt-4 text-sm font-semibold">{t.display_name}<span className="font-normal text-slate-500"> · {t.location}</span></figcaption></figure>
              ))}
            </div>
          ) : <p className="mt-4 text-slate-500">Testimonials from verified customers (published with their consent) will appear here.</p>}
        </div>
      </section>

      <section className="mx-auto max-w-7xl px-4 py-20 sm:px-6">
        <div className="card flex flex-col items-start justify-between gap-6 bg-gradient-to-br from-navy-800 to-navy-900 p-10 text-white md:flex-row md:items-center">
          <div><h2 className="text-2xl font-bold text-white">Run a shop, café or estate? Become a NetPilot partner.</h2>
            <p className="mt-2 text-navy-100">Host a public Wi-Fi hotspot or resell NetPilot and earn commission.</p></div>
          <div className="flex gap-3"><Button href="/partners">Partner programme</Button><Button href="/business-internet" variant="outline" className="!bg-transparent !text-white">Business internet</Button></div>
        </div>
        <p className="mt-6 flex items-center gap-2 text-sm text-slate-500"><BookOpen className="h-4 w-4" />Need help? Visit the <Link href="/help" className="link">Help Centre</Link> or check <Link href="/status" className="link">network status</Link>.</p>
      </section>
    </>
  );
}
