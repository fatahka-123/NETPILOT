"use client";
/**
 * Every access point: live status (checked every 2 minutes), devices connected, who it serves, and controls.
 * The brand can be left as "Not chosen yet" — it's still watched through its MikroTik router; choosing the brand later
 * adds device counts (MikroTik) or full controller readings (UniFi / Omada).
 */
import { Plus, RefreshCw, Router as RouterIcon, Server, Wifi, WifiOff } from "lucide-react";
import { useState } from "react";
import { patch, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { Alert, Badge, Button, Card, ErrorState, Field, Input, Loading, Modal, PageHeader, Select, Stat, Table, Tabs, useToast } from "./ui";

const VENDORS = [{ value: "", label: "Not chosen yet (decide later)" }, { value: "mikrotik", label: "MikroTik" },
  { value: "unifi", label: "Ubiquiti UniFi" }, { value: "omada", label: "TP-Link Omada" }, { value: "ruijie", label: "Ruijie / Reyee" },
  { value: "other", label: "Other brand" }];
const PURPOSES = [{ value: "hotspot", label: "Hotspot venue" }, { value: "home", label: "Home customers" }, { value: "both", label: "Both" }];
const EMPTY = { name: "", vendor: "", purpose: "hotspot", make_model: "", router: "", router_port: "", location: "", ip_address: "",
  mac_address: "", ssid: "", max_clients: "50", radio_name: "", controller: "", monitoring_enabled: true, latitude: "", longitude: "" };

function ago(v?: string | null) {
  if (!v) return "never";
  const s = Math.max(0, Math.round((Date.now() - new Date(v).getTime()) / 1000));
  return s < 90 ? "just now" : s < 3600 ? `${Math.round(s / 60)} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} days ago`;
}
const tone = (s: string) => (s === "online" ? "green" : s === "offline" ? "red" : "slate");
const label = (s: string) => (s === "online" ? "Online" : s === "offline" ? "Down" : "Not checked");

export default function AccessPointsBoard() {
  const toast = useToast();
  const { can } = useAuth();
  const manage = can("network.manage") || can("hotspot.manage");
  const control = can("network.provision");
  const [tab, setTab] = useState("aps");
  const [status, setStatus] = useState("");
  const list = useApi<any>(`/network/access-points/?page_size=300${status ? `&status=${status}` : ""}`);
  const sum = useApi<any>("/network/access-points/summary/");
  const ctrls = useApi<any>("/network/ap-controllers/?page_size=100");
  const routers = useApi<any>(manage ? "/network/routers/?page_size=200" : null);
  const locations = useApi<any>(manage ? "/hotspot/locations/?page_size=300" : null);
  const reload = () => { list.reload(); sum.reload(); ctrls.reload(); };

  const [edit, setEdit] = useState<any>(null);
  const [form, setForm] = useState<any>(EMPTY);
  const open = (ap?: any) => {
    setEdit(ap ?? {});
    setForm(ap ? Object.fromEntries(Object.keys(EMPTY).map((k) => [k, ap[k] ?? (EMPTY as any)[k]])) : EMPTY);
  };
  const set = (k: string, v: any) => setForm((f: any) => ({ ...f, [k]: v }));
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    const body: any = { ...form };
    for (const k of ["router", "location", "controller", "latitude", "longitude", "ip_address"]) if (body[k] === "") body[k] = null;
    if (!["unifi", "omada", "ruijie"].includes(body.vendor)) body.controller = null;
    body.max_clients = Number(body.max_clients || 0);
    try {
      if (edit?.id) await patch(`/network/access-points/${edit.id}/`, body); else await post("/network/access-points/", body);
      toast(edit?.id ? "Access point updated" : "Access point added — it will be checked within 2 minutes", "success");
      setEdit(null); reload();
    } catch (x: any) { toast(x.message, "error"); }
  };
  const act = async (fn: () => Promise<any>, ok: string) => {
    try { const r = await fn(); toast(r?.detail || ok, "success"); reload(); } catch (x: any) { toast(x.message, "error"); }
  };

  const [ctrl, setCtrl] = useState<any>(null);
  const [cform, setCform] = useState<any>({});
  const saveCtrl = async (e: React.FormEvent) => {
    e.preventDefault();
    const body: any = { ...cform };
    if (body.vendor === "omada") body.extra = { omadac_id: body.omadac_id || "" };
    delete body.omadac_id;
    if (!body.password) delete body.password;
    try {
      if (ctrl?.id) await patch(`/network/ap-controllers/${ctrl.id}/`, body); else await post("/network/ap-controllers/", body);
      toast("Controller saved — use Test to check the connection", "success"); setCtrl(null); ctrls.reload();
    } catch (x: any) { toast(x.message, "error"); }
  };

  const s = sum.data ?? {};
  const rows: any[] = list.data?.results ?? [];
  const opt = (d: any, lab: (r: any) => string) => [{ value: "", label: "—" }, ...((d?.results ?? []).map((r: any) => ({ value: r.id, label: lab(r) })))];
  const vendorCtrls = (ctrls.data?.results ?? []).filter((c: any) => c.vendor === form.vendor);

  return (
    <div className="space-y-6">
      <PageHeader title="Access points" subtitle="Checked automatically every 2 minutes. You can add them before choosing the brand — they're watched through their MikroTik router until you do."
        actions={<div className="flex gap-2">
          {manage && <Button variant="outline" onClick={() => act(() => post("/network/access-points/check-now/", {}), "Checked")}><RefreshCw className="h-4 w-4" />Check now</Button>}
          {manage && <Button variant="outline" onClick={() => act(() => post("/ops/access-points/refresh-ips/", {}), "Addresses refreshed from the routers")}>Refresh IPs</Button>}
          {manage && <Button onClick={() => open()}><Plus className="h-4 w-4" />Add access point</Button>}
        </div>} />

      <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5">
        <button className="text-left" onClick={() => setStatus("online")}><Stat label="Online" value={s.online ?? "—"} icon={Wifi} tone="green" /></button>
        <button className="text-left" onClick={() => setStatus("offline")}><Stat label="Down" value={s.offline ?? "—"} icon={WifiOff} tone="red" /></button>
        <button className="text-left" onClick={() => setStatus("unknown")}><Stat label="Not checked" value={s.unknown ?? "—"} icon={RouterIcon} tone="slate" hint="Missing address/router, or router unreachable" /></button>
        <Stat label="Devices connected" value={s.devices_connected ?? "—"} icon={Wifi} tone="blue" hint={s.nearly_full ? `${s.nearly_full} nearly full` : undefined} />
        <Stat label="Brand not chosen" value={s.brand_not_chosen ?? "—"} icon={Server} tone="amber" hint="Choose it once bought" />
      </div>

      <Tabs value={tab} onChange={setTab} tabs={[{ value: "aps", label: "Access points" }, { value: "controllers", label: "Controllers (UniFi / Omada)" }]} />

      {tab === "aps" && (
        <Card title="Access points" action={<Select aria-label="Show" value={status} onChange={(e) => setStatus(e.target.value)} options={[{ value: "", label: "All" }, { value: "online", label: "Online" }, { value: "offline", label: "Down" }, { value: "unknown", label: "Not checked" }]} />}>
          {list.error ? <ErrorState error={list.error} retry={list.reload} /> : list.loading && !list.data ? <Loading /> : (
            <Table rows={rows} empty="No access points yet. Add one — you can choose the brand later." columns={[
              { key: "name", label: "Access point", render: (a: any) => <div><div className="font-medium">{a.name}</div><div className="text-xs text-slate-500">{a.vendor_label}{a.make_model ? ` · ${a.make_model}` : ""} · {a.purpose_label}</div></div> },
              { key: "where", label: "Where", render: (a: any) => <div className="text-sm">{a.location_name || "—"}<div className="text-xs text-slate-500">{a.router_name ? `via ${a.router_name}${a.router_port ? ` (${a.router_port})` : ""}` : "no router set"}</div></div> },
              { key: "status", label: "Status", render: (a: any) => <div><Badge tone={tone(a.status)}>{label(a.status)}</Badge>{a.last_error && a.status !== "online" && <div className="mt-1 max-w-[220px] text-xs text-slate-500">{a.last_error}</div>}</div> },
              { key: "devices", label: "Devices", render: (a: any) => a.status !== "online" ? "—" : (a.vendor === "mikrotik" || a.checked_via === "controller")
                ? <span className={a.load_percent >= 90 ? "font-semibold text-red-600" : ""}>{a.connected_clients} / {a.max_clients}</span>
                : <span className="text-xs text-slate-500" title="Choose MikroTik, or add the UniFi/Omada controller, to count devices">not counted</span> },
              { key: "serves", label: "Serves", render: (a: any) => <span className="text-xs">{a.serves?.home_customers ? `${a.serves.home_customers} homes` : ""}{a.serves?.home_customers && a.serves?.wifi_users_now ? " · " : ""}{a.serves?.wifi_users_now ? `${a.serves.wifi_users_now} Wi-Fi users now` : ""}{!a.serves?.home_customers && !a.serves?.wifi_users_now ? "—" : ""}</span> },
              { key: "ping", label: "Response", render: (a: any) => a.ping_ms != null && a.status === "online" ? `${Math.round(a.ping_ms)} ms` : "—" },
              { key: "seen", label: "Last seen", render: (a: any) => <span title={`Checked ${dt(a.last_checked_at)} via ${a.checked_via || "—"}`}>{ago(a.last_seen_at)}</span> },
              { key: "actions", label: "", render: (a: any) => <div className="flex justify-end gap-1.5">
                {a.ip_address && <Button size="sm" variant="outline" onClick={() => window.open(`http://${a.ip_address}`, "_blank", "noopener")} title="Opens its own page — works from the site network or the management VPN">Access</Button>}
                {control && <Button size="sm" variant="outline" disabled={!a.can_restart} title={a.can_restart ? "" : "Add its controller, or the PoE port that powers it"} onClick={() => act(() => post(`/network/access-points/${a.id}/restart/`, {}), "Restarting")}><RefreshCw className="h-4 w-4" />Restart</Button>}
                {manage && <Button size="sm" variant="ghost" onClick={() => open(a)}>Edit</Button>}
              </div> },
            ]} />
          )}
        </Card>
      )}

      {tab === "controllers" && (
        <Card title="Controllers" subtitle="UniFi and Omada access points are managed through a controller. Add it here once you've set it up — NetPilot then reads status, devices and firmware from it and can restart access points."
          action={manage && <Button size="sm" onClick={() => { setCtrl({}); setCform({ vendor: "unifi", site: "default", verify_tls: true }); }}><Plus className="h-4 w-4" />Add controller</Button>}>
          <Table rows={ctrls.data?.results ?? []} empty="No controllers yet. MikroTik and 'not chosen yet' access points don't need one." columns={[
            { key: "name", label: "Controller", render: (c: any) => <div><div className="font-medium">{c.name}</div><div className="text-xs text-slate-500">{c.vendor_label} · {c.url}</div></div> },
            { key: "access_points", label: "Access points" },
            { key: "state", label: "Connection", render: (c: any) => c.last_error ? <span className="text-xs text-red-600">{c.last_error}</span> : c.last_ok_at ? <Badge tone="green">OK {ago(c.last_ok_at)}</Badge> : <Badge tone="slate">Not tested</Badge> },
            { key: "actions", label: "", render: (c: any) => <div className="flex justify-end gap-1.5">
              <Button size="sm" variant="outline" onClick={() => act(() => post(`/network/ap-controllers/${c.id}/test/`, {}), "Connected")}>Test</Button>
              {manage && <Button size="sm" variant="ghost" onClick={() => { setCtrl(c); setCform({ ...c, password: "", omadac_id: c.extra?.omadac_id ?? "" }); }}>Edit</Button>}
            </div> },
          ]} />
        </Card>
      )}

      <Modal open={!!edit} onClose={() => setEdit(null)} title={edit?.id ? `Edit ${edit.name}` : "Add an access point"} wide>
        <form onSubmit={save} className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Name"><Input required value={form.name} placeholder="e.g. Kitengela Mall – Food court" onChange={(e) => set("name", e.target.value)} /></Field>
            <Field label="Used for"><Select value={form.purpose} onChange={(e) => set("purpose", e.target.value)} options={PURPOSES} /></Field>
            <Field label="Brand" hint="Leave as 'Not chosen yet' until you buy it — it's still monitored through the router"><Select value={form.vendor} onChange={(e) => set("vendor", e.target.value)} options={VENDORS} /></Field>
            <Field label="Model (optional)"><Input value={form.make_model} placeholder="e.g. cAP ax, U6 Lite, EAP245" onChange={(e) => set("make_model", e.target.value)} /></Field>
            <Field label="MikroTik router it's plugged into"><Select value={form.router ?? ""} onChange={(e) => set("router", e.target.value)} options={opt(routers.data, (r) => r.name)} /></Field>
            <Field label="Router port (PoE)" hint="e.g. ether5 — lets NetPilot restart it by power-cycling the port"><Input value={form.router_port} onChange={(e) => set("router_port", e.target.value)} /></Field>
            <Field label="Fixed IP address" hint="Reserve it on the router so it never changes"><Input value={form.ip_address ?? ""} placeholder="192.168.88.20" onChange={(e) => set("ip_address", e.target.value)} /></Field>
            <Field label="MAC address" hint="On its label"><Input value={form.mac_address} placeholder="24:5A:4C:11:22:33" onChange={(e) => set("mac_address", e.target.value)} /></Field>
            {form.purpose !== "home" && <Field label="Hotspot venue"><Select value={form.location ?? ""} onChange={(e) => set("location", e.target.value)} options={opt(locations.data, (l) => l.name)} /></Field>}
            <Field label="Wi-Fi name (SSID)"><Input value={form.ssid} onChange={(e) => set("ssid", e.target.value)} /></Field>
            <Field label="Maximum devices" hint="From its specification; you're warned at 90%"><Input type="number" min="0" value={form.max_clients} onChange={(e) => set("max_clients", e.target.value)} /></Field>
            {form.vendor === "mikrotik" && <Field label="Name in the router's Wi-Fi list" hint="Its CAPsMAN/Wi-Fi interface name, used to count its devices"><Input value={form.radio_name} placeholder="e.g. cap-foodcourt" onChange={(e) => set("radio_name", e.target.value)} /></Field>}
            {["unifi", "omada", "ruijie"].includes(form.vendor) && <Field label="Controller" hint={vendorCtrls.length ? "" : "Add the controller in the Controllers tab first (or later)"}><Select value={form.controller ?? ""} onChange={(e) => set("controller", e.target.value)} options={[{ value: "", label: "None yet" }, ...vendorCtrls.map((c: any) => ({ value: c.id, label: c.name }))]} /></Field>}
            <Field label="Latitude (optional)"><Input value={form.latitude ?? ""} onChange={(e) => set("latitude", e.target.value)} /></Field>
            <Field label="Longitude (optional)"><Input value={form.longitude ?? ""} onChange={(e) => set("longitude", e.target.value)} /></Field>
          </div>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={!!form.monitoring_enabled} onChange={(e) => set("monitoring_enabled", e.target.checked)} />Monitor it and alert when it's down</label>
          <Alert tone="info">Set the access point to <b>Access Point / Bridge mode</b> (not Router mode), so every user goes through the MikroTik router — that's what keeps payments and cut-offs working.</Alert>
          <Button type="submit">{edit?.id ? "Save" : "Add access point"}</Button>
        </form>
      </Modal>

      <Modal open={!!ctrl} onClose={() => setCtrl(null)} title={ctrl?.id ? `Edit ${ctrl.name}` : "Add a controller"}>
        <form onSubmit={saveCtrl} className="space-y-3">
          <Field label="Brand" hint="Omada and Ruijie also have their own pages under Devices, with device import and Wi-Fi portal setup"><Select value={cform.vendor} onChange={(e) => setCform({ ...cform, vendor: e.target.value })} options={[{ value: "unifi", label: "Ubiquiti UniFi" }, { value: "omada", label: "TP-Link Omada" }, ...(cform.vendor === "ruijie" ? [{ value: "ruijie", label: "Ruijie / Reyee Cloud" }] : [])]} /></Field>
          <Field label="Name"><Input required value={cform.name ?? ""} placeholder="e.g. Office UniFi" onChange={(e) => setCform({ ...cform, name: e.target.value })} /></Field>
          <Field label="Address" hint="e.g. https://192.168.88.5:8443 or the cloud address"><Input required value={cform.url ?? ""} onChange={(e) => setCform({ ...cform, url: e.target.value })} /></Field>
          <Field label={cform.vendor === "omada" ? "Site ID" : "Site name"}><Input value={cform.site ?? "default"} onChange={(e) => setCform({ ...cform, site: e.target.value })} /></Field>
          {cform.vendor === "omada" && <Field label="Controller ID (omadac ID)"><Input value={cform.omadac_id ?? ""} onChange={(e) => setCform({ ...cform, omadac_id: e.target.value })} /></Field>}
          <Field label={cform.vendor === "omada" ? "Open API client ID" : "Username"} hint="Create a separate user for NetPilot"><Input required value={cform.username ?? ""} autoComplete="off" onChange={(e) => setCform({ ...cform, username: e.target.value })} /></Field>
          <Field label={cform.vendor === "omada" ? "Open API client secret" : "Password"} hint={ctrl?.has_password ? "Leave blank to keep the saved one" : "Stored encrypted"}><Input type="password" autoComplete="new-password" value={cform.password ?? ""} onChange={(e) => setCform({ ...cform, password: e.target.value })} /></Field>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={cform.verify_tls !== false} onChange={(e) => setCform({ ...cform, verify_tls: e.target.checked })} />Check its security certificate (untick only for a self-signed controller on your own network)</label>
          <Button type="submit">Save controller</Button>
        </form>
      </Modal>
    </div>
  );
}
