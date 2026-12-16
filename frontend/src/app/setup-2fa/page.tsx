"use client";
/** Staff must turn on 2-step sign-in before using NetPilot. Three steps: get an authenticator app, scan the code,
 *  type the 6-digit number. Afterwards every sign-in asks for the number from the app. */
import { QRCodeSVG } from "qrcode.react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { KeyRound, LogOut, ShieldCheck, Smartphone } from "lucide-react";
import { Logo } from "@/components/Logo";
import { Alert, Button, Field, Input } from "@/components/ui";
import { api, post } from "@/lib/api";
import { homeFor, useAuth } from "@/lib/auth";

function Setup() {
  const { user, loading, reload, logout } = useAuth();
  const router = useRouter();
  const sp = useSearchParams();
  const [uri, setUri] = useState("");
  const [code, setCode] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [showKey, setShowKey] = useState(false);

  const next = sp.get("next");
  const goOn = () => router.replace(next && next.startsWith("/") && !next.startsWith("//") ? next : user ? homeFor(user) : "/");

  useEffect(() => {
    if (loading) return;
    if (!user) { router.replace("/login?next=/setup-2fa"); return; }
    if (user.mfa_enabled) { goOn(); return; }
    api<{ otpauth_uri: string }>("/accounts/mfa/").then((d) => setUri(d.otpauth_uri)).catch((e) => setErr(e.message));
  }, [loading, user]); // eslint-disable-line react-hooks/exhaustive-deps

  const secret = (() => { try { return new URL(uri).searchParams.get("secret") || ""; } catch { return ""; } })();

  const confirm = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr("");
    try {
      await post("/accounts/mfa/", { code: code.replace(/\s/g, "") });
      await reload();
      goOn();
    } catch (x: any) {
      setErr(x?.data?.detail || "That code didn't match. Check the time on your phone is set automatically, then try the newest code.");
    }
    setBusy(false);
  };

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-50 p-4 dark:bg-navy-950">
      <div className="w-full max-w-lg space-y-5" data-testid="setup-2fa">
        <span className="dark:hidden"><Logo dark /></span><span className="hidden dark:inline"><Logo /></span>
        <div className="rounded-3xl bg-white p-6 shadow-xl ring-1 ring-slate-200 dark:bg-navy-900 dark:ring-white/10">
          <div className="flex items-center gap-3">
            <span className="grid h-11 w-11 place-items-center rounded-2xl bg-electric-500/10 text-electric-600"><ShieldCheck className="h-6 w-6" /></span>
            <div>
              <h1 className="text-xl font-semibold">Turn on 2-step sign-in</h1>
              <p className="text-sm text-slate-500">Required for all NetPilot staff. Takes about a minute, once.</p>
            </div>
          </div>
          <p className="mt-4 text-sm text-slate-600 dark:text-slate-300">
            Even if someone learns your password, they can&apos;t get in without the 6-digit number from your phone.
          </p>

          <ol className="mt-5 space-y-5">
            <li className="flex gap-3">
              <span className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-navy-900 text-sm font-semibold text-white dark:bg-white dark:text-navy-900">1</span>
              <div className="text-sm"><b>Install an authenticator app</b> on your phone: <i>Google Authenticator</i> or <i>Microsoft Authenticator</i> (free, Play Store / App Store).</div>
            </li>
            <li className="flex gap-3">
              <span className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-navy-900 text-sm font-semibold text-white dark:bg-white dark:text-navy-900">2</span>
              <div className="min-w-0 flex-1 text-sm">
                <b>In the app, tap + and scan this code.</b>
                <div className="mt-3 flex flex-wrap items-center gap-4">
                  <div className="rounded-2xl bg-white p-3 ring-1 ring-slate-200" data-testid="mfa-qr">
                    {uri ? <QRCodeSVG value={uri} size={168} /> : <div className="h-[168px] w-[168px] animate-pulse rounded-xl bg-slate-100" />}
                  </div>
                  <div className="min-w-0 flex-1 space-y-2 text-xs text-slate-500">
                    <p className="flex items-center gap-1.5"><Smartphone className="h-3.5 w-3.5" />Setting up on this same phone? Use the key instead.</p>
                    <button type="button" className="link inline-flex items-center gap-1" onClick={() => setShowKey(!showKey)}><KeyRound className="h-3.5 w-3.5" />{showKey ? "Hide key" : "Show key to type in"}</button>
                    {showKey && secret && <code className="block break-all rounded-lg bg-slate-100 p-2 font-mono text-[13px] text-slate-800 dark:bg-white/10 dark:text-slate-100" data-testid="mfa-key">{secret.replace(/(.{4})/g, "$1 ").trim()}</code>}
                    <p>Keep this key somewhere safe and private: it lets you set the app up again on a new phone.</p>
                  </div>
                </div>
              </div>
            </li>
            <li className="flex gap-3">
              <span className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-navy-900 text-sm font-semibold text-white dark:bg-white dark:text-navy-900">3</span>
              <form className="min-w-0 flex-1 space-y-3 text-sm" onSubmit={confirm}>
                <b>Type the 6-digit number the app shows.</b>
                {err && <Alert tone="error">{err}</Alert>}
                <Field label="Code from the app">
                  <Input value={code} onChange={(e) => setCode(e.target.value)} inputMode="numeric" autoComplete="one-time-code"
                    maxLength={7} placeholder="123 456" required data-testid="mfa-code" />
                </Field>
                <Button type="submit" loading={busy} disabled={!uri} className="w-full" data-testid="mfa-confirm">Turn on and continue</Button>
              </form>
            </li>
          </ol>
        </div>
        <div className="flex items-center justify-between text-xs text-slate-500">
          <span>Signed in as {user?.email}</span>
          <button className="inline-flex items-center gap-1 link" onClick={async () => { await logout(); router.replace("/login"); }}><LogOut className="h-3.5 w-3.5" />Sign out</button>
        </div>
      </div>
    </main>
  );
}

export default function SetupTwoFactorPage() {
  return <Suspense><Setup /></Suspense>;
}
