"use client";
import Link from "next/link";
import { useState } from "react";
import { Logo } from "@/components/Logo";
import { Alert, Button, Field, Input } from "@/components/ui";
import { post } from "@/lib/api";

export default function Forgot() {
  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [ident, setIdent] = useState("");
  const [code, setCode] = useState("");
  const [pw, setPw] = useState("");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <div className="flex min-h-screen items-center justify-center p-6">
      <div className="card w-full max-w-sm p-6">
        <Link href="/" className="mb-6 inline-block"><Logo dark /></Link>
        <h1 className="text-xl font-bold">Reset your password</h1>
        {err && <Alert tone="error" className="mt-4">{err}</Alert>}
        {msg && <Alert tone="success" className="mt-4">{msg}</Alert>}
        {step === 1 && <form className="mt-4 space-y-4" onSubmit={async (e) => {
          e.preventDefault(); setBusy(true); setErr("");
          try { const r = await post("/accounts/password-reset/", { identifier: ident }); setMsg(r.detail); setStep(2); } catch (x: any) { setErr(x.message); }
          setBusy(false);
        }}>
          <Field label="Email or phone"><Input required value={ident} onChange={(e) => setIdent(e.target.value)} /></Field>
          <Button type="submit" loading={busy} className="w-full">Send reset code</Button>
        </form>}
        {step === 2 && <form className="mt-4 space-y-4" onSubmit={async (e) => {
          e.preventDefault(); setBusy(true); setErr(""); setMsg("");
          try { await post("/accounts/password-reset/confirm/", { identifier: ident, code, new_password: pw }); setStep(3); } catch (x: any) { setErr(x.message); }
          setBusy(false);
        }}>
          <Field label="6-digit code"><Input inputMode="numeric" maxLength={6} required value={code} onChange={(e) => setCode(e.target.value)} /></Field>
          <Field label="New password" hint="At least 10 characters"><Input type="password" required value={pw} onChange={(e) => setPw(e.target.value)} autoComplete="new-password" /></Field>
          <Button type="submit" loading={busy} className="w-full">Set new password</Button>
        </form>}
        {step === 3 && <div className="mt-4 space-y-4"><Alert tone="success">Password updated. All other sessions were signed out.</Alert><Button href="/login" className="w-full">Sign in</Button></div>}
      </div>
    </div>
  );
}
