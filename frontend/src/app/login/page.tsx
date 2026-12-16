"use client";
import { canOpen } from "@/lib/portals";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Logo } from "@/components/Logo";
import ThemeSwitcher from "@/components/ThemeSwitcher";
import { Alert, Button, Field, Input } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { homeFor, useAuth } from "@/lib/auth";

function LoginForm() {
  const { login } = useAuth();
  const router = useRouter();
  const sp = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [mfa, setMfa] = useState("");
  const [needMfa, setNeedMfa] = useState(false);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [expired, setExpired] = useState(false);
  useEffect(() => {
    try { if (sessionStorage.getItem("netpilot.expired")) { setExpired(true); sessionStorage.removeItem("netpilot.expired"); } } catch { /* ignore */ }
  }, []);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr("");
    try {
      const u = await login(email, password, needMfa ? mfa : undefined);
      const next = sp.get("next");
      // Only go back to the page that asked for sign-in if this account may open it; otherwise its own portal.
      const target = next && next.startsWith("/") && !next.startsWith("//") && canOpen(next, u) ? next : homeFor(u);
      router.push(u.mfa_setup_required ? `/setup-2fa?next=${encodeURIComponent(target)}` : target);
    } catch (e: any) {
      if (e instanceof ApiError && e.data?.error === "mfa_required") { setNeedMfa(true); setErr(""); }
      else setErr(e.message);
    }
    setBusy(false);
  };

  return (
    <form onSubmit={submit} className="space-y-4">
      {expired && !err && <Alert tone="info">Your session has ended. Please sign in again to continue.</Alert>}
      {err && <Alert tone="error">{err}</Alert>}
      <Field label="Email"><Input type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
      <Field label="Password"><Input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
      {needMfa && <Field label="Authenticator code" hint="Open your authenticator app"><Input inputMode="numeric" autoComplete="one-time-code" maxLength={6} required value={mfa} onChange={(e) => setMfa(e.target.value)} autoFocus /></Field>}
      <Button type="submit" loading={busy} className="w-full">Sign in</Button>
      <div className="flex justify-between text-sm"><Link href="/forgot-password" className="link">Forgot password?</Link><Link href="/join" className="link">Create account</Link></div>
    </form>
  );
}

export default function LoginPage() {
  return (
    <div className="grid min-h-screen lg:grid-cols-2">
      <div className="relative hidden overflow-hidden bg-navy-800 p-12 lg:flex lg:flex-col lg:justify-between">
        <div className="grid-bg absolute inset-0 opacity-40" aria-hidden />
        <Link href="/" className="relative"><Logo /></Link>
        <div className="relative">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/brand/netpilot-mark-512.png" alt="NetPilot" width={112} height={112} className="mb-8 h-28 w-28 rounded-full shadow-2xl shadow-electric-500/20" />
          <h1 className="text-4xl font-bold text-white">Intelligent Connectivity.<br />Smarter Living.</h1>
          <p className="mt-4 max-w-md text-navy-100">One sign-in for your internet, payments, smart home, support and every NetPilot service — and for our team's operations portals.</p>
        </div>
        <p className="relative text-sm text-navy-200">Secure sign-in · two-factor authentication supported</p>
      </div>
      <div className="relative flex items-center justify-center p-6">
        <div className="absolute right-4 top-4"><ThemeSwitcher /></div>
        <div className="w-full max-w-sm">
          <Link href="/" className="mb-8 inline-block lg:hidden"><Logo dark /></Link>
          <h2 className="text-2xl font-bold">Sign in</h2>
          <p className="mb-6 mt-1 text-sm text-slate-500">Welcome back to NetPilot.</p>
          <Suspense><LoginForm /></Suspense>
        </div>
      </div>
    </div>
  );
}
