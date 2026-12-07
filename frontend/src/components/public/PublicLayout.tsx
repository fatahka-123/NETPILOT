"use client";
import { Menu, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { homeFor, useAuth } from "@/lib/auth";
import { Logo } from "../Logo";
import ThemeSwitcher from "../ThemeSwitcher";
import { Button } from "../ui";

const NAV = [
  { href: "/residential", label: "Home internet" }, { href: "/business-internet", label: "Business" },
  { href: "/packages", label: "Packages" }, { href: "/coverage", label: "Coverage" },
  { href: "/smart-home", label: "Smart home" }, { href: "/help", label: "Help" },
];

export default function PublicLayout({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  const [open, setOpen] = useState(false);
  const path = usePathname();
  useEffect(() => { setOpen(false); }, [path]);
  useEffect(() => { if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {}); }, []);
  return (
    <div className="flex min-h-screen flex-col bg-white dark:bg-navy-950">
      <header className="sticky top-0 z-30 bg-navy-800/95 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-7xl items-center gap-6 px-4 sm:px-6">
          <Link href="/" aria-label="NetPilot home"><Logo /></Link>
          <nav aria-label="Main" className="hidden flex-1 items-center gap-1 lg:flex">
            {NAV.map((n) => <Link key={n.href} href={n.href} aria-current={path === n.href ? "page" : undefined}
              className={`rounded-lg px-3 py-2 text-sm font-medium ${path === n.href ? "text-white" : "text-navy-100 hover:text-white"}`}>{n.label}</Link>)}
          </nav>
          <div className="ml-auto hidden items-center gap-2 lg:flex">
            <ThemeSwitcher onDark />
            {user ? <Button href={homeFor(user)} size="sm">My NetPilot</Button> : <>
              <Link href="/login" className="px-3 text-sm font-medium text-navy-100 hover:text-white">Sign in</Link>
              <Button href="/join" size="sm">Get connected</Button></>}
          </div>
          <div className="ml-auto lg:hidden"><ThemeSwitcher onDark /></div>
          <button className="text-white lg:hidden" aria-label={open ? "Close menu" : "Open menu"} onClick={() => setOpen(!open)}>{open ? <X /> : <Menu />}</button>
        </div>
        {open && (
          <nav aria-label="Mobile" className="space-y-1 border-t border-white/10 px-4 pb-4 pt-2 lg:hidden">
            {NAV.map((n) => <Link key={n.href} href={n.href} className="block rounded-lg px-3 py-2 text-navy-50 hover:bg-white/10">{n.label}</Link>)}
            <div className="flex gap-2 pt-2">{user ? <Button href={homeFor(user)} className="flex-1">My NetPilot</Button> : <><Button href="/login" variant="outline" className="flex-1">Sign in</Button><Button href="/join" className="flex-1">Get connected</Button></>}</div>
          </nav>
        )}
      </header>
      <main id="main" className="flex-1">{children}</main>
      <footer className="bg-navy-900 text-navy-100">
        <div className="mx-auto grid max-w-7xl gap-8 px-4 py-14 sm:grid-cols-2 sm:px-6 lg:grid-cols-5">
          <div className="lg:col-span-2">
            <Logo />
            <p className="mt-3 max-w-sm text-sm text-navy-200">Intelligent Connectivity. Smarter Living. Starlink-powered internet with M-Pesa payments, smart home, security, cloud and learning.</p>
          </div>
          {[
            ["Internet", [["Home internet", "/residential"], ["Business internet", "/business-internet"], ["Packages", "/packages"], ["Coverage", "/coverage"], ["Public Wi-Fi", "/coverage#hotspots"], ["Speed test", "/speedtest"]]],
            ["Ecosystem", [["Smart home & security", "/smart-home"], ["Academy", "/learn"], ["Marketplace", "/market"], ["Community", "/community"], ["Careers", "/careers"], ["Entertainment", "/play"]]],
            ["Company", [["About", "/about"], ["Partners & resellers", "/partners"], ["Help centre", "/help"], ["Network status", "/status"], ["Blog & announcements", "/blog"], ["Contact", "/contact"], ["FAQ", "/faq"], ["Privacy", "/privacy"]]],
          ].map(([h, links]: any) => (
            <div key={h}><p className="mb-3 text-sm font-semibold text-white">{h}</p>
              <ul className="space-y-2 text-sm">{links.map(([l, href]: string[]) => <li key={href}><Link href={href} className="hover:text-white">{l}</Link></li>)}</ul></div>
          ))}
        </div>
        <div className="border-t border-white/10 py-5 text-center text-xs text-navy-300">© {new Date().getFullYear()} NetPilot. Kenya. Services subject to coverage and applicable licensing.</div>
      </footer>
    </div>
  );
}
