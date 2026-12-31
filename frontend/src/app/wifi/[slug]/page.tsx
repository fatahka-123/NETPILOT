"use client";
/**
 * Captive portal served to guests on NetPilot hotspots. The router redirects unauthenticated clients here with
 * ?mac=…&ip=…&link-login-only=… (MikroTik hotspot variables). After a voucher is issued, credentials are posted to
 * the router's login URL so the router itself grants access (FreeRADIUS authorises the voucher).
 *
 * Layout: tabs (Plans · Voucher · Reconnect · Loyalty), package cards in two columns, a phone dialog to pay,
 * "Move my plan here" and "Connect a TV" buttons under the plans. Package speeds are never shown (the API doesn't send them).
 */
import "@fontsource/jetbrains-mono/400.css";
import "@fontsource/jetbrains-mono/700.css";
import "@fontsource/jetbrains-mono/800.css";
import { ArrowLeft, CheckCircle2, Clock, Gift, LayoutGrid, Loader2, MonitorSmartphone, RotateCw, Star, Ticket, Tv, Wifi, X } from "lucide-react";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { get, post } from "@/lib/api";
import { dt, kes, validKePhone } from "@/lib/format";
import { usePoll } from "@/lib/hooks";

/** "30 Minutes", "1 Hour 30 Minutes", "1 Day", "7 Days", "1 Month" — from the package's purchased time. */
function duration(p: any) {
  const m = +p.duration_minutes || ({ hour: 60, day: 1440, week: 10080, month: 43200 } as Record<string, number>)[p.billing_period] || 0;
  if (!m) return p.billing_period || "";
  const unit = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;
  if (m % 43200 === 0) return unit(m / 43200, "Month");
  if (m % 1440 === 0) return unit(m / 1440, "Day");
  const h = Math.floor(m / 60), r = m % 60;
  return [h ? unit(h, "Hour") : "", r ? unit(r, "Minute") : ""].filter(Boolean).join(" ");
}
const left = (s?: number | null) => (s == null ? "Starts when you connect" : s >= 86400 ? `${Math.floor(s / 86400)}d ${Math.floor((s % 86400) / 3600)}h left` : `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m left`);
/** The TV's pairing code is its MAC without the colons, in three groups: A45E-6012-3B7C. */
const tvCode = (mac: string) => mac.replace(/[^0-9a-f]/gi, "").toUpperCase().replace(/(.{4})(?=.)/g, "$1-");
const codeToMac = (code: string) => { const h = code.replace(/[^0-9a-f]/gi, "").toUpperCase(); return h.length === 12 ? h.replace(/(..)(?=.)/g, "$1:") : ""; };

/** "code: Invalid or expired voucher." → "Invalid or expired voucher." */
const plain = (e: any) => String(e?.message || e || "Something went wrong.").replace(/^[a-z_]+: /, "");
/** The hotspot's own terms page (Hotspot → Locations → Terms URL) when it is a secure link, else NetPilot's. */
let termsHref = "/info/terms";
const GUEST_KEY = "np-wifi-guest";
const loadGuest = () => { try { const g = JSON.parse(localStorage.getItem(GUEST_KEY) || "null"); return g && g.until > Date.now() ? g : null; } catch { return null; } };
const saveGuest = (g: { token: string; phone: string } | null) => { try { if (g) localStorage.setItem(GUEST_KEY, JSON.stringify({ ...g, until: Date.now() + 23 * 3600e3 })); else localStorage.removeItem(GUEST_KEY); } catch { /* private mode */ } };

/** A payment in progress survives the sign-in window closing or reloading while the customer enters their PIN. */
const pendingKey = (slug: string) => `np-wifi-pending-${slug}`;
const loadPending = (slug: string) => { try { const p = JSON.parse(localStorage.getItem(pendingKey(slug)) || "null"); return p && p.until > Date.now() ? p : null; } catch { return null; } };
const savePending = (slug: string, p: any | null) => { try { if (p) localStorage.setItem(pendingKey(slug), JSON.stringify({ ...p, until: Date.now() + 15 * 60e3 })); else localStorage.removeItem(pendingKey(slug)); } catch { /* private mode */ } };

type Creds = { username: string; password: string; expires_at?: string; login_url?: string };

/* ------------------------------------------------------------------ small building blocks (light, fixed palette) */
function Pill({ children, onClick, disabled, busy, variant = "primary", color, type = "button", testid, className = "" }: {
  children: ReactNode; onClick?: () => void; disabled?: boolean; busy?: boolean; variant?: "primary" | "ghost" | "dark"; color: string;
  type?: "button" | "submit"; testid?: string; className?: string;
}) {
  const style = variant === "primary" ? { backgroundColor: color, backgroundImage: `linear-gradient(100deg, color-mix(in srgb, ${color} 55%, white), ${color})` } : undefined;
  return (
    <button type={type} onClick={onClick} disabled={disabled || busy} data-testid={testid} style={style}
      className={`flex h-11 w-full items-center justify-center gap-2 rounded-full px-4 text-[13.6px] font-bold transition active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-50 ${
        variant === "primary" ? "text-white shadow-sm hover:brightness-105" : variant === "dark" ? "border border-white/15 bg-transparent text-slate-200 hover:bg-white/5" : "text-slate-600 hover:bg-slate-100"} ${className}`}>
      {busy && <Loader2 className="h-4 w-4 animate-spin" />}{children}
    </button>
  );
}
function TextInput({ dark, ...p }: React.InputHTMLAttributes<HTMLInputElement> & { dark?: boolean }) {
  return <input {...p} className={`h-12 w-full rounded-xl px-3.5 text-[14px] outline-none transition focus:ring-2 ${dark
    ? "border border-white/15 bg-white/10 text-white placeholder:text-slate-400 focus:ring-sky-400/60"
    : "border border-slate-900/10 bg-slate-100 text-slate-900 placeholder:text-slate-400 focus:bg-white focus:ring-sky-400/50"} ${p.className || ""}`} />;
}
function Note({ tone, children }: { tone: "error" | "info" | "warn" | "ok"; children: ReactNode }) {
  const c = { error: "border-rose-200 bg-rose-50 text-rose-700", info: "border-sky-200 bg-sky-50 text-sky-800", warn: "border-amber-200 bg-amber-50 text-amber-800", ok: "border-emerald-200 bg-emerald-50 text-emerald-800" }[tone];
  return <div role={tone === "error" ? "alert" : undefined} className={`rounded-xl border px-3.5 py-2.5 text-[13px] leading-relaxed ${c}`}>{children}</div>;
}
function Dialog({ title, onClose, children, testid }: { title?: string; onClose: () => void; children: ReactNode; testid?: string }) {
  useEffect(() => { const k = (e: KeyboardEvent) => e.key === "Escape" && onClose(); window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/55 p-4 backdrop-blur-[2px]" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div role="dialog" aria-modal="true" aria-label={title} data-testid={testid}
        className="relative max-h-[90vh] w-full max-w-[400px] overflow-y-auto rounded-2xl bg-[#1e2a4a] p-6 text-slate-200 shadow-2xl ring-1 ring-white/10">
        <button type="button" aria-label="Close" onClick={onClose} className="absolute right-3 top-3 rounded-full p-1.5 text-slate-400 hover:bg-white/10 hover:text-white"><X className="h-4 w-4" /></button>
        {title && <h2 className="mb-4 pr-6 text-center text-[17px] font-bold text-white">{title}</h2>}
        {children}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ "you're connected" */
function Connected({ creds, loginUrl, dst, network, color }: { creds: Creds; loginUrl?: string; dst?: string; network?: string; color: string }) {
  const form = useRef<HTMLFormElement>(null);
  const url = loginUrl || creds.login_url;
  const [shown, setShown] = useState(false);
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (!url) return;
    const go = setTimeout(() => form.current?.submit(), 1200);
    const late = setTimeout(() => setSlow(true), 8000);
    return () => { clearTimeout(go); clearTimeout(late); };
  }, [url]);
  return (
    <div className="space-y-4 text-center" data-testid="connected">
      {url ? <Loader2 className="mx-auto h-12 w-12 animate-spin text-emerald-500" /> : <CheckCircle2 className="mx-auto h-14 w-14 text-emerald-500" />}
      <p className="text-lg font-bold text-slate-900">{url ? "Payment confirmed — connecting you…" : "Payment received — your code is ready"}</p>
      {url && <p className="-mt-2 text-[13px] text-slate-500">The internet switches on in a moment.{slow && <> Nothing happening? <button type="button" className="font-bold underline" style={{ color }} onClick={() => form.current?.submit()} data-testid="connect-now">Connect now</button></>}</p>}
      <div className="rounded-xl border border-slate-900/10 bg-slate-100 p-3.5 text-[14px] text-slate-800">
        Code: <b className="tracking-wider">{creds.username}</b><br />
        Password: <b className="tracking-wider">{shown ? creds.password : "••••••"}</b> <button type="button" className="ml-1 text-xs font-bold underline" style={{ color }} onClick={() => setShown(!shown)}>{shown ? "Hide" : "Show"}</button>
      </div>
      {creds.expires_at && <p className="text-[13px] text-slate-500">Valid until {dt(creds.expires_at)}</p>}
      <p className="text-xs text-slate-500">Save this code — you can use it to reconnect on this hotspot until it expires.</p>
      {url ? <form ref={form} method="post" action={url}><input type="hidden" name="username" value={creds.username} /><input type="hidden" name="password" value={creds.password} /><input type="hidden" name="dst" value={dst || (typeof window !== "undefined" ? window.location.origin : "")} /><Pill type="submit" color={color}>Continue to the internet</Pill></form>
        : <Note tone="info">To get online: join the <b>{network || "NetPilot Wi-Fi"}</b> network. When the sign-in page opens (or after you type <b>wifi.login</b> in your browser), open the <b>Voucher</b> tab and enter the code above.</Note>}
    </div>
  );
}

/* ------------------------------------------------------------------ phone check (SMS code), shared by every dialog */
/** Proves a number is the customer's without an SMS: the M-Pesa code from Safaricom's payment SMS (only the payer has it). */
function PhoneCheck({ dark, color, onDone, cta, intro }: { dark?: boolean; color: string; onDone: (g: { token: string; phone: string }) => void; cta: string; intro?: string }) {
  const [phone, setPhone] = useState("");
  const [receipt, setReceipt] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const verify = async () => {
    if (!validKePhone(phone)) return setErr("Enter a valid phone number, e.g. 0712345678.");
    if (receipt.replace(/[^A-Za-z0-9]/g, "").length < 8) return setErr("Enter the M-Pesa code from your payment SMS, e.g. SLK4ABC123.");
    setBusy(true); setErr("");
    try { const r = await post("/hotspot/portal/verify/", { phone, receipt, location: window.location.pathname.split("/")[2] || "" }); const g = { token: r.guest_token, phone }; saveGuest(g); onDone(g); } catch (e: any) { setErr(plain(e)); }
    setBusy(false);
  };
  const muted = dark ? "text-slate-400" : "text-slate-500";
  return (
    <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); verify(); }}>
      {intro && <p className={`text-[13px] leading-relaxed ${muted}`}>{intro}</p>}
      {err && <Note tone="error">{err}</Note>}
      <TextInput dark={dark} type="tel" inputMode="tel" autoComplete="tel" aria-label="Phone number" placeholder="Phone you paid with, 07XXXXXXXX" value={phone} onChange={(e) => setPhone(e.target.value)} autoFocus data-testid="phone" />
      <TextInput dark={dark} aria-label="M-Pesa code" placeholder="M-Pesa code from the payment SMS" autoCapitalize="characters" autoComplete="off" value={receipt} onChange={(e) => setReceipt(e.target.value.toUpperCase())} data-testid="receipt" />
      <Pill type="submit" busy={busy} color={color} testid="phone-continue">{cta}</Pill>
    </form>
  );
}

/** Phone number for the M-Pesa prompt (no SMS code: only the phone's owner can enter the M-Pesa PIN). */
function PayPhone({ color, phone, setPhone, terms, setTerms }: { color: string; phone: string; setPhone: (v: string) => void; terms: boolean; setTerms: (v: boolean) => void }) {
  return <>
    <TextInput dark type="tel" inputMode="tel" autoComplete="tel" aria-label="Phone number" placeholder="M-Pesa number, 07XXXXXXXX" value={phone} onChange={(e) => setPhone(e.target.value)} autoFocus data-testid="phone" />
    <label className="flex items-start gap-2 text-[12px] text-slate-400"><input type="checkbox" className="mt-0.5" checked={terms} onChange={(e) => setTerms(e.target.checked)} data-testid="terms" /><span>I accept the <a className="underline" href={termsHref} target="_blank" rel="noreferrer noopener">terms of use</a> and privacy notice.</span></label>
  </>;
}

/* ------------------------------------------------------------------ the page */
function Portal() {
  const { slug } = useParams<{ slug: string }>();
  const sp = useSearchParams();
  const mac = sp.get("mac") || "";
  const routerLogin = sp.get("link-login-only") || sp.get("link-login") || undefined;
  const [loc, setLoc] = useState<any>(null);
  const [loadErr, setLoadErr] = useState("");
  const [tab, setTab] = useState<"plans" | "voucher" | "reconnect" | "loyalty">("plans");
  const [guest, setGuestState] = useState<{ token: string; phone: string } | null>(null);
  const [me, setMe] = useState<any>(null);
  const [creds, setCreds] = useState<Creds | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  // dialogs
  const [buy, setBuy] = useState<any>(null);            // package being bought
  const [buyStage, setBuyStage] = useState<"phone" | "pay" | "waiting">("phone");
  const [purchase, setPurchase] = useState<any>(null);
  const [tvMac, setTvMac] = useState("");
  const [payPhone, setPayPhone] = useState("");
  const [terms, setTerms] = useState(true);
  const [tvOpen, setTvOpen] = useState(false);
  const [moveOpen, setMoveOpen] = useState(false);
  const [code, setCode] = useState("");
  // Scanned a printed card: its QR opens this page with the code filled in. The customer still taps Redeem & Connect,
  // so scanning a card by mistake never starts its time.
  const scanned = (sp.get("code") || "").replace(/[^A-Za-z0-9]/g, "").slice(0, 16);
  useEffect(() => { if (scanned) { setCode(scanned); setTab("voucher"); } }, [scanned]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { get(`/hotspot/portal/${slug}/`).then(setLoc).catch((e) => setLoadErr(e.message)); setGuestState(loadGuest()); }, [slug]);
  // The window closed or reloaded while the customer was paying: carry on waiting for that payment (never ask twice).
  useEffect(() => {
    if (!loc) return;
    const p = loadPending(slug);
    if (!p) return;
    setBuy((loc.packages || []).find((x: any) => x.id === p.buy?.id) || p.buy); setPurchase(p.purchase); setBuyStage("waiting");
  }, [loc, slug]);
  const [waited, setWaited] = useState(0);
  useEffect(() => {
    if (!purchase) { setWaited(0); return; }
    const t0 = purchase.started_at || Date.now();
    const i = setInterval(() => setWaited(Math.round((Date.now() - t0) / 1000)), 1000);
    return () => clearInterval(i);
  }, [purchase]);
  const color = loc?.portal_color || "#0EA5E9";
  termsHref = /^https:\/\//.test(loc?.terms_url || "") ? loc.terms_url : "/info/terms";

  const refreshMe = useCallback(async (g = guest) => {
    if (!g) return null;
    try { const r = await post("/hotspot/portal/me/", { location: slug, guest_token: g.token }); setMe(r); return r; }
    catch { saveGuest(null); setGuestState(null); setMe(null); return null; }  // token expired: ask for the SMS code again
  }, [guest, slug]);
  useEffect(() => { if (guest && (tab === "reconnect" || tab === "loyalty" || tvOpen || moveOpen)) refreshMe(); }, [guest, tab, tvOpen, moveOpen]); // eslint-disable-line react-hooks/exhaustive-deps
  const setGuest = (g: { token: string; phone: string }) => { setGuestState(g); refreshMe(g); };

  const run = async (fn: () => Promise<void>) => { setBusy(true); setErr(""); try { await fn(); } catch (e: any) { setErr(plain(e)); } setBusy(false); };

  usePoll(async () => {
    if (!purchase) return true;
    const s = await get(`/hotspot/portal/purchase/${purchase.purchase_id}/?token=${encodeURIComponent(purchase.token)}`).catch(() => null);
    if (!s) return false;
    if (s.voucher) {
      // On the venue Wi-Fi: sign in through NetPilot first so the package clock and device limit start properly,
      // then hand over to the router. Bought from elsewhere: just show the code; the time starts when it's first used.
      const fallback = { username: s.voucher.code, password: s.voucher.password };
      const started = routerLogin ? await post("/hotspot/portal/login/", { location: slug, code: s.voucher.code, mac }).catch(() => null) : null;
      if (s.guest_token) { const g = { token: s.guest_token, phone: s.phone || purchase.phone }; saveGuest(g); setGuestState(g); }
      savePending(slug, null); setCreds(started || fallback); setBuy(null); setPurchase(null); return true;
    }
    if (s.payment_status === "review" || ["failed", "cancelled"].includes(s.status) || ["failed", "cancelled", "timeout"].includes(s.payment_status)) savePending(slug, null);
    if (s.payment_status === "review") { setErr("We received a different amount than the package price. Our team will check it; then enter your M-Pesa code under Voucher to get online."); setBuyStage("pay"); setPurchase(null); return true; }
    if (["failed", "cancelled"].includes(s.status) || ["failed", "cancelled", "timeout"].includes(s.payment_status)) { setErr(/no money was taken/i.test(s.reason || "") ? s.reason : `${s.reason || "Payment was not completed."} No money was taken — you can try again.`); setBuyStage("pay"); setPurchase(null); return true; }
    return false;
  }, 3000, !!purchase);

  if (!loc && !loadErr) return <Shell><div className="flex justify-center py-24"><Loader2 className="h-8 w-8 animate-spin text-sky-600" /></div></Shell>;
  if (!loc) return <Shell><div className="mx-auto max-w-md pt-16"><Note tone="error">{loadErr || "Hotspot not found."}</Note></div></Shell>;

  const openBuy = (p: any) => { setErr(""); setTvMac(""); setBuy(p); setBuyStage("pay"); if (guest && !payPhone) setPayPhone(guest.phone); };
  const pay = () => run(async () => {
    if (!validKePhone(payPhone)) throw new Error("Enter your M-Pesa phone number, e.g. 0712345678.");
    if (!terms) throw new Error("Please accept the terms of use to continue.");
    const r = await post("/hotspot/portal/purchase/", { location: slug, package: buy.id, phone: payPhone, accept_terms: terms, mac, guest_token: guest?.token, ...(buy.tv_combo && tvMac.trim() ? { tv_mac: tvMac.trim() } : {}) });
    if (r.payment_status === "failed") throw new Error(r.message || "Could not start payment.");
    const started = { ...r, phone: payPhone, started_at: Date.now() };
    savePending(slug, { purchase: started, buy: { id: buy.id, name: buy.name, price: buy.price, duration_minutes: buy.duration_minutes, billing_period: buy.billing_period } });
    setPurchase(started); setBuyStage("waiting");
  });
  const freeAccess = () => run(async () => {
    if (!guest && !validKePhone(payPhone)) throw new Error("Enter your phone number, e.g. 0712345678.");
    setCreds(await post("/hotspot/portal/free/", { location: slug, guest_token: guest?.token, phone: guest?.phone || payPhone, accept_terms: terms, mac }));
  });
  const usePlan = (planId?: number, move = false) => run(async () => {
    setCreds(await post("/hotspot/portal/use-plan/", { location: slug, guest_token: guest!.token, mac, plan: planId, move }));
    setMoveOpen(false);
  });

  const TABS = [["plans", "Plans", LayoutGrid], ["voucher", "Voucher", Ticket], ["reconnect", "Reconnect", RotateCw], ["loyalty", "Loyalty", Star]] as const;
  const offline = ["offline", "maintenance"].includes(loc.status);

  return (
    <Shell>
      <header className="mb-7 text-center">
        {loc.portal_logo ? <img src={loc.portal_logo} alt={loc.portal_title || loc.name} className="mx-auto h-12 max-w-[180px] object-contain" />
          : <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl text-white shadow-md" style={{ background: color }}><Wifi className="h-6 w-6" /></div>}
        <h1 className="mt-3 text-[19px] font-extrabold tracking-tight text-slate-900">{loc.portal_title || `${loc.name} Wi-Fi`}</h1>
        <p className="mt-1 text-[13.5px] text-slate-600">{loc.portal_welcome || "High-Speed Internet Access Portal"}</p>
      </header>

      <section className="mx-auto w-full max-w-[520px] overflow-hidden rounded-[18px] bg-white shadow-[0_18px_50px_-20px_rgba(15,23,42,0.35)] ring-1 ring-slate-900/5">
        {purchase && !buy && !creds && <button type="button" onClick={() => { const p = loadPending(slug); setBuy((loc.packages || []).find((x: any) => x.id === p?.buy?.id) || p?.buy || { name: "Wi-Fi", price: 0 }); }}
          className="flex w-full items-center justify-center gap-2 bg-sky-50 px-4 py-3 text-[13px] font-semibold text-sky-800" data-testid="pending-banner">
          <Loader2 className="h-4 w-4 animate-spin" />Confirming your M-Pesa payment… you&apos;ll be connected automatically. <u>Open</u></button>}
        {creds ? <div className="p-6"><Connected creds={creds} loginUrl={routerLogin} dst={sp.get("dst") || undefined} network={loc.portal_title || `${loc.name} Wi-Fi`} color={color} />
          <button type="button" className="mt-4 w-full text-center text-[12px] text-slate-500 underline" onClick={() => setCreds(null)}>Back to packages</button></div> : <>
        <nav className="grid grid-cols-4 border-b border-slate-900/[0.07]" role="tablist">
          {TABS.map(([k, label, Icon]) => {
            const on = tab === k;
            return <button key={k} role="tab" aria-selected={on} type="button" onClick={() => { setTab(k); setErr(""); }} data-testid={`tab-${k}`}
              className={`flex h-[60px] flex-col items-center justify-center gap-1 border-b-2 text-[12px] font-medium transition sm:h-14 sm:flex-row sm:gap-1.5 sm:text-[13.5px] ${on ? "" : "border-transparent text-slate-500 hover:text-slate-800"}`}
              style={on ? { color, borderColor: color, background: `color-mix(in srgb, ${color} 7%, white)` } : undefined}>
              <Icon className="h-4 w-4 shrink-0" /><span>{label}</span>
            </button>;
          })}
        </nav>

        <div className="px-4 pb-6 pt-5 sm:px-[22px]">
          {offline && <div className="mb-4"><Note tone="warn">This hotspot is currently {loc.status === "offline" ? "offline" : "under maintenance"}. Service may be unavailable.</Note></div>}
          {err && !buy && !moveOpen && !tvOpen && <div className="mb-4"><Note tone="error">{err}</Note></div>}

          {tab === "plans" && <div>
            <h2 className="mb-4 text-[20.8px] font-bold text-slate-900">Select Your Package</h2>
            {loc.announcement && <div className="mb-3"><Note tone="info">{loc.announcement}</Note></div>}
            {loc.advert_text && <div className="mb-4 rounded-xl px-3.5 py-3 text-[13px] font-bold text-white" style={{ background: color }}>{loc.advert_text}</div>}
            <div className="grid grid-cols-1 gap-3.5 min-[360px]:grid-cols-2" data-testid="packages">
              {loc.packages.map((p: any) => (
                <article key={p.id} className="flex flex-col rounded-[14px] border border-slate-900/[0.12] bg-[#eceef1] px-[15px] py-4 shadow-[0_2px_8px_rgba(0,0,0,0.06)]" data-testid="package-card">
                  <h3 className="text-[15.2px] font-bold uppercase leading-snug text-slate-900">{p.name}</h3>
                  {p.is_featured && <span className="mt-1 inline-flex w-fit rounded-full px-2 py-[2px] text-[9.5px] font-extrabold uppercase tracking-wide text-white" style={{ background: color }} data-testid="popular-ribbon">{p.popular_label || "Recommended"}</span>}
                  {p.tv_combo && loc.allow_device_pass && <span className="mt-1 flex items-center gap-1 text-[11.5px] font-bold" style={{ color }}><Tv className="h-3 w-3" />Phone + TV</span>}
                  <span className="mt-1.5 flex items-center gap-1 text-[12.5px]" style={{ color }}><Clock className="h-3.5 w-3.5" />{duration(p)}</span>
                  <span className="mb-4 mt-2 text-[22.4px] font-extrabold leading-none" style={{ color }} data-testid="card-price">{kes(p.price)}{p.was_price && <span className="mt-1 block whitespace-nowrap text-[12px] font-semibold text-slate-500" data-testid="was-price">Happy hour · <span className="line-through">{kes(p.was_price)}</span></span>}</span>
                  <div className="mt-auto"><Pill color={color} onClick={() => openBuy(p)} testid={`buy-${p.id}`}>Buy Now</Pill></div>
                </article>))}
            </div>
            {!loc.packages.length && <p className="py-6 text-center text-[13px] text-slate-500">No packages are on sale here right now.</p>}
            {loc.free_minutes > 0 && <div className="mt-4"><Pill variant="ghost" color={color} className="border border-dashed border-slate-300" busy={busy}
              onClick={() => (guest ? freeAccess() : setBuy({ free: true }))}><Gift className="h-4 w-4" />Try {loc.free_minutes} minutes free</Pill></div>}
          </div>}

          {tab === "voucher" && <form onSubmit={(e) => { e.preventDefault(); run(async () => { setCreds(await post("/hotspot/portal/login/", { location: slug, code: code.trim(), mac })); }); }}>
            <h2 className="mb-2 text-[20.8px] font-bold text-slate-900">Redeem a Voucher</h2>
            {scanned && code === scanned && <div className="mb-3"><Note tone="info">Code filled in from your card. Tap <b>Redeem &amp; Connect</b> to get online.</Note></div>}
            <p className="mb-4 text-[13px] leading-relaxed text-slate-500">Enter the code from your voucher card to get online right away. Paid by M-Pesa but didn&apos;t get a code? Enter the M-Pesa transaction code from the payment SMS.</p>
            <label className="mb-1.5 block text-[12.5px] font-bold text-slate-800" htmlFor="vcode">Voucher or transaction code</label>
            <TextInput id="vcode" value={code} onChange={(e) => setCode(e.target.value)} placeholder="Enter voucher or transaction code" autoCapitalize="characters" autoComplete="off" required data-testid="voucher-code" />
            <div className="mt-4"><Pill type="submit" busy={busy} color={color} testid="voucher-submit">Redeem &amp; Connect</Pill></div>
          </form>}

          {tab === "reconnect" && <div>
            <h2 className="mb-2 text-[20.8px] font-bold text-slate-900">Reconnect</h2>
            <p className="mb-4 text-[13px] leading-relaxed text-slate-500">Already paid and your session dropped? Tap below and we&apos;ll send you back to the router to pick up your active plan.</p>
            {!guest ? <PhoneCheck color={color} cta="Find my plan" intro="Enter the phone you paid with and the M-Pesa code from the payment SMS." onDone={setGuest} />
              : !me ? <div className="flex justify-center py-6"><Loader2 className="h-6 w-6 animate-spin text-slate-400" /></div>
              : me.plans.length === 0 ? <><Note tone="info">No active plan was found for <b>{me.phone}</b>. Choose a package to get online.</Note><div className="mt-4"><Pill color={color} onClick={() => setTab("plans")}>See packages</Pill></div></>
              : <div className="space-y-2.5">
                {me.plans.length === 1 ? <Pill color={color} busy={busy} onClick={() => usePlan(me.plans[0].id)} testid="reconnect-me">Reconnect me</Pill>
                  : me.plans.map((p: any) => <PlanRow key={p.id} p={p} color={color} busy={busy} cta="Reconnect" onClick={() => usePlan(p.id)} />)}
                {me.plans.length === 1 && <p className="text-center text-[12px] text-slate-500">{me.plans[0].name} · {left(me.plans[0].remaining_seconds)}</p>}
              </div>}
            {guest && <SwitchNumber phone={guest.phone} onSwitch={() => { saveGuest(null); setGuestState(null); setMe(null); }} />}
          </div>}

          {tab === "loyalty" && <div>
            <h2 className="mb-4 text-[20.8px] font-bold text-slate-900">Loyalty Points</h2>
            {!loc.loyalty?.enabled ? <Note tone="info">Loyalty points aren&apos;t running at this hotspot yet. Check back soon.</Note> : <>
              <div className="mb-3 flex items-baseline gap-2 rounded-[14px] border border-slate-900/[0.12] bg-[#eceef1] px-4 py-4" data-testid="points">
                <span className="text-[28px] font-extrabold leading-none" style={{ color }}>{me ? me.loyalty.points : guest ? "…" : "–"}</span><span className="text-[13px] text-slate-700">points</span>
              </div>
              <p className="mb-4 text-[13px] leading-relaxed text-slate-500">Earn {loc.loyalty.points_per_100} points for every KES 100 you spend on packages. At {loc.loyalty.threshold} points we send you a free <b className="text-slate-700">{loc.loyalty.reward}</b> code — automatically. It shows under Reconnect.</p>
              <div className="flex items-center justify-between border-t border-slate-900/[0.07] py-3">
                <span><span className="block text-[13.5px] font-bold uppercase text-slate-900">{loc.loyalty.reward}</span><span className="text-[12px] text-slate-500">{loc.loyalty.threshold} points</span></span>
                <span className="w-32"><Progress value={me ? me.loyalty.points / loc.loyalty.threshold : 0} color={color} /></span>
              </div>
              {me?.loyalty.rewards_issued > 0 && <p className="text-[12px] text-slate-500">Free codes earned so far: <b>{me.loyalty.rewards_issued}</b></p>}
              {!guest && <div className="mt-3"><PhoneCheck color={color} cta="Check my points" intro="Enter your phone and the M-Pesa code from any Wi-Fi payment to see your points." onDone={setGuest} /></div>}
              {guest && <SwitchNumber phone={guest.phone} onSwitch={() => { saveGuest(null); setGuestState(null); setMe(null); }} />}
            </>}
          </div>}
        </div>
        </>}
      </section>

      {/* extra actions: a row under the plans (they used to float over the page and could hide a plan's price) */}
      <div className="mx-auto mt-4 flex max-w-[520px] flex-wrap justify-center gap-2 px-4">
        <button type="button" onClick={() => { setErr(""); setMoveOpen(true); }} data-testid="move-plan"
          className="flex items-center gap-2 rounded-full bg-slate-800 px-4 py-2.5 text-[13px] font-bold text-white shadow hover:bg-slate-700">
          <MonitorSmartphone className="h-4 w-4" />Move my plan here</button>
        {loc.allow_device_pass && loc.device_passes?.length > 0 && <button type="button" onClick={() => { setErr(""); setTvOpen(true); }} data-testid="connect-tv"
          className="flex items-center gap-2 rounded-full px-4 py-2.5 text-[13px] font-bold text-white shadow hover:brightness-110" style={{ background: color }}>
          <Tv className="h-4 w-4" />Connect a TV</button>}
      </div>

      <footer className="mx-auto mt-6 max-w-[520px] space-y-2 pb-8 text-center text-[12.5px] text-slate-600">
        {!routerLogin && <p>Connected to the Wi-Fi but this page didn&apos;t open by itself? Type <b>wifi.login</b> in your browser.</p>}
        <p>Need help? {loc.help_phone ? <>Call <a className="font-bold text-slate-800" href={`tel:${loc.help_phone}`}>{loc.help_phone}</a> · </> : null}{loc.help_note ? <>{loc.help_note} · </> : null}Powered by NetPilot</p>
        {loc.social_links && Object.keys(loc.social_links).length > 0 && <p className="flex justify-center gap-3">{Object.entries(loc.social_links).filter(([, u]) => typeof u === "string" && /^https:\/\//.test(u as string)).map(([k, u]) => <a key={k} className="capitalize underline" href={u as string} target="_blank" rel="noreferrer noopener">{k}</a>)}</p>}
        <p className="text-[11.5px] text-slate-500"><a className="underline" href={termsHref} target="_blank" rel="noreferrer noopener">Terms</a> · <a className="underline" href="/info/buy-voucher">How to buy</a> · <a className="underline" href="/login">Customer login</a>{mac ? <> · This device&apos;s TV code: <b data-testid="tv-code">{tvCode(mac)}</b></> : null}</p>
      </footer>



      {/* Buy Now / free time: phone, then M-Pesa */}
      {buy && <Dialog title={buy.free ? "Free Wi-Fi" : buyStage === "waiting" ? "Check your phone" : "Pay with M-Pesa"} onClose={() => { if (busy) return; setBuy(null); setErr(""); if (buyStage !== "waiting") setPurchase(null); }} testid="buy-dialog">
        {!buy.free && <p className="-mt-2 mb-4 text-center text-[13px] text-slate-400">{buy.name} · {duration(buy)} · <b className="text-white">{kes(buy.price)}</b></p>}
        {err && <div className="mb-3"><Note tone="error">{err}</Note></div>}
        {buy.free ? <div className="space-y-3"><p className="text-center text-[13px] text-slate-400">{loc.free_minutes} minutes free, once a day per phone and device.</p>
            {!guest && <PayPhone color={color} phone={payPhone} setPhone={setPayPhone} terms={terms} setTerms={setTerms} />}
            <Pill color={color} busy={busy} onClick={async () => { await freeAccess(); setBuy(null); }}>Get free access</Pill><Pill variant="dark" color={color} onClick={() => setBuy(null)}>Cancel</Pill></div>
          : buyStage === "waiting" ? <div className="space-y-3 text-center">
            <Loader2 className="mx-auto h-9 w-9 animate-spin text-sky-400" />
            <p className="text-[13.5px]">Enter your M-Pesa PIN on <b className="text-white">{purchase?.phone || payPhone}</b>. You&apos;ll be connected automatically.</p>
            <ol className="space-y-1.5 rounded-xl bg-white/5 p-3 text-left text-[12.5px]" data-testid="pay-steps">
              <li className="flex items-center gap-2 text-emerald-300"><CheckCircle2 className="h-4 w-4 shrink-0" />M-Pesa prompt sent to your phone</li>
              <li className="flex items-center gap-2 text-white"><Loader2 className="h-4 w-4 shrink-0 animate-spin" />Waiting for your PIN and Safaricom&apos;s confirmation{waited > 3 ? ` · ${waited}s` : ""}</li>
              <li className="flex items-center gap-2 text-slate-500"><Wifi className="h-4 w-4 shrink-0" />Connecting you to the internet</li>
            </ol>
            {purchase?.environment === "sandbox" && <Note tone="warn"><b>Test mode:</b> M-Pesa is connected to Safaricom&apos;s test system, which doesn&apos;t send prompts to real phones.</Note>}
            <p className="text-[11.5px] text-slate-400">No prompt after a minute? Make sure your phone is on and unlocked and close any open M-Pesa menu. If M-Pesa doesn&apos;t answer within about two minutes you can try again — no money is taken.</p>
            {waited > 150 && <Pill variant="dark" color={color} onClick={() => { savePending(slug, null); setPurchase(null); setBuyStage("pay"); }}>Didn&apos;t get the prompt? Try again</Pill>}
            {purchase?.demo && <div className="flex gap-2"><Pill color={color} onClick={() => post(`/hotspot/portal/purchase/${purchase.purchase_id}/simulate/`, { success: true, token: purchase.token })}>Simulate success</Pill><Pill variant="dark" color={color} onClick={() => post(`/hotspot/portal/purchase/${purchase.purchase_id}/simulate/`, { success: false, token: purchase.token })}>Simulate cancel</Pill></div>}
          </div>
          : <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); pay(); }}>
            <PayPhone color={color} phone={payPhone} setPhone={setPayPhone} terms={terms} setTerms={setTerms} />
            {buy.tv_combo && loc.allow_device_pass && <TextInput dark value={tvMac} onChange={(e) => setTvMac(e.target.value)} placeholder="Add your TV's MAC (optional)" data-testid="combo-tv-mac" />}
            <Pill type="submit" color={color} busy={busy} testid="pay">Pay &amp; Connect</Pill>
            <p className="text-center text-[11.5px] text-slate-400">An M-Pesa prompt comes to this phone. Enter your PIN and you&apos;re online.</p>
            <Pill variant="dark" color={color} onClick={() => setBuy(null)}>Cancel</Pill>
          </form>}
      </Dialog>}

      {moveOpen && <Dialog title="Move your plan to this device" onClose={() => setMoveOpen(false)} testid="move-dialog">
        {!mac ? <div className="text-center text-[13.5px]" data-testid="move-no-device"><p className="text-rose-300">We can&apos;t see this device on the Wi-Fi yet.</p><p className="mt-2">Turn Wi-Fi off and on, then open this page again.</p></div>
          : <>{err && <div className="mb-3"><Note tone="error">{err}</Note></div>}
            {!guest ? <PhoneCheck dark color={color} cta="Find my plan" intro="Bought a plan on another phone or laptop? Enter the number you paid with and the M-Pesa code from the payment SMS, and we'll move it to this device." onDone={setGuest} />
            : !me ? <div className="flex justify-center py-4"><Loader2 className="h-6 w-6 animate-spin text-slate-400" /></div>
            : me.plans.length === 0 ? <p className="text-center text-[13.5px]">No active plan was found for <b className="text-white">{me.phone}</b>.</p>
            : <div className="space-y-2.5">{me.plans.map((p: any) => <PlanRow dark key={p.id} p={p} color={color} busy={busy} cta="Move here" onClick={() => usePlan(p.id, true)} />)}
              <p className="text-center text-[11.5px] text-slate-400">If the plan is already on its device limit, the other device is signed out.</p></div>}</>}
      </Dialog>}

      {tvOpen && <TvDialog loc={loc} slug={slug} color={color} guest={guest} me={me} onGuest={setGuest} onClose={() => setTvOpen(false)} refresh={() => refreshMe()} />}
    </Shell>
  );
}

function Shell({ children }: { children: ReactNode }) {
  return <main className="np-wifi min-h-screen px-4 pb-10 pt-7" style={{ fontFamily: '"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace', background: "linear-gradient(170deg, #e0f2fe 0%, #c7d7e3 55%, #afbdc6 100%) fixed" }}>
    <style>{".np-wifi h1,.np-wifi h2,.np-wifi h3{font-family:inherit;letter-spacing:normal}.np-wifi input,.np-wifi button{font-family:inherit}"}</style>{children}</main>;
}
function Progress({ value, color }: { value: number; color: string }) {
  return <span className="block h-2 w-full overflow-hidden rounded-full bg-slate-200"><span className="block h-full rounded-full transition-all" style={{ width: `${Math.min(100, Math.round(value * 100))}%`, background: color }} /></span>;
}
function PlanRow({ p, color, cta, onClick, busy, dark }: { p: any; color: string; cta: string; onClick: () => void; busy?: boolean; dark?: boolean }) {
  return (
    <div className={`flex items-center justify-between gap-3 rounded-xl px-3.5 py-3 ${dark ? "bg-white/5 ring-1 ring-white/10" : "border border-slate-900/[0.12] bg-[#eceef1]"}`}>
      <span><span className={`block text-[13.5px] font-bold uppercase ${dark ? "text-white" : "text-slate-900"}`}>{p.name}</span><span className="text-[12px]" style={{ color }}>{left(p.remaining_seconds)}</span></span>
      <span className="w-28 shrink-0"><Pill color={color} busy={busy} onClick={onClick}>{cta}</Pill></span>
    </div>
  );
}
function SwitchNumber({ phone, onSwitch }: { phone: string; onSwitch: () => void }) {
  return <p className="mt-4 text-center text-[12px] text-slate-500">Phone: <b>{phone}</b> · <button type="button" className="underline" onClick={onSwitch}>use a different number</button></p>;
}

/* ------------------------------------------------------------------ Connect a TV */
function TvDialog({ loc, slug, color, guest, me, onGuest, onClose, refresh }: any) {
  const [view, setView] = useState<"list" | "add" | "plans" | "waiting" | "done">("list");
  const [byCode, setByCode] = useState(false);
  const [f, setF] = useState({ mac: "", code: "", name: "", phone: guest?.phone || "" });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [pass, setPass] = useState<any>(null);
  const [needPhone, setNeedPhone] = useState(false);
  const deviceMac = byCode ? codeToMac(f.code) : f.mac.trim();

  usePoll(async () => {
    if (!pass) return true;
    const s = await get(`/hotspot/portal/device-pass/?id=${pass.id}&token=${encodeURIComponent(pass.token)}`).catch(() => null);
    if (!s) return false;
    if (s.status === "active") { setPass({ ...pass, expires_at: s.expires_at }); setView("done"); refresh(); return true; }
    if (["failed", "cancelled", "timeout"].includes(s.payment_status)) { setErr("Payment was not completed. No money was taken — you can try again."); setView("plans"); setPass(null); return true; }
    return false;
  }, 3000, view === "waiting");

  const find = () => {
    setErr("");
    if (!/^([0-9A-F]{2}[:-]){5}[0-9A-F]{2}$/i.test(deviceMac) && !/^[0-9A-F]{12}$/i.test(deviceMac)) return setErr(byCode ? "Enter the 12-character code shown on the TV." : "Enter the TV's Wi-Fi MAC address, e.g. A4:5E:60:12:3B:7C.");
    if (!guest && !validKePhone(f.phone)) return setErr("Enter your M-Pesa phone number, e.g. 0712345678.");
    setView("plans");
  };
  const buyPass = (p: any) => { setBusy(true); setErr(""); post("/hotspot/portal/device-pass/", { location: slug, package: p.id, phone: validKePhone(f.phone) ? f.phone : guest?.phone, accept_terms: true, guest_token: guest?.token, device_mac: deviceMac, name: f.name })
    .then((r) => { setPass(r); setView("waiting"); }).catch((e) => setErr(plain(e))).finally(() => setBusy(false)); };
  const muted = "text-[12.5px] leading-relaxed text-slate-400";

  return (
    <Dialog title={view === "list" ? "My TVs" : view === "done" ? "Your TV is connected" : undefined} onClose={onClose} testid="tv-dialog">
      {err && <div className="mb-3"><Note tone="error">{err}</Note></div>}
      {view === "list" && <div className="space-y-3">
        {guest && me?.tvs?.length ? me.tvs.map((t: any) => (
          <div key={t.id} className="flex items-center justify-between gap-2 rounded-xl bg-white/5 px-3.5 py-3 ring-1 ring-white/10">
            <span><span className="block text-[13.5px] font-bold text-white">{t.name}</span><span className="text-[11.5px] text-slate-400">{t.mac} · {t.status === "active" && t.expires_at ? `until ${new Date(t.expires_at).toLocaleString("en-KE", { dateStyle: "medium", timeStyle: "short" })}` : "expired"}</span></span>
            {t.status !== "active" && <span className="w-24 shrink-0"><Pill color={color} onClick={() => { setF({ ...f, mac: t.mac, name: t.name }); setByCode(false); setView("plans"); }}>Renew</Pill></span>}
          </div>)) : <p className="py-1 text-center text-[13px] text-slate-400">Add your TV to get started.</p>}
        <Pill variant="dark" color={color} onClick={() => setView("add")} testid="add-tv">+ Add a New TV</Pill>
      </div>}

      {view === "add" && (needPhone ? <div className="space-y-3">
          <button type="button" className="flex items-center gap-1 text-[12.5px] text-slate-300 hover:text-white" onClick={() => setNeedPhone(false)}><ArrowLeft className="h-3.5 w-3.5" />Back</button>
          <PhoneCheck dark color={color} cta="Continue" intro="Confirm your phone number — the M-Pesa prompt for the TV goes to this number." onDone={(g: any) => { onGuest(g); setNeedPhone(false); setView("plans"); }} />
        </div> : <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); find(); }}>
        <button type="button" className="flex items-center gap-1 text-[12.5px] text-slate-300 hover:text-white" onClick={() => setView("list")}><ArrowLeft className="h-3.5 w-3.5" />My TVs</button>
        {!byCode ? <>
          <p className="text-[13.5px] leading-relaxed text-slate-200">Enter your TV&apos;s <b className="text-white">Wi-Fi MAC address</b>. The TV must be <b className="text-white">switched on and connected to this Wi-Fi</b>.</p>
          <p className={muted}>Find it on the TV under <b className="text-slate-200">Settings → Network</b> (or <b className="text-slate-200">Settings → About / Support → TV information</b>). Use the <b className="text-slate-200">Wireless / Wi-Fi</b> MAC, not the Ethernet one.</p>
        </> : <p className="text-[13.5px] leading-relaxed text-slate-200">Open any website on the TV&apos;s browser. The Wi-Fi page shows <b className="text-white">This device&apos;s TV code</b> at the bottom — enter it here.</p>}
        <p className="text-[12.5px] leading-relaxed text-amber-300">⚠ Make sure the TV&apos;s <b>date and time</b> are correct (Settings → General / System → Date &amp; Time, set to automatic). A wrong date stops apps like YouTube and Netflix from loading even when the TV is online.</p>
        {byCode ? <TextInput dark value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} placeholder="E.G. A45E-6012-3B7C" aria-label="TV code" autoCapitalize="characters" data-testid="tv-code-input" />
          : <TextInput dark value={f.mac} onChange={(e) => setF({ ...f, mac: e.target.value })} placeholder="E.G. A4:5E:60:12:3B:7C" aria-label="TV MAC address" autoCapitalize="characters" data-testid="tv-mac" />}
        <TextInput dark value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="TV name (optional, e.g. Living Room)" aria-label="TV name" />
        <TextInput dark type="tel" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} placeholder="Your phone (07XXXXXXXX)" aria-label="Your phone" />
        <p className="text-[11px] text-slate-400">The M-Pesa prompt goes to this phone. By continuing you accept the <a className="underline" href={termsHref} target="_blank" rel="noreferrer noopener">terms of use</a>.</p>
        <Pill type="submit" color={color} testid="find-tv">Find my TV</Pill>
        <button type="button" className="w-full rounded-xl border border-white/10 py-2.5 text-[12.5px] text-slate-300 hover:bg-white/5" onClick={() => setByCode(!byCode)}>{byCode ? "Know the MAC address? Enter it instead" : "TV screen shows a code? Enter the code instead"}</button>
      </form>)}

      {view === "plans" && <div className="space-y-3">
        <button type="button" className="flex items-center gap-1 text-[12.5px] text-slate-300 hover:text-white" onClick={() => setView("add")}><ArrowLeft className="h-3.5 w-3.5" />Back</button>
        <p className="text-[13.5px] text-slate-200">Choose a TV pass for <b className="text-white">{f.name || deviceMac}</b>. The M-Pesa prompt goes to <b className="text-white">{guest?.phone}</b>.</p>
        {loc.device_passes.map((p: any) => (
          <div key={p.id} className="flex items-center justify-between gap-3 rounded-xl bg-white/5 px-3.5 py-3 ring-1 ring-white/10">
            <span><span className="block text-[13.5px] font-bold uppercase text-white">{p.name}</span><span className="text-[12px]" style={{ color }}>{duration(p)} · {kes(p.price)}</span></span>
            <span className="w-24 shrink-0"><Pill color={color} busy={busy} onClick={() => buyPass(p)}>Pay</Pill></span>
          </div>))}
      </div>}
      {view === "waiting" && <div className="space-y-3 py-2 text-center"><Loader2 className="mx-auto h-9 w-9 animate-spin text-sky-400" /><p className="font-bold text-white">Check your phone</p><p className="text-[13px] text-slate-400">Enter your M-Pesa PIN. The TV connects as soon as the payment is confirmed.</p></div>}
      {view === "done" && pass && <div className="space-y-2 text-center"><CheckCircle2 className="mx-auto h-12 w-12 text-emerald-400" />
        {pass.expires_at && <p className="text-[13px] text-slate-300">Until {dt(pass.expires_at)}. Restart the TV&apos;s Wi-Fi if it doesn&apos;t connect within a minute.</p>}
        <Pill variant="dark" color={color} onClick={onClose}>Done</Pill></div>}
    </Dialog>
  );
}

export default function WifiPortal() { return <Suspense fallback={<Shell><div className="flex justify-center py-24"><Loader2 className="h-8 w-8 animate-spin text-sky-600" /></div></Shell>}><Portal /></Suspense>; }
