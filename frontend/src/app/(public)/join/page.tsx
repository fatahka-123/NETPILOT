"use client";
import { CUSTOMER_ROLES } from "@/lib/portals";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Alert, Button, Card, Field, Input, Select } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { homeFor, useAuth } from "@/lib/auth";
import { validKePhone } from "@/lib/format";

function JoinForm() {
  const sp = useSearchParams();
  const router = useRouter();
  const { register, user, loading: authLoading } = useAuth();
  // Already signed in? Don't start a new account: customers go to checkout for the chosen package, others home.
  useEffect(() => {
    if (authLoading || !user) return;
    const pkg = sp.get("package");
    router.replace(CUSTOMER_ROLES.includes(user.role) ? `/portal/subscribe${pkg ? `?package=${pkg}` : ""}` : homeFor(user));
  }, [authLoading, user, sp, router]);
  const [d, setD] = useState({ first_name: "", last_name: "", email: "", phone: "", password: "", customer_type: sp.get("type") === "business" ? "business" : "residential",
    referral_code: sp.get("ref") || "", accept_privacy: false, marketing_consent: false, language: "en" });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const set = (k: string, v: any) => setD((x) => ({ ...x, [k]: v }));

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const fe: Record<string, string> = {};
    if (!validKePhone(d.phone)) fe.phone = "Enter a valid Kenyan number, e.g. 0712345678.";
    if (d.password.length < 10) fe.password = "Use at least 10 characters.";
    if (!d.accept_privacy) fe.accept_privacy = "Please accept the privacy notice.";
    setErrors(fe);
    if (Object.keys(fe).length) return;
    setBusy(true);
    try {
      const u = await register(d);
      const pkg = sp.get("package");
      router.push(pkg ? `/portal/subscribe?package=${pkg}` : homeFor(u));
    } catch (err: any) {
      if (err instanceof ApiError && err.data && typeof err.data === "object") {
        const known = new Set(["first_name", "last_name", "email", "phone", "password", "accept_privacy", "customer_type", "referral_code"]);
        const fe: Record<string, string> = {};
        const general: string[] = [];
        for (const [k, v] of Object.entries(err.data) as [string, any][]) {
          const msg = Array.isArray(v) ? v.join(" ") : typeof v === "object" ? JSON.stringify(v) : String(v);
          if (known.has(k)) fe[k] = msg; else general.push(msg);
        }
        if (general.length) fe.general = general.join(" ");
        setErrors(Object.keys(fe).length ? fe : { general: err.message });
      } else setErrors({ general: err?.status === 429 ? "Too many attempts — please wait a minute and try again." : err.message || "Something went wrong. Please try again." });
    }
    setBusy(false);
  };

  return (
    <Card className="mx-auto max-w-xl" title="Create your NetPilot account" subtitle="Takes about a minute. You'll verify your phone by SMS.">
      <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2" noValidate>
        {errors.general && <Alert tone="error" className="sm:col-span-2">{errors.general}</Alert>}
        <Field label="First name" error={errors.first_name}><Input required value={d.first_name} onChange={(e) => set("first_name", e.target.value)} autoComplete="given-name" /></Field>
        <Field label="Last name" error={errors.last_name}><Input required value={d.last_name} onChange={(e) => set("last_name", e.target.value)} autoComplete="family-name" /></Field>
        <Field label="Email" error={errors.email}><Input type="email" required value={d.email} onChange={(e) => set("email", e.target.value)} autoComplete="email" /></Field>
        <Field label="Phone (M-Pesa)" error={errors.phone}><Input type="tel" required value={d.phone} onChange={(e) => set("phone", e.target.value)} placeholder="0712 345 678" autoComplete="tel" /></Field>
        <Field label="Password" error={errors.password} hint="At least 10 characters, not a common password, not your name or email, and not only numbers"><Input type="password" required value={d.password} onChange={(e) => set("password", e.target.value)} autoComplete="new-password" /></Field>
        <Field label="Account type"><Select value={d.customer_type} onChange={(e) => set("customer_type", e.target.value)} options={[{ value: "residential", label: "Home / individual" }, { value: "business", label: "Business" }, { value: "institutional", label: "School / institution" }]} /></Field>
        <Field label="Referral code (optional)" error={errors.referral_code}><Input value={d.referral_code} onChange={(e) => set("referral_code", e.target.value.toUpperCase())} /></Field>
        <Field label="Language"><Select value={d.language} onChange={(e) => set("language", e.target.value)} options={[{ value: "en", label: "English" }, { value: "sw", label: "Kiswahili" }]} /></Field>
        <label className="flex gap-2 text-sm sm:col-span-2"><input type="checkbox" checked={d.accept_privacy} onChange={(e) => set("accept_privacy", e.target.checked)} />
          <span>I agree to the <Link href="/privacy" className="link">privacy notice</Link> and terms of service.{errors.accept_privacy && <span className="block text-red-600">{errors.accept_privacy}</span>}</span></label>
        <label className="flex gap-2 text-sm sm:col-span-2"><input type="checkbox" checked={d.marketing_consent} onChange={(e) => set("marketing_consent", e.target.checked)} />Send me offers and news (optional)</label>
        <Button type="submit" loading={busy} className="sm:col-span-2">Create account</Button>
        <p className="text-center text-sm text-slate-500 sm:col-span-2">Already a customer? <Link href="/login" className="link">Sign in</Link></p>
      </form>
    </Card>
  );
}

export default function Join() {
  return <div className="px-4 py-16"><Suspense><JoinForm /></Suspense></div>;
}
