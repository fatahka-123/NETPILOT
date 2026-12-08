"use client";
/**
 * Speedtest by Ookla inside the portals.
 *
 * The ISP's own Ookla page (Speedtest Custom, set in Admin → Settings → "speedtest.ookla_url") is shown right here.
 * Until one is set, a button opens speedtest.net. The result can then be saved (typed in, or filled in automatically
 * if the Ookla page reports it), so it's compared with the plan and support/NOC can see it.
 */
import { ExternalLink, Gauge, Save } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { get, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { Alert, Button, Card, Field, Input, Select, useToast } from "./ui";

type Mode = "customer" | "staff" | "public";

/** Pull numbers out of whatever the Ookla page sends (it isn't a documented format, so be forgiving). */
function readResult(data: any): { download?: number; upload?: number; ping?: number; id?: string } | null {
  let d = data;
  if (typeof d === "string") { try { d = JSON.parse(d); } catch { return null; } }
  if (!d || typeof d !== "object") return null;
  const flat: Record<string, any> = {};
  const walk = (o: any, depth = 0) => {
    if (!o || typeof o !== "object" || depth > 3) return;
    for (const [k, v] of Object.entries(o)) { if (v && typeof v === "object") walk(v, depth + 1); else flat[k.toLowerCase()] = v; }
  };
  walk(d);
  const num = (...keys: string[]) => { for (const k of keys) { const n = Number(flat[k]); if (Number.isFinite(n) && n > 0) return n; } return undefined; };
  let download = num("download", "downloadmbps", "download_mbps", "dl");
  let upload = num("upload", "uploadmbps", "upload_mbps", "ul");
  const ping = num("ping", "latency", "latency_ms", "idlelatency");
  // Ookla tools often report kbps; anything above 10 Gbps as "Mbps" must have been kbps.
  if (download && download > 10000) download = download / 1000;
  if (upload && upload > 10000) upload = upload / 1000;
  if (!download && !upload) return null;
  const id = flat.resultid || flat.result_id || flat.id;
  return { download, upload, ping, id: id ? String(id).slice(0, 40) : undefined };
}

export default function OoklaSpeedtest({ mode, onSaved, compact = false }: { mode: Mode; onSaved?: (r: any) => void; compact?: boolean }) {
  const toast = useToast();
  const { can } = useAuth();
  const [cfg, setCfg] = useState<{ ookla_url: string; fallback_url: string } | null>(null);
  const [form, setForm] = useState({ download_mbps: "", upload_mbps: "", latency_ms: "", connection_type: "wifi", account_number: "", note: "" });
  const [resultId, setResultId] = useState("");
  const [auto, setAuto] = useState(false);
  const [saved, setSaved] = useState<any>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { get("/quality/speedtest/config/").then(setCfg).catch(() => setCfg({ ookla_url: "", fallback_url: "https://www.speedtest.net/" })); }, []);
  const origin = useMemo(() => { try { return cfg?.ookla_url ? new URL(cfg.ookla_url).origin : ""; } catch { return ""; } }, [cfg?.ookla_url]);

  // If the Ookla page reports its result to this page, fill the form in for the user.
  useEffect(() => {
    if (!origin || mode === "public") return;
    const onMsg = (e: MessageEvent) => {
      if (e.origin !== origin) return;
      const r = readResult(e.data);
      if (!r) return;
      setForm((f) => ({ ...f, download_mbps: r.download ? r.download.toFixed(2) : f.download_mbps,
        upload_mbps: r.upload ? r.upload.toFixed(2) : f.upload_mbps, latency_ms: r.ping ? r.ping.toFixed(0) : f.latency_ms }));
      if (r.id) setResultId(r.id);
      setAuto(true);
    };
    window.addEventListener("message", onMsg);
    return () => window.removeEventListener("message", onMsg);
  }, [origin, mode]);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const r = await post("/quality/speed-tests/", {
        download_mbps: Number(form.download_mbps), upload_mbps: Number(form.upload_mbps), latency_ms: Number(form.latency_ms || 0),
        connection_type: form.connection_type, source: "ookla", ookla_result_id: resultId, note: form.note,
        ...(mode === "staff" && form.account_number ? { account_number: form.account_number.trim() } : {}),
      });
      setSaved(r); onSaved?.(r);
      toast("Speed test saved", "success");
    } catch (x: any) { toast(x.message, "error"); }
    setBusy(false);
  };

  const pct = saved?.percent_of_plan;
  return (
    <Card title={<span className="flex items-center gap-2"><Gauge className="h-5 w-5 text-electric-500" />Speedtest by Ookla</span>}
      subtitle={mode === "staff" ? "Test the line you're on. At a customer's home, add their account number so it's saved on their record." : "The world's most used speed test. Test near your router, or with a cable, for the truest result."}>
      {!cfg ? <p className="text-sm text-slate-500">Loading…</p> : cfg.ookla_url ? (
        <iframe src={cfg.ookla_url} title="Speedtest by Ookla" loading="lazy" allow="geolocation"
          className={`w-full rounded-xl border-0 bg-white ${compact ? "h-[460px]" : "h-[560px]"}`} />
      ) : (
        <div className="rounded-xl border border-dashed border-slate-300 p-5 text-center dark:border-white/15">
          <a href={cfg.fallback_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-2 rounded-xl bg-electric-500 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-electric-600"><ExternalLink className="h-4 w-4" />Open Speedtest by Ookla</a>
          <p className="mt-2 text-sm text-slate-500">Opens speedtest.net in a new tab. Press <b>GO</b>{mode === "public" ? "." : ", then come back and save your result below."}</p>
          {can("settings.manage") && <p className="mt-2 text-xs text-slate-500">To show Speedtest right here, create your free Speedtest Custom page at ookla.com and paste its address in Admin → Settings → System settings → <span className="font-mono">speedtest.ookla_url</span>.</p>}
        </div>
      )}

      {mode !== "public" && (
        <form onSubmit={save} className="mt-5 space-y-3" data-testid="ookla-save">
          <p className="text-sm font-semibold">Save your result {auto && <span className="ml-1 text-xs font-normal text-emerald-600">— filled in from Speedtest</span>}</p>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Field label="Download (Mbps)"><Input type="number" step="0.01" min="0" max="10000" required value={form.download_mbps} onChange={(e) => setForm({ ...form, download_mbps: e.target.value })} /></Field>
            <Field label="Upload (Mbps)"><Input type="number" step="0.01" min="0" max="10000" required value={form.upload_mbps} onChange={(e) => setForm({ ...form, upload_mbps: e.target.value })} /></Field>
            <Field label="Ping (ms)"><Input type="number" step="1" min="0" max="60000" required value={form.latency_ms} onChange={(e) => setForm({ ...form, latency_ms: e.target.value })} /></Field>
            <Field label="Connected by"><Select value={form.connection_type} onChange={(e) => setForm({ ...form, connection_type: e.target.value })} options={[{ value: "wifi", label: "Wi-Fi" }, { value: "ethernet", label: "Cable" }, { value: "unknown", label: "Not sure" }]} /></Field>
          </div>
          {mode === "staff" && (
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Customer account number (optional)" hint="Saves it on that customer's record, e.g. at installation"><Input value={form.account_number} onChange={(e) => setForm({ ...form, account_number: e.target.value })} placeholder="NP26…" /></Field>
              <Field label="Note (optional)"><Input value={form.note} maxLength={255} onChange={(e) => setForm({ ...form, note: e.target.value })} placeholder="e.g. At installation, next to the router" /></Field>
            </div>
          )}
          <Button type="submit" loading={busy}><Save className="h-4 w-4" />Save result</Button>
        </form>
      )}

      {saved && (
        <Alert tone={pct == null ? "info" : pct >= 85 ? "success" : pct >= 50 ? "warning" : "error"} className="mt-4">
          {pct != null ? <b>That's {pct}% of the plan's {saved.package_download_mbps} Mbps download. </b> : <b>Saved. </b>}
          {saved.result_interpretation?.verdict}
          {saved.result_interpretation?.tips?.map((t: string) => <span key={t} className="mt-1 block">{t}</span>)}
          {mode === "customer" && pct != null && pct < 50 && <Button size="sm" className="mt-2" href="/portal/support?topic=slow">Report slow internet</Button>}
        </Alert>
      )}
    </Card>
  );
}
