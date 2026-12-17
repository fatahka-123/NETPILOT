"use client";
/**
 * Captive portal served to guests on NetPilot hotspots. The router redirects unauthenticated clients here with
 * ?mac=…&ip=…&link-login-only=… (MikroTik hotspot variables). After a voucher is issued, credentials are posted to
 * the router's login URL so the router itself grants access (FreeRADIUS authorises the voucher).
 */
import { CheckCircle2, Clock, Gift, KeyRound, Smartphone, Tv, Wifi } from "lucide-react";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import ThemeSwitcher from "@/components/ThemeSwitcher";
import { Alert, Button, Field, Input, Loading, Spinner, Secret } from "@/components/ui";
import { get, post } from "@/lib/api";
import { kes, validKePhone } from "@/lib/format";
import { usePoll } from "@/lib/hooks";

/** "30 min", "1 hour", "24 hours", "7 days" — from the package's purchased time. */
function duration(p: any) {
  const m = +p.duration_minutes || ({ hour: 60, day: 1440, week: 10080, month: 43200 } as Record<string, number>)[p.billing_period] || 0;
  if (!m) return p.billing_period;
  if (m < 60) return `${m} min`;
  if (m < 1440 || m % 1440) return `${m / 60} hour${m === 60 ? "" : "s"}`;
  return `${m / 1440} day${m === 1440 ? "" : "s"}`;
}

type Creds = { username: string; password: string; expires_at?: string; login_url?: string };

function RouterLogin({ creds, loginUrl, dst, network }: { creds: Creds; loginUrl?: string; dst?: string; network?: string }) {
  const form = useRef<HTMLFormElement>(null);
  const url = loginUrl || creds.login_url;
  useEffect(() => { if (url) setTimeout(() => form.current?.submit(), 1200); }, [url]);
  return (
    <div className="space-y-3 text-center">
      <CheckCircle2 className="mx-auto h-12 w-12 text-emerald-500" />
      <p className="text-lg font-semibold">{url ? "You're connected" : "Payment received — your code is ready"}</p>
      <div className="rounded-xl bg-slate-100 p-3 font-mono text-sm dark:bg-white/5">Code: <b>{creds.username}</b><br />Password: <Secret value={creds.password} /></div>
      {creds.expires_at && <p className="text-sm text-slate-500">Valid until {new Date(creds.expires_at).toLocaleString("en-KE")}</p>}
      <p className="text-xs text-slate-500">Save this code — you can use it to reconnect on this hotspot until it expires.</p>
      {url ? <form ref={form} method="post" action={url}><input type="hidden" name="username" value={creds.username} /><input type="hidden" name="password" value={creds.password} /><input type="hidden" name="dst" value={dst || (typeof window !== "undefined" ? window.location.origin : "")} /><Button type="submit" className="w-full">Continue to the internet</Button></form>
        : <Alert tone="info">To get online: join the <b>{network || "NetPilot Wi-Fi"}</b> network. When the sign-in page opens (or after you type <b>wifi.login</b> in your browser), choose <b>I have a voucher code</b> and enter the code above. It was also sent to you by SMS.</Alert>}
    </div>
  );
}

function Portal() {
  const { slug } = useParams<{ slug: string }>();
  const sp = useSearchParams();
  const mac = sp.get("mac") || "";
  const routerLogin = sp.get("link-login-only") || sp.get("link-login") || undefined;
  const [loc, setLoc] = useState<any>(null);
  const [err, setErr] = useState("");
  const [step, setStep] = useState<"choose" | "phone" | "otp" | "pay" | "waiting" | "voucher" | "done" | "tv" | "tvwait" | "tvdone">("choose");
  const [tv, setTv] = useState<any>({ device_mac: "", name: "" });
  const [pass, setPass] = useState<any>(null);
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [terms, setTerms] = useState(false);
  const [marketing, setMarketing] = useState(false);
  const [guest, setGuest] = useState("");
  const [pkg, setPkg] = useState<any>(null);
  const [purchase, setPurchase] = useState<any>(null);
  const [creds, setCreds] = useState<Creds | null>(null);
  const [busy, setBusy] = useState(false);
  const [intent, setIntent] = useState<"free" | "buy" | "tv">("buy");
  const [demoCode, setDemoCode] = useState("");
  const [tvMac, setTvMac] = useState("");

  useEffect(() => { get(`/hotspot/portal/${slug}/`).then(setLoc).catch((e) => setErr(e.message)); }, [slug]);

  usePoll(async () => {
    if (!purchase) return true;
    const s = await get(`/hotspot/portal/purchase/${purchase.purchase_id}/?token=${encodeURIComponent(purchase.token)}`).catch(() => null);
    if (!s) return false;
    if (s.voucher) {
      // On the venue Wi-Fi: sign in through NetPilot first so the package clock and device limit start properly,
      // then hand over to the router. Bought from elsewhere: just show the code; the time starts when it's first used.
      const fallback = { username: s.voucher.code, password: s.voucher.password };
      const started = routerLogin ? await post("/hotspot/portal/login/", { location: slug, code: s.voucher.code, mac }).catch(() => null) : null;
      setCreds(started || fallback); setStep("done"); return true;
    }
    if (s.payment_status === "review") { setErr("We received a different amount than the package price. Our team will check it and send your code by SMS."); setStep("pay"); setPurchase(null); return true; }
    if (["failed", "cancelled"].includes(s.status) || ["failed", "cancelled", "timeout"].includes(s.payment_status)) { setErr(/no money was taken/i.test(s.reason || "") ? s.reason : `${s.reason || "Payment was not completed."} No money was taken — you can try again.`); setStep("pay"); setPurchase(null); return true; }
    return false;
  }, 3000, step === "waiting");

  usePoll(async () => {
    if (!pass) return true;
    const s = await get(`/hotspot/portal/device-pass/?id=${pass.id}&token=${encodeURIComponent(pass.token)}`).catch(() => null);
    if (!s) return false;
    if (s.status === "active") { setPass({ ...pass, expires_at: s.expires_at }); setStep("tvdone"); return true; }
    if (["failed", "cancelled", "timeout"].includes(s.payment_status)) { setErr("Payment was not completed. No money was taken — you can try again."); setStep("tv"); setPass(null); return true; }
    return false;
  }, 3000, step === "tvwait");

  const run = async (fn: () => Promise<void>) => { setBusy(true); setErr(""); try { await fn(); } catch (e: any) { setErr(e.message); } setBusy(false); };

  if (!loc && !err) return <Loading />;
  if (!loc) return <div className="mx-auto max-w-md p-6"><Alert tone="error">{err || "Hotspot not found."}</Alert></div>;
  const color = loc.portal_color || "#1E7BFF";

  return (
    <main className="min-h-screen bg-slate-50 px-4 py-8 dark:bg-charcoal-900">
      <div className="mx-auto max-w-md">
        <div className="mb-2 flex justify-end"><ThemeSwitcher /></div>
        <div className="mb-6 text-center">
          {loc.portal_logo ? <img src={loc.portal_logo} alt="" className="mx-auto h-14" /> : <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl text-white" style={{ background: color }}><Wifi className="h-7 w-7" /></div>}
          <h1 className="mt-3 text-2xl font-bold">{loc.portal_title || `${loc.name} Wi-Fi`}</h1>
          <p className="text-sm text-slate-500">{loc.portal_welcome || "Fast Wi-Fi powered by NetPilot"}</p>
          {["offline", "maintenance"].includes(loc.status) && <Alert tone="warning" className="mt-3">This hotspot is currently {loc.status === "offline" ? "offline" : "under maintenance"}. Service may be unavailable.</Alert>}
        </div>
        <div className="card p-6">
          {err && <Alert tone="error" className="mb-4">{err}</Alert>}

          {step === "choose" && <div className="space-y-3">
            {loc.announcement && <Alert tone="info">{loc.announcement}</Alert>}
            {loc.advert_text && <div className="rounded-xl p-3 text-sm font-medium text-white" style={{ background: color }}>{loc.advert_text}</div>}
            <h2 className="font-semibold">Choose a package</h2>
            {loc.packages.map((p: any) => (
              <button key={p.id} onClick={() => { setPkg(p); setIntent("buy"); setStep(guest ? "pay" : "phone"); }} className={`relative flex w-full items-center justify-between overflow-hidden rounded-xl border p-4 text-left hover:border-electric-500 ${p.is_featured ? "border-2" : "border-slate-200 dark:border-white/10"}`} style={p.is_featured ? { borderColor: color } : undefined}>
                {p.is_featured && <span className="absolute right-0 top-0 rounded-bl-lg px-2 py-0.5 text-[11px] font-bold uppercase tracking-wide text-white" style={{ background: color }} data-testid="popular-ribbon">{p.popular_label || "Most popular"}</span>}
                <span><span className="block font-semibold">{p.name}</span>{p.tv_combo && loc.allow_device_pass && <span className="mb-0.5 flex items-center gap-1 text-xs font-medium" style={{ color }}><Tv className="h-3 w-3" />Phone + TV in one payment</span>}<span className="flex items-center gap-1 text-xs text-slate-500"><Clock className="h-3 w-3" />{duration(p)}{p.internet ? ` · up to ${+p.internet.download_mbps} Mbps` : ""}</span></span>
                <span className="text-lg font-bold" style={{ color }}>{kes(p.price)}</span>
              </button>))}
            {!loc.packages.length && <p className="text-sm text-slate-500">No packages configured for this location.</p>}
            {loc.free_minutes > 0 && <Button variant="outline" className="w-full" onClick={() => { setIntent("free"); setStep(guest ? "otp" : "phone"); }}><Gift className="h-4 w-4" />{loc.free_minutes} minutes free (once a day)</Button>}
            <Button variant="ghost" className="w-full" onClick={() => setStep("voucher")}><KeyRound className="h-4 w-4" />I have a voucher code</Button>
            {loc.allow_device_pass && loc.device_passes?.length > 0 && <Button variant="outline" className="w-full" onClick={() => { setIntent("tv"); setStep(guest ? "tv" : "phone"); }}><Tv className="h-4 w-4" />Connect a smart TV or decoder</Button>}
          </div>}

          {step === "tv" && <div className="space-y-3">
            <h2 className="font-semibold">Connect a TV or decoder</h2>
            <p className="text-sm text-slate-500">Devices without a browser can't use this page. Pay for a pass and the device connects by itself until the time is up. Find its MAC address in the TV's Settings → Network → About.</p>
            <Field label="Device MAC address"><Input value={tv.device_mac} onChange={(e) => setTv({ ...tv, device_mac: e.target.value })} placeholder="AA:BB:CC:11:22:33" /></Field>
            <Field label="Name (optional)"><Input value={tv.name} onChange={(e) => setTv({ ...tv, name: e.target.value })} placeholder="Living room TV" /></Field>
            {loc.device_passes.map((p: any) => (
              <button key={p.id} disabled={busy} onClick={() => run(async () => { const r = await post("/hotspot/portal/device-pass/", { location: slug, package: p.id, phone, guest_token: guest, ...tv }); setPass(r); setStep("tvwait"); })}
                className="flex w-full items-center justify-between rounded-xl border border-slate-200 p-4 text-left hover:border-electric-500 dark:border-white/10">
                <span><span className="block font-semibold">{p.name}</span><span className="text-xs text-slate-500">{duration(p)}</span></span><span className="text-lg font-bold" style={{ color }}>{kes(p.price)}</span>
              </button>))}
            <Button variant="ghost" className="w-full" onClick={() => setStep("choose")}>Back</Button>
          </div>}
          {step === "tvwait" && <div className="space-y-3 text-center"><Spinner /><p className="font-semibold">Check your phone</p><p className="text-sm text-slate-500">Enter your M-Pesa PIN. The device connects as soon as the payment is confirmed.</p></div>}
          {step === "tvdone" && pass && <div className="space-y-2 text-center"><CheckCircle2 className="mx-auto h-12 w-12 text-emerald-500" /><p className="text-lg font-semibold">Your device is connected</p>
            {pass.expires_at && <p className="text-sm text-slate-500">Until {new Date(pass.expires_at).toLocaleString("en-KE")}. Restart the TV's Wi-Fi if it doesn't connect within a minute.</p>}</div>}

          {step === "phone" && <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (!validKePhone(phone)) return setErr("Enter a valid phone number, e.g. 0712345678."); run(async () => { const r = await post("/hotspot/portal/otp/", { phone, accept_terms: terms }); setDemoCode(r.demo_code || ""); setStep("otp"); }); }}>
            <h2 className="font-semibold">Verify your phone</h2>
            <Field label="Phone number"><Input type="tel" value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="0712 345 678" autoComplete="tel" required /></Field>
            <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={terms} onChange={(e) => setTerms(e.target.checked)} required /><span>I accept the <a className="link" href={loc.terms_url || "/privacy"} target="_blank">terms of use</a> and privacy notice.</span></label>
            <p className="text-xs text-slate-500">{loc.privacy_notice}</p>
            <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={marketing} onChange={(e) => setMarketing(e.target.checked)} /><span>Send me NetPilot offers by SMS (optional)</span></label>
            <Button type="submit" className="w-full" loading={busy}>Send code</Button>
            <Button type="button" variant="ghost" className="w-full" onClick={() => setStep("choose")}>Back</Button>
          </form>}

          {step === "otp" && <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); run(async () => {
            let token = guest;
            if (!token) { const r = await post("/hotspot/portal/verify/", { phone, code, location: slug, marketing_consent: marketing }); token = r.guest_token; setGuest(token); }
            if (intent === "free") { setCreds(await post("/hotspot/portal/free/", { location: slug, guest_token: token, mac })); setStep("done"); } else setStep(intent === "tv" ? "tv" : "pay");
          }); }}>
            <h2 className="font-semibold">{guest ? "Confirm free access" : "Enter the code we sent by SMS"}</h2>
            {!guest && demoCode && <Alert tone="warning"><b>Demo mode</b> — no SMS was sent. Your code is <b className="font-mono">{demoCode}</b>.</Alert>}
            {!guest && <Field label="6-digit code"><Input inputMode="numeric" maxLength={6} value={code} onChange={(e) => setCode(e.target.value)} required /></Field>}
            <Button type="submit" className="w-full" loading={busy}>{intent === "free" ? "Get free access" : "Continue"}</Button>
          </form>}

          {step === "pay" && pkg && <div className="space-y-3">
            <h2 className="font-semibold">{pkg.name} — {kes(pkg.price)}</h2>
            <p className="text-sm text-slate-500">You'll get an M-Pesa prompt on {phone}. Enter your PIN to pay. Access starts only after Safaricom confirms the payment.</p>
            {pkg.tv_combo && loc.allow_device_pass && <Field label="Add your TV (optional)" hint="TV's MAC address: Settings → Network → About. The TV and this phone end at the same time. Skip it if you have no TV.">
              <Input value={tvMac} onChange={(e) => setTvMac(e.target.value)} placeholder="AA:BB:CC:11:22:33" data-testid="combo-tv-mac" /></Field>}
            <Button className="w-full" loading={busy} onClick={() => run(async () => { const r = await post("/hotspot/portal/purchase/", { location: slug, package: pkg.id, phone, mac, guest_token: guest, ...(pkg.tv_combo && tvMac.trim() ? { tv_mac: tvMac.trim() } : {}) }); if (r.payment_status === "failed") throw new Error(r.message || "Could not start payment."); setPurchase(r); setStep("waiting"); })}><Smartphone className="h-4 w-4" />Pay with M-Pesa</Button>
            <Button variant="ghost" className="w-full" onClick={() => setStep("choose")}>Choose another package</Button>
          </div>}

          {step === "waiting" && <div className="space-y-4 text-center">
            <Spinner /><p className="font-semibold">Check your phone</p><p className="text-sm text-slate-500">Enter your M-Pesa PIN to complete payment. This page updates automatically.</p>
            {purchase?.environment === "sandbox" && !/708374149$/.test(phone.replace(/\s/g, "")) && <Alert tone="warning" className="text-left"><b>Test mode:</b> M-Pesa is connected to Safaricom's test system, which does not send prompts to real phones. This works for real customers once the live paybill is connected.</Alert>}
            <p className="text-xs text-slate-500">No prompt after a minute? Make sure your phone is on and unlocked and close any open M-Pesa menu. If M-Pesa doesn't answer within about two minutes, this page will let you try again — no money is taken.</p>
            {purchase?.demo && <Alert tone="warning"><b>Demo mode</b> — no real STK prompt was sent.<span className="mt-2 flex gap-2"><Button size="sm" onClick={() => post(`/hotspot/portal/purchase/${purchase.purchase_id}/simulate/`, { success: true, token: purchase.token })}>Simulate success</Button><Button size="sm" variant="outline" onClick={() => post(`/hotspot/portal/purchase/${purchase.purchase_id}/simulate/`, { success: false, token: purchase.token })}>Simulate cancel</Button></span></Alert>}
          </div>}

          {step === "voucher" && <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); run(async () => { setCreds(await post("/hotspot/portal/login/", { location: slug, code: code.trim().toUpperCase(), mac })); setStep("done"); }); }}>
            <h2 className="font-semibold">Use a voucher</h2>
            <Field label="Voucher code"><Input value={code} onChange={(e) => setCode(e.target.value)} autoCapitalize="characters" required /></Field>
            <Button type="submit" className="w-full" loading={busy}>Connect</Button>
            <Button type="button" variant="ghost" className="w-full" onClick={() => setStep("choose")}>Back</Button>
          </form>}

          {step === "done" && creds && <RouterLogin creds={creds} loginUrl={routerLogin} dst={sp.get("dst") || undefined} network={loc.portal_title || `${loc.name} Wi-Fi`} />}
        </div>
        {!routerLogin && step === "choose" && <p className="mt-4 rounded-xl bg-white/70 p-3 text-center text-xs text-slate-600 dark:bg-white/5 dark:text-slate-300">Connected to the Wi-Fi but this page didn't open by itself? Type <b>wifi.login</b> in your browser, or scan the QR code at the counter.</p>}
        {(loc.help_phone || loc.help_note) && <p className="mt-4 rounded-xl bg-white/70 p-3 text-center text-sm dark:bg-white/5">Need help? {loc.help_phone && <a className="link font-semibold" href={`tel:${loc.help_phone}`}>{loc.help_phone}</a>} {loc.help_note}</p>}
        {loc.social_links && Object.keys(loc.social_links).length > 0 && <p className="mt-3 flex justify-center gap-3 text-xs">{Object.entries(loc.social_links).filter(([, u]) => typeof u === "string" && /^https:\/\//.test(u as string)).map(([k, u]) => <a key={k} className="link capitalize" href={u as string} target="_blank" rel="noreferrer noopener">{k}</a>)}</p>}
        <p className="mt-6 text-center text-xs text-slate-500">{loc.address} · Help: <a className="link" href="/help">netpilot.co.ke/help</a> · <a className="link" href="/info/buy-voucher">How to buy</a> · <a className="link" href="/info/terms">Terms</a> · <a className="link" href="/login">Customer login</a></p>
      </div>
    </main>
  );
}

export default function WifiPortal() { return <Suspense fallback={<Loading />}><Portal /></Suspense>; }
