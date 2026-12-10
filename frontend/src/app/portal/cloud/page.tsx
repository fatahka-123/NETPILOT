"use client";
import { ask, confirmAction } from "@/components/Dialogs";
import { Download, Folder, Share2, Trash2, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { Alert, Badge, Button, Card, Field, Input, Loading, Modal, PageHeader, Table, useToast, Secret } from "@/components/ui";
import { del, download, post, upload } from "@/lib/api";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const size = (b: number) => (b > 1e9 ? `${(b / 1e9).toFixed(2)} GB` : b > 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.ceil(b / 1e3)} KB`);

export default function CloudPage() {
  const toast = useToast();
  const acct = useApi<any>("/cloud/account/");
  const [folder, setFolder] = useState<number | null>(null);
  const files = useApi<any>(`/cloud/files/${folder ? `?folder=${folder}` : ""}`, [folder]);
  const folders = useApi<any>(`/cloud/folders/?parent=${folder ?? ""}`, [folder]);
  const [share, setShare] = useState<any>(null);
  const [shareResult, setShareResult] = useState<any>(null);
  const [pw, setPw] = useState("");
  const [busy, setBusy] = useState(false);
  const [device, setDevice] = useState<{ name: string; token?: string } | null>(null);
  const input = useRef<HTMLInputElement>(null);
  if (acct.loading) return <Loading />;
  const a = acct.data;
  return (
    <div>
      <PageHeader title="Cloud storage" subtitle={`${a.plan_detail?.name} plan`} actions={<>
        <Button variant="outline" onClick={async () => { const n = await ask("Folder name", { okLabel: "Create" }); if (n) { await post("/cloud/folders/", { name: n, parent: folder }); folders.reload(); } }}><Folder className="h-4 w-4" />New folder</Button>
        <Button loading={busy} onClick={() => input.current?.click()}><Upload className="h-4 w-4" />Upload</Button>
        <input ref={input} type="file" hidden multiple onChange={async (e) => {
          setBusy(true);
          for (const f of Array.from(e.target.files || [])) { const fd = new FormData(); fd.append("file", f); if (folder) fd.append("folder", String(folder)); try { await upload("/cloud/files/", fd); } catch (x: any) { toast(x.message, "error"); } }
          setBusy(false); files.reload(); acct.reload();
        }} /></>} />
      <Card className="mb-6">
        <div className="flex justify-between text-sm"><span>{size(a.used_bytes)} of {a.plan_detail?.quota_gb} GB used</span><span>{a.used_percent}%</span></div>
        <div className="mt-2 h-2.5 rounded-full bg-slate-100 dark:bg-white/10"><div className={`h-2.5 rounded-full ${a.used_percent > 90 ? "bg-red-500" : "bg-electric-500"}`} style={{ width: `${Math.min(100, a.used_percent)}%` }} /></div>
        <p className="mt-2 text-xs text-slate-500">Files are encrypted in transit and at rest. Backups show “verified” only after checksum confirmation.</p>
      </Card>
      {folder && <Button size="sm" variant="ghost" onClick={() => setFolder(null)}>← All files</Button>}
      <Card>
        <div className="mb-3 flex flex-wrap gap-2">{(folders.data?.results ?? []).map((f: any) => <Button key={f.id} size="sm" variant="outline" onClick={() => setFolder(f.id)}><Folder className="h-4 w-4" />{f.name}</Button>)}</div>
        <Table rows={files.data?.results ?? []} empty="No files here yet." columns={[
          { key: "name", label: "Name" }, { key: "size", label: "Size", render: (f: any) => size(f.size) }, { key: "current_version", label: "Version", render: (f: any) => `v${f.current_version}` },
          { key: "updated_at", label: "Modified", render: (f: any) => dt(f.updated_at) },
          { key: "x", label: "", render: (f: any) => <div className="flex justify-end gap-1">
            <Button size="sm" variant="ghost" aria-label="Download" onClick={() => download(`/cloud/files/${f.id}/download/`, f.name)}><Download className="h-4 w-4" /></Button>
            <Button size="sm" variant="ghost" aria-label="Share" onClick={() => { setShare(f); setShareResult(null); }}><Share2 className="h-4 w-4" /></Button>
            <Button size="sm" variant="ghost" aria-label="Delete" onClick={async () => { if (await confirmAction("Move this file to the trash?", { danger: true, okLabel: "Move to trash" })) { await del(`/cloud/files/${f.id}/`); files.reload(); acct.reload(); } }}><Trash2 className="h-4 w-4 text-red-500" /></Button></div> }]} />
      </Card>
      <Card className="mt-6" title="Backups">
        {(a.backup_status ?? []).length ? <Table rows={a.backup_status} columns={[{ key: "device_name", label: "Device" }, { key: "source", label: "Source" }, { key: "last_status", label: "Status", render: (b: any) => <Badge>{b.last_status}</Badge> }, { key: "last_run_at", label: "Last run", render: (b: any) => dt(b.last_run_at) }]} />
          : <p className="text-sm text-slate-500">No backup devices yet.</p>}
        <Button size="sm" variant="outline" className="mt-3" onClick={() => setDevice({ name: "" })}>Add backup device</Button>
      </Card>
      <Modal open={!!device} onClose={() => setDevice(null)} title="Add backup device">
        {device?.token ? <Alert tone="success">Copy this backup key into the backup app on <b>{device.name}</b> now — it won't be shown again: <span className="mt-1 block"><Secret value={device.token} /></span></Alert> : (
          <form className="space-y-3" onSubmit={async (e) => { e.preventDefault(); const r = await post("/cloud/backups/", { device_name: device?.name || "My device" }); setDevice({ name: device?.name || "My device", token: r.client_token }); acct.reload(); }}>
            <Field label="Device name"><Input value={device?.name || ""} onChange={(e) => setDevice({ name: e.target.value })} placeholder="e.g. Office laptop" required /></Field>
            <div className="flex justify-end"><Button type="submit">Create backup key</Button></div>
          </form>)}
      </Modal>
      <Modal open={!!share} onClose={() => setShare(null)} title={`Share ${share?.name}`}>
        {shareResult ? <Alert tone="success">Secure link: <span className="break-all font-mono">{shareResult.url}</span></Alert> : (
          <form className="space-y-3" onSubmit={async (e) => { e.preventDefault(); setShareResult(await post("/cloud/shares/", { file: share.id, password: pw, expires_at: new Date(Date.now() + 7 * 864e5).toISOString() })); }}>
            <Field label="Password (optional)"><Input type="password" value={pw} onChange={(e) => setPw(e.target.value)} /></Field>
            <p className="text-xs text-slate-500">Link expires in 7 days. Downloads are logged.</p>
            <Button type="submit">Create link</Button>
          </form>)}
      </Modal>
    </div>
  );
}
