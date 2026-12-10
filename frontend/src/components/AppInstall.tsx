"use client";
/** "Get the app" + "Notifications on this phone" — used in My account and as a small banner in the customer portal. */
import { useEffect, useState } from "react";
import { Bell, BellOff, Download, Smartphone, X } from "lucide-react";
import { post } from "@/lib/api";
import { canInstall, currentSubscription, disablePush, enablePush, install, isInstalled, isIOS, onInstallChange, pushSupported } from "@/lib/pwa";
import { Button, Card, useToast } from "./ui";

function usePwaState() {
  const [, tick] = useState(0);
  const [push, setPush] = useState<"on" | "off" | "denied" | "unsupported" | "loading">("loading");
  useEffect(() => onInstallChange(() => tick((n) => n + 1)), []);
  useEffect(() => {
    if (!pushSupported()) { setPush("unsupported"); return; }
    if (Notification.permission === "denied") { setPush("denied"); return; }
    currentSubscription().then((s) => setPush(s ? "on" : "off")).catch(() => setPush("off"));
  }, []);
  return { push, setPush, installable: canInstall(), installed: isInstalled(), ios: isIOS() };
}

export function AppInstallCard() {
  const toast = useToast();
  const { push, setPush, installable, installed, ios } = usePwaState();
  const [busy, setBusy] = useState(false);

  const turnOn = async () => {
    setBusy(true);
    try {
      const r = await enablePush();
      setPush(r === "on" ? "on" : r);
      if (r === "on") toast("Notifications are on for this device.");
      else if (r === "denied") toast("Notifications are blocked. Allow them for this site in your browser settings.", "error");
    } catch (e: any) { toast(e?.message || "Couldn't turn notifications on.", "error"); }
    setBusy(false);
  };
  const turnOff = async () => { setBusy(true); await disablePush(); setPush("off"); setBusy(false); toast("Notifications are off for this device."); };
  const test = async () => {
    try { await post("/notifications/push-subscriptions/test/"); toast("Test sent — it should pop up in a few seconds."); }
    catch (e: any) { toast(e?.message || "The test didn't go through.", "error"); }
  };

  return (
    <Card className="space-y-4">
      <div className="flex items-start gap-3">
        <Smartphone className="mt-0.5 h-5 w-5 text-electric-500" />
        <div>
          <h3 className="font-semibold">NetPilot app</h3>
          <p className="text-sm text-slate-500">Open NetPilot from your home screen and get alerts — plan reminders, payments, outages in your area — without waiting for an SMS.</p>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {installed ? <span className="text-sm text-emerald-600">Installed on this device ✓</span>
          : installable ? <Button onClick={() => install()}><Download className="h-4 w-4" /> Install the app</Button>
          : ios ? <span className="text-sm text-slate-500">On iPhone: tap <b>Share</b> → <b>Add to Home Screen</b>.</span>
          : <span className="text-sm text-slate-500">To install: open your browser menu → <b>Install app</b> / <b>Add to Home screen</b>.</span>}
      </div>
      <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-4 dark:border-white/10">
        {push === "on" ? <>
          <span className="text-sm text-emerald-600">Notifications on for this device ✓</span>
          <Button variant="secondary" onClick={test}>Send a test</Button>
          <Button variant="ghost" onClick={turnOff} disabled={busy}><BellOff className="h-4 w-4" /> Turn off</Button>
        </> : push === "denied" ? <span className="text-sm text-amber-600">Notifications are blocked for this site — allow them in your browser settings, then come back.</span>
          : push === "unsupported" ? <span className="text-sm text-slate-500">{ios ? "On iPhone, install the app first (above), then open it from your home screen to turn notifications on." : "This browser can't show notifications."}</span>
          : push === "loading" ? null
          : <Button onClick={turnOn} disabled={busy}><Bell className="h-4 w-4" /> Turn on notifications</Button>}
      </div>
    </Card>
  );
}

/** Small dismissible nudge for customers who haven't turned notifications on yet. */
export function AppNudge({ text = "Get a phone alert before your plan ends and when there's an outage near you." }: { text?: string }) {
  const { push, setPush } = usePwaState();
  const [hidden, setHidden] = useState(true);
  useEffect(() => { try { setHidden(localStorage.getItem("np-app-nudge") === "no"); } catch { setHidden(false); } }, []);
  if (hidden || push !== "off") return null;
  const dismiss = () => { try { localStorage.setItem("np-app-nudge", "no"); } catch { /* private mode */ } setHidden(true); };
  return (
    <div className="mb-4 flex items-center gap-3 rounded-xl border border-electric-500/20 bg-electric-500/5 px-4 py-3 text-sm">
      <Bell className="h-4 w-4 shrink-0 text-electric-500" />
      <span className="flex-1">{text}</span>
      <Button onClick={async () => { const r = await enablePush().catch(() => "off" as const); setPush(r === "on" ? "on" : "off"); if (r === "on") dismiss(); }}>Turn on</Button>
      <button aria-label="Dismiss" onClick={dismiss} className="text-slate-400 hover:text-slate-600"><X className="h-4 w-4" /></button>
    </div>
  );
}

export function PwaInit() {
  useEffect(() => { import("@/lib/pwa").then((m) => m.initPwa()); }, []);
  return null;
}
