"use client";
import { Download, Lock } from "lucide-react";
import { useParams } from "next/navigation";
import { useState } from "react";
import { Alert, Button, Card, Field, Input } from "@/components/ui";

/** Public NetPilot Cloud share link. The file is streamed only after the server validates token, expiry and password. */
export default function SharedFile() {
  const { token } = useParams<{ token: string }>();
  const [pw, setPw] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const download = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setErr("");
    try {
      const r = await fetch(`/api/v1/cloud/s/${encodeURIComponent(token)}/`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ password: pw }) });
      if (!r.ok) { const d = await r.json().catch(() => ({})); throw new Error(d.detail || "Download failed"); }
      const name = /filename="([^"]+)"/.exec(r.headers.get("Content-Disposition") || "")?.[1] || "download";
      const url = URL.createObjectURL(await r.blob());
      const a = document.createElement("a"); a.href = url; a.download = name; a.click(); URL.revokeObjectURL(url);
    } catch (x: any) { setErr(x.message); }
    setBusy(false);
  };
  return (
    <section className="mx-auto max-w-md px-4 py-16">
      <Card title="Shared file" subtitle="Shared securely with NetPilot Cloud">
        <form className="space-y-3" onSubmit={download}>
          {err && <Alert tone="error">{err}</Alert>}
          <Field label="Password (if the sender set one)"><div className="relative"><Lock className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" /><Input className="pl-9" type="password" value={pw} onChange={(e) => setPw(e.target.value)} /></div></Field>
          <Button type="submit" className="w-full" loading={busy}><Download className="h-4 w-4" />Download</Button>
          <p className="text-xs text-slate-500">Downloads are logged for the file owner. Links can expire or be revoked.</p>
        </form>
      </Card>
    </section>
  );
}
