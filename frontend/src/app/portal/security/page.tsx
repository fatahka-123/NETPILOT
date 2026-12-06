"use client";
import { ShieldCheck, Video } from "lucide-react";
import { useState } from "react";
import ResourcePage from "@/components/ResourcePage";
import { Alert, Badge, Button, Card, PageHeader, Table, Tabs, useToast } from "@/components/ui";
import { post } from "@/lib/api";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";

function Cameras() {
  const toast = useToast();
  const cams = useApi<any>("/secure/cameras/");
  const [ticket, setTicket] = useState<any>(null);
  return (
    <Card title="Cameras">
      <Table rows={cams.data?.results ?? []} empty="No cameras yet — ask about a CCTV package." columns={[
        { key: "name", label: "Camera" }, { key: "provider", label: "Platform" }, { key: "status", label: "Status", render: (c: any) => <Badge>{c.status}</Badge> },
        { key: "x", label: "", render: (c: any) => <div className="flex gap-1">
          <Button size="sm" onClick={async () => { try { setTicket(await post(`/secure/cameras/${c.id}/stream/`)); } catch (e: any) { toast(e.message, "error"); } }}><Video className="h-4 w-4" />Live</Button>
          <Button size="sm" variant="outline" onClick={async () => { try { setTicket(await post(`/secure/cameras/${c.id}/stream/`, { playback: true })); } catch (e: any) { toast(e.message, "error"); } }}>Recordings</Button></div> }]} />
      {ticket && <Alert tone="info" className="mt-4">Secure stream ticket issued (expires in 5 minutes). Your video app / media gateway opens <span className="font-mono">{ticket.gateway_path}</span>. This view has been logged.</Alert>}
    </Card>
  );
}

function SecurityCheck() {
  const [r, setR] = useState<any>(null);
  return (
    <Card title={<span className="flex items-center gap-2"><ShieldCheck className="h-5 w-5 text-electric-500" />Security check</span>} action={<Button onClick={async () => setR(await post("/secure/check/"))}>Run check</Button>}>
      {!r ? <p className="text-sm text-slate-500">Checks your account security, device list and DNS protection.</p> : (
        <div><p className="text-3xl font-bold">{r.score}/100</p><ul className="mt-3 space-y-2">{r.findings.map((f: any, i: number) => (
          <li key={i} className="rounded-xl border border-slate-200 p-3 text-sm dark:border-white/10"><Badge tone={f.severity === "high" ? "red" : f.severity === "medium" ? "amber" : "slate"}>{f.severity}</Badge> <b>{f.item}</b><p className="mt-1 text-slate-500">{f.fix}</p></li>))}</ul></div>
      )}
    </Card>
  );
}

export default function Security() {
  const [tab, setTab] = useState("cameras");
  const events = useApi<any>("/secure/events/");
  return (
    <div>
      <PageHeader title="Security & CCTV" />
      <Tabs value={tab} onChange={setTab} tabs={[{ value: "cameras", label: "Cameras" }, { value: "devices", label: "Alarms & sensors" }, { value: "events", label: "Alerts" }, { value: "access", label: "Who has access" }, { value: "cyber", label: "Cybersecurity" }]} />
      {tab === "cameras" && <Cameras />}
      {tab === "devices" && <ResourcePage title="Security devices" endpoint="/secure/devices/" columns={[{ key: "name", label: "Device" }, { key: "device_type", label: "Type" }, { key: "is_armed", label: "Armed", render: (d: any) => <Badge>{d.is_armed ? "active" : "offline"}</Badge> }, { key: "battery_percent", label: "Battery" }]}
        actions={[{ label: "Arm", endpoint: (d: any) => `/secure/devices/${d.id}/arm/`, show: (d: any) => !d.is_armed }, { label: "Disarm", endpoint: (d: any) => `/secure/devices/${d.id}/disarm/`, show: (d: any) => d.is_armed }]} />}
      {tab === "events" && <Card><Table rows={events.data?.results ?? []} empty="No alerts." columns={[{ key: "kind", label: "Alert", render: (e: any) => <Badge tone="amber">{e.kind}</Badge> }, { key: "occurred_at", label: "When", render: (e: any) => dt(e.occurred_at) }, { key: "acknowledged", label: "", render: (e: any) => e.acknowledged ? "Acknowledged" : <Button size="sm" variant="outline" onClick={async () => { await post(`/secure/events/${e.id}/acknowledge/`); events.reload(); }}>Acknowledge</Button> }]} /></Card>}
      {tab === "access" && <ResourcePage title="Camera access grants" subtitle="Grant household members or a technician time-limited access. Staff have no access unless you grant it." endpoint="/secure/access-grants/" canCreate canDelete
        columns={[{ key: "user_name", label: "Person" }, { key: "level", label: "Level", render: (g: any) => <Badge tone="blue">{g.level}</Badge> }, { key: "expires_at", label: "Expires", render: (g: any) => dt(g.expires_at) }]}
        fields={[{ name: "site", type: "select", required: true, optionsFrom: { endpoint: "/secure/sites/", label: "name" } }, { name: "user", label: "Their email or phone", required: true, hint: "They need a NetPilot account" }, { name: "level", type: "select", options: ["live", "live_playback", "admin"] }, { name: "expires_at", type: "datetime-local" }]} />}
      {tab === "cyber" && <div className="grid gap-6 lg:grid-cols-2"><SecurityCheck />
        <ResourcePage title="Report a security incident" endpoint="/secure/incident-reports/" canCreate columns={[{ key: "category", label: "Category" }, { key: "status", label: "Status", render: (r: any) => <Badge>{r.status}</Badge> }]}
          fields={[{ name: "category", type: "select", required: true, options: ["phishing", "account_compromise", "malware", "unauthorized_device", "physical", "other"] }, { name: "description", type: "textarea", required: true }]} createLabel="Report incident" /></div>}
    </div>
  );
}
