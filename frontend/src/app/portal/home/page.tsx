"use client";
import { ask } from "@/components/Dialogs";
import { QRCodeSVG } from "qrcode.react";
import { useState } from "react";
import ResourcePage, { ResourceForm } from "@/components/ResourcePage";
import { Alert, Badge, Button, Card, DemoBadge, Modal, PageHeader, Table, Tabs, useToast } from "@/components/ui";
import { patch, post } from "@/lib/api";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";

function Devices() {
  const toast = useToast();
  const devs = useApi<any>("/home/devices/");
  const [msg, setMsg] = useState<any>(null);
  const rows = devs.data?.results ?? [];
  return (
    <Card title="Connected devices" action={<Button size="sm" onClick={async () => { try { setMsg(await post("/home/devices/sync/")); devs.reload(); } catch (e: any) { toast(e.message, "error"); } }}>Refresh from router</Button>}>
      {msg && !msg.supported && <Alert tone="info" className="mb-4">{msg.message}</Alert>}
      <div className="mb-2"><DemoBadge show={rows.some((d: any) => d.is_simulated)} label="Simulated devices (demo router)" /></div>
      <Table rows={rows} empty="No devices yet — tap Refresh from router." columns={[
        { key: "display_name", label: "Device", render: (d: any) => <span className="font-medium">{d.display_name}</span> },
        { key: "mac_address", label: "MAC", render: (d: any) => <span className="font-mono text-xs">{d.mac_address}</span> },
        { key: "is_online", label: "Status", render: (d: any) => <Badge>{d.is_blocked ? "blocked" : d.is_online ? "online" : "offline"}</Badge> },
        { key: "last_seen_at", label: "Last seen", render: (d: any) => dt(d.last_seen_at) },
        { key: "x", label: "", render: (d: any) => <div className="flex gap-1">
          <Button size="sm" variant="outline" onClick={async () => { const n = await ask("Device name", { initial: d.custom_name || d.detected_name, okLabel: "Rename" }); if (n !== null) { await patch(`/home/devices/${d.id}/`, { custom_name: n }); devs.reload(); } }}>Rename</Button>
          <Button size="sm" variant={d.is_blocked ? "primary" : "danger"} onClick={async () => { const r = await post(`/home/devices/${d.id}/${d.is_blocked ? "unblock" : "block"}/`); if (r.router?.applied === false) toast(r.router.reason, "info"); devs.reload(); }}>{d.is_blocked ? "Unblock" : "Block"}</Button></div> }]} />
      <p className="mt-3 text-xs text-slate-500">NetPilot shows device names, addresses and online status only — never browsing history or encrypted traffic.</p>
    </Card>
  );
}

function GuestPasses() {
  const toast = useToast();
  const passes = useApi<any>("/home/guest-passes/");
  const [open, setOpen] = useState(false);
  const [qr, setQr] = useState<any>(null);
  return (
    <Card title="Guest Wi-Fi passes" action={<Button size="sm" onClick={() => setOpen(true)}>New pass</Button>}>
      <Table rows={passes.data?.results ?? []} columns={[{ key: "label", label: "Guest" }, { key: "access_code", label: "Code", render: (g: any) => <span className="font-mono">{g.access_code}</span> },
        { key: "valid_until", label: "Valid until", render: (g: any) => dt(g.valid_until) }, { key: "is_revoked", label: "Status", render: (g: any) => <Badge>{g.is_revoked ? "revoked" : new Date(g.valid_until) < new Date() ? "expired" : "active"}</Badge> },
        { key: "x", label: "", render: (g: any) => <div className="flex gap-1">{g.wifi_qr_payload && <Button size="sm" variant="outline" onClick={() => setQr(g)}>QR</Button>}{!g.is_revoked && <Button size="sm" variant="ghost" onClick={async () => { await post(`/home/guest-passes/${g.id}/revoke/`); passes.reload(); }}>Revoke</Button>}</div> }]} />
      <Modal open={open} onClose={() => setOpen(false)} title="Create guest pass">
        <ResourceForm initial={{ valid_from: new Date().toISOString().slice(0, 16), valid_until: new Date(Date.now() + 864e5).toISOString().slice(0, 16), max_devices: 1 }} fields={[
          { name: "label", required: true }, { name: "ssid", label: "Guest network name (SSID)" }, { name: "password", label: "Guest Wi-Fi password" },
          { name: "valid_from", type: "datetime-local", required: true }, { name: "valid_until", type: "datetime-local", required: true },
          { name: "data_limit_mb", type: "number", label: "Data limit (MB, optional)" }, { name: "max_devices", type: "number" }]}
          onSubmit={async (d) => { await post("/home/guest-passes/", { ...d, valid_from: new Date(d.valid_from).toISOString(), valid_until: new Date(d.valid_until).toISOString() }); toast("Guest pass created"); setOpen(false); passes.reload(); }} />
      </Modal>
      <Modal open={!!qr} onClose={() => setQr(null)} title={`Wi-Fi for ${qr?.label}`}>
        {qr && <div className="text-center"><div className="inline-block rounded-2xl bg-white p-4"><QRCodeSVG value={qr.wifi_qr_payload} size={200} /></div><p className="mt-3 text-sm text-slate-500">Guests scan with their phone camera to join {qr.ssid}.</p></div>}
      </Modal>
    </Card>
  );
}

function WifiSettings() {
  const toast = useToast();
  const reqs = useApi<any>("/home/wifi-requests/");
  const survey = useApi<any>("/home/wifi-surveys/");
  const latest = survey.data?.results?.[0];
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card title="Change Wi-Fi name / password" subtitle="Applied through your NetPilot-managed router where supported.">
        <ResourceForm submitLabel="Request change" fields={[{ name: "new_ssid", label: "New network name" }, { name: "new_password", type: "password", label: "New password (8–63 chars)" }, { name: "band", type: "select", options: ["both", "2.4ghz", "5ghz"] }]}
          onSubmit={async (d) => { const r = await post("/home/wifi-requests/", d); toast(r.status === "needs_technician" ? "Your router isn't remotely manageable — see status below" : "Request submitted", r.status === "needs_technician" ? "info" : "success"); reqs.reload(); }} />
        <ul className="mt-4 space-y-2 text-sm">{(reqs.data?.results ?? []).slice(0, 3).map((r: any) => <li key={r.id} className="flex items-center gap-2"><Badge>{r.status}</Badge>{r.result?.message}</li>)}</ul>
      </Card>
      <Card title="Wi-Fi coverage check" subtitle="Record signal in each room; we'll suggest router placement or mesh.">
        <ResourceForm submitLabel="Analyse" fields={[{ name: "readings", type: "json", placeholder: '[{"room":"Bedroom","rssi_dbm":-74,"speed_mbps":8},{"room":"Kitchen","rssi_dbm":-58,"speed_mbps":22}]', hint: "Signal (dBm) from your phone's Wi-Fi details; speed from a speed test in that room." }]}
          onSubmit={async (d) => { await post("/home/wifi-surveys/", d); survey.reload(); }} />
        {latest && <div className="mt-4 space-y-2">{latest.analysis.recommendations.map((r: string) => <Alert key={r} tone="info">{r}</Alert>)}{latest.analysis.mesh_recommended && <Button size="sm" href="/market">Shop mesh Wi-Fi</Button>}</div>}
      </Card>
    </div>
  );
}

export default function HomePage() {
  const [tab, setTab] = useState("devices");
  return (
    <div>
      <PageHeader title="Home Wi-Fi & family" subtitle="Devices, parental controls, schedules and guest access." />
      <Tabs value={tab} onChange={setTab} tabs={[{ value: "devices", label: "Devices" }, { value: "family", label: "Family" }, { value: "schedules", label: "Schedules" }, { value: "filters", label: "Content filters" }, { value: "guests", label: "Guest passes" }, { value: "wifi", label: "Wi-Fi settings" }]} />
      {tab === "devices" && <Devices />}
      {tab === "family" && <ResourcePage title="Family members" endpoint="/home/family/" canCreate canEdit canDelete
        columns={[{ key: "name", label: "Name" }, { key: "role", label: "Role", render: (m: any) => <Badge tone="blue">{m.role}</Badge> }, { key: "is_paused", label: "Internet", render: (m: any) => <Badge>{m.is_paused ? "paused" : "active"}</Badge> }]}
        actions={[{ label: "Pause", endpoint: (m: any) => `/home/family/${m.id}/pause/`, show: (m: any) => !m.is_paused }, { label: "Resume", endpoint: (m: any) => `/home/family/${m.id}/resume/`, show: (m: any) => m.is_paused }]}
        fields={[{ name: "name", required: true }, { name: "role", type: "select", options: ["parent", "adult", "child", "guest"] }, { name: "filter_profile", type: "select", optionsFrom: { endpoint: "/home/filters/", label: "name" } },
          { name: "can_manage_devices", type: "checkbox" }, { name: "can_view_usage", type: "checkbox" }, { name: "notify_on_new_device", type: "checkbox" }]} />}
      {tab === "schedules" && <ResourcePage title="Internet schedules" endpoint="/home/schedules/" canCreate canEdit canDelete subtitle="Bedtime, study and work schedules are enforced on your managed router."
        columns={[{ key: "name", label: "Name" }, { key: "kind", label: "Type", render: (s: any) => <Badge tone="blue">{s.kind}</Badge> }, { key: "start_time", label: "From" }, { key: "end_time", label: "To" }, { key: "days", label: "Days", render: (s: any) => (s.days || []).join(", ") || "Every day" }]}
        fields={[{ name: "name", required: true }, { name: "kind", type: "select", options: ["bedtime", "study", "work", "guest", "custom"] }, { name: "member", type: "select", optionsFrom: { endpoint: "/home/family/", label: "name" } },
          { name: "start_time", type: "text", placeholder: "21:30", required: true }, { name: "end_time", type: "text", placeholder: "06:00", required: true }, { name: "days", type: "json", placeholder: '["mon","tue","wed","thu","fri"]' },
          { name: "action", type: "select", options: ["block", "allow"] }, { name: "is_active", type: "checkbox" }]} defaults={{ is_active: true, action: "block" }} />}
      {tab === "filters" && <ResourcePage title="Content filter profiles" endpoint="/home/filters/" canCreate canEdit canDelete subtitle="Pick a filter for a family member (Family tab) and their devices' web lookups go through a family-safe service on your NetPilot-managed router. The service decides what's blocked (adult content, malware; CleanBrowsing also forces safe search)."
        columns={[{ key: "name", label: "Name" }, { key: "dns_provider", label: "Provider" }, { key: "safe_search", label: "Safe search", render: (f: any) => (f.safe_search ? "On" : "Off") }]}
        fields={[{ name: "name", required: true }, { name: "dns_provider", type: "select", options: ["cloudflare_family", "cleanbrowsing_family", "opendns_familyshield", "custom"] }, { name: "blocked_categories", type: "json", placeholder: '["adult","gambling","malware"]' }, { name: "custom_dns", type: "json" }, { name: "safe_search", type: "checkbox" }]} />}
      {tab === "guests" && <GuestPasses />}
      {tab === "wifi" && <WifiSettings />}
    </div>
  );
}
