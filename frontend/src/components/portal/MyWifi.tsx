"use client";
import { Wifi } from "lucide-react";
import { useState } from "react";
import { Alert, Badge, Button, Card, Field, Input, useToast } from "@/components/ui";
import { ApiError, post } from "@/lib/api";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const err = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong — please try again.");

/** Customer portal: change the home router's Wi-Fi name and password (TR-069 routers only). Hidden when there's none. */
export default function MyWifi() {
  const toast = useToast();
  const me = useApi<any>("/ops/my-wifi/");
  const [f, setF] = useState<Record<number, { ssid: string; pw: string; pw2: string }>>({});
  const [busy, setBusy] = useState<number | null>(null);
  const routers = (me.data?.routers || []) as any[];
  if (me.loading || me.error || !routers.length) return null;
  return (<Card className="mt-6 space-y-4 p-5">
    <div className="flex items-center gap-2"><Wifi className="h-5 w-5 text-blue-600" /><h3 className="font-semibold">My home Wi-Fi</h3></div>
    {!me.data.enabled && <Alert tone="info">To change your Wi-Fi name or password, please contact support.</Alert>}
    {routers.map((r) => {
      const v = f[r.id] || { ssid: r.ssid || "", pw: "", pw2: "" };
      const set = (x: Partial<typeof v>) => setF({ ...f, [r.id]: { ...v, ...x } });
      const pwBad = v.pw !== "" && (v.pw.length < 8 || v.pw.length > 63);
      const mismatch = v.pw !== v.pw2;
      const nothing = v.ssid.trim() === (r.ssid || "") && !v.pw;
      const save = async () => {
        setBusy(r.id);
        try {
          const res = await post("/ops/my-wifi/", { router: r.id, ...(v.ssid.trim() !== (r.ssid || "") ? { ssid: v.ssid.trim() } : {}), ...(v.pw ? { wifi_password: v.pw } : {}) });
          toast(res.detail, "success"); setF({ ...f, [r.id]: { ssid: res.ssid || v.ssid, pw: "", pw2: "" } }); me.reload();
        } catch (e) { toast(err(e), "error"); } finally { setBusy(null); }
      };
      return (<div key={r.id} className="space-y-3 rounded-xl border border-slate-200 p-4 dark:border-white/10">
        <div className="flex flex-wrap items-center gap-2 text-sm"><b>{r.ssid || "Your router"}</b>{r.model && <span className="text-slate-500">{r.model}</span>}
          {r.online ? <Badge tone="green">Online</Badge> : <><Badge tone="slate">Offline</Badge><span className="text-xs text-slate-500">changes apply when it&apos;s back on</span></>}
          {r.last_change && <span className="text-xs text-slate-500">Last changed {dt(r.last_change.at)}</span>}</div>
        {me.data.enabled && <>
          <Field label="Wi-Fi name" hint="Up to 32 characters"><Input value={v.ssid} maxLength={32} onChange={(e) => set({ ssid: e.target.value })} /></Field>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="New password" hint="8 to 63 characters; leave empty to keep it" error={pwBad ? "8 to 63 characters" : undefined}><Input type="password" autoComplete="new-password" maxLength={63} value={v.pw} onChange={(e) => set({ pw: e.target.value })} /></Field>
            <Field label="Type the new password again" error={v.pw2 && mismatch ? "The two passwords are different" : undefined}><Input type="password" autoComplete="new-password" maxLength={63} value={v.pw2} onChange={(e) => set({ pw2: e.target.value })} /></Field>
          </div>
          <p className="text-xs text-slate-500">After a change, every phone and TV connected to your Wi-Fi must reconnect with the new details.</p>
          <Button disabled={busy === r.id || nothing || pwBad || mismatch || !v.ssid.trim()} onClick={save}>{busy === r.id ? "Saving…" : "Save Wi-Fi"}</Button>
        </>}
      </div>);
    })}
  </Card>);
}
