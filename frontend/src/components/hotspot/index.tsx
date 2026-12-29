"use client";
import { confirmAction } from "@/components/Dialogs";
import { useState } from "react";
import Link from "next/link";
import { QRCodeCanvas } from "qrcode.react";
import { Activity, CheckCircle2, CircleDashed, Download, MapPin, RefreshCw, Router as RouterIcon, Smartphone, Users, Wallet, Wifi, XCircle } from "lucide-react";
import { Bars, Lines, MoneyChart } from "@/components/Charts";
import { Alert, Badge, Button, Card, Empty, Field, Input, Loading, Modal, Select, Stat, Table, useToast, ErrorState } from "@/components/ui";
import { api, download, get, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt, kes, money } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const SITE = typeof window !== "undefined" ? window.location.origin : "";
export const PAY_TONE: Record<string, string> = { paid: "green", pending: "amber", failed: "red" };
export const NET_TONE: Record<string, string> = { online: "green", offline: "red", down: "red", degraded: "amber", unknown: "slate", none: "slate" };

function useLocations() {
  const { data } = useApi<any>("/hotspot/locations/?page_size=200");
  return (data?.results ?? data ?? []) as any[];
}

export function LocationFilter({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const locs = useLocations();
  return <Select value={value} onChange={(e) => onChange(e.target.value)} placeholder="All locations" options={locs.map((l) => ({ value: String(l.id), label: l.name }))} />;
}

const mb = (v: number | null | undefined) => (v == null ? "Unlimited" : v >= 1024 ? `${(v / 1024).toFixed(v % 1024 ? 1 : 0)} GB` : `${v} MB`);
const mins = (m: number) => (m >= 1440 ? `${Math.round(m / 1440)} day${m >= 2880 ? "s" : ""}` : m >= 60 ? `${+(m / 60).toFixed(1)} hour${m >= 120 ? "s" : ""}` : `${m} min`);

// ------------------------------------------------------------------ overview
export function Overview() {
  const { data: d, loading, reload } = useApi<any>("/hotspot/admin/overview/");
  if (loading && !d) return <Loading />;
  if (!d) return null;
  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat icon={Users} label="Active customers" value={d.active_customers} hint={`${d.active_devices} devices online now`} tone="green" />
        {d.money_visible && <Stat icon={Wallet} label="Today's revenue" value={money(d.revenue_today)} hint="Verified M-Pesa payments" />}
        <Stat icon={MapPin} label="Active locations" value={d.active_locations} hint={`of ${d.total_locations} · routers ${d.routers_online}/${d.routers_total} online`} tone="blue" />
        <Stat icon={Smartphone} label="Today's purchases" value={d.purchases_today} hint={`${d.pending_today} pending · ${d.failed_today} failed`} tone="amber" />
      </div>
      {d.codes_waiting_for_router > 0 && <Alert tone="warning" className="mt-4">{d.codes_waiting_for_router} paid Wi-Fi code{d.codes_waiting_for_router === 1 ? " is" : "s are"} waiting for a venue router that's offline. They're sent automatically every 3 minutes once it's back; guests can still sign in through the Wi-Fi page.</Alert>}
      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2" title={d.money_visible ? "Revenue, last 7 days" : "Purchases, last 7 days"} action={<Button size="sm" variant="ghost" onClick={reload}><RefreshCw className="h-4 w-4" /></Button>}>
          {d.money_visible ? <MoneyChart><Bars data={d.last_7_days.map((r: any) => ({ ...r, day: r.date.slice(5) }))} x="day" y="revenue" format={(v) => `KSh ${Number(v).toLocaleString()}`} /></MoneyChart>
            : <Bars data={d.last_7_days.map((r: any) => ({ day: r.date.slice(5), Purchases: r.purchases }))} x="day" y="Purchases" />}
        </Card>
        <Card title="Locations now">
          <ul className="divide-y divide-slate-100 text-sm dark:divide-white/10">{d.locations.map((l: any) => (
            <li key={l.id} className="flex items-center justify-between py-2"><span className="flex items-center gap-2"><span className={`h-2 w-2 rounded-full ${l.status === "online" ? "bg-emerald-500" : l.status === "offline" ? "bg-red-500" : "bg-slate-300"}`} />{l.name}</span>
              <span className="text-slate-500">{l.live} online{d.money_visible && <> · {money(l.revenue_today)}</>}</span></li>))}</ul>
          <Link className="link mt-3 inline-block text-sm" href="/admin/hotspot/locations">All locations →</Link>
        </Card>
      </div>
      <Card title="Recent hotspot transactions" action={<Link className="link text-sm" href="/admin/hotspot/payments">All payments →</Link>}>
        <Table rows={d.recent} empty="No purchases yet." columns={[
          { key: "customer", label: "Customer", render: (r: any) => <span className="font-mono">{r.customer}</span> },
          { key: "package", label: "Package" }, { key: "location", label: "Location" },
          { key: "amount", label: "Amount", render: (r: any) => (r.amount == null ? "—" : money(r.amount)) },
          { key: "status", label: "Payment", render: (r: any) => <Badge tone={PAY_TONE[r.status]}>{r.status === "paid" ? "Paid" : r.status === "pending" ? "Pending" : "Failed"}</Badge> },
          { key: "at", label: "When", render: (r: any) => dt(r.at) }]} />
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------ locations + new-location wizard
export function SetupWizard({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: (r: any) => void }) {
  const toast = useToast();
  const { data: pk } = useApi<any>(open ? "/hotspot/admin/packages/" : null);
  const { data: rt } = useApi<any>(open ? "/network/router-choices/" : null);
  const [f, setF] = useState<any>({ venue_type: "restaurant", free_minutes: 0, packages: [], router_mode: "existing", new_router: { method: "radius", api_port: 8729 } });
  const [busy, setBusy] = useState(false);
  const set = (k: string, v: any) => setF((x: any) => ({ ...x, [k]: v }));
  const setR = (k: string, v: any) => setF((x: any) => ({ ...x, new_router: { ...x.new_router, [k]: v } }));
  const packages = (pk?.results ?? []).filter((p: any) => p.is_active);
  const routers = rt?.results ?? rt ?? [];
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const body: any = { ...f };
      if (f.router_mode === "existing") delete body.new_router; else delete body.router;
      if (f.router_mode === "none") { delete body.router; delete body.new_router; }
      onDone(await post("/hotspot/admin/locations/setup/", body));
      toast("Location created — its packages are live on the Wi-Fi page now");
    } catch (err: any) { toast(err.message, "error"); }
    setBusy(false);
  };
  return (
    <Modal open={open} onClose={onClose} title="New hotspot location" wide>
      <form className="space-y-5" onSubmit={submit} data-no-edit-pause>
        <section className="grid gap-3 md:grid-cols-2">
          <h3 className="font-semibold md:col-span-2">1. Where</h3>
          <Field label="Location name"><Input required value={f.name ?? ""} onChange={(e) => set("name", e.target.value)} placeholder="e.g. Java House Thika Road" /></Field>
          <Field label="Venue type"><Select value={f.venue_type} onChange={(e) => set("venue_type", e.target.value)} options={["mall", "restaurant", "campus", "transport", "estate", "public", "event", "other"].map((v) => ({ value: v, label: v[0].toUpperCase() + v.slice(1) }))} /></Field>
          <Field label="Address" className="md:col-span-2"><Input required value={f.address ?? ""} onChange={(e) => set("address", e.target.value)} /></Field>
          <Field label="Latitude (optional)"><Input value={f.latitude ?? ""} onChange={(e) => set("latitude", e.target.value)} /></Field>
          <Field label="Longitude (optional)"><Input value={f.longitude ?? ""} onChange={(e) => set("longitude", e.target.value)} /></Field>
        </section>
        <section className="space-y-3">
          <h3 className="font-semibold">2. MikroTik router</h3>
          <div className="flex flex-wrap gap-2">{[["existing", "Use a registered router"], ["new", "Register a new router"], ["none", "Add router later"]].map(([v, l]) => (
            <Button key={v} type="button" size="sm" variant={f.router_mode === v ? "primary" : "outline"} onClick={() => set("router_mode", v)}>{l}</Button>))}</div>
          {f.router_mode === "existing" && <Field label="Router"><Select value={f.router ?? ""} onChange={(e) => set("router", e.target.value)} placeholder="Choose a router" options={routers.map((r: any) => ({ value: String(r.id), label: `${r.name} · ${r.role} router · ${r.status}` }))} /></Field>}
          {f.router_mode === "new" && <div className="grid gap-3 md:grid-cols-2">
            <Field label="Router name"><Input value={f.new_router.name ?? ""} onChange={(e) => setR("name", e.target.value)} placeholder="e.g. JAVA-THIKA-hAP" /></Field>
            <Field label="IP address / hostname" hint="Reachable from NetPilot, ideally over your management VPN"><Input value={f.new_router.host ?? ""} onChange={(e) => setR("host", e.target.value)} /></Field>
            <Field label="Login method"><Select value={f.new_router.method} onChange={(e) => setR("method", e.target.value)} options={[{ value: "radius", label: "RADIUS (recommended)" }, { value: "api", label: "Router API" }]} /></Field>
            <Field label="Model (optional)"><Input value={f.new_router.model ?? ""} onChange={(e) => setR("model", e.target.value)} placeholder="hAP ax², RB4011…" /></Field>
            <Field label="API username" hint="The limited 'netpilot' user from the setup script, never admin"><Input value={f.new_router.api_username ?? ""} onChange={(e) => setR("api_username", e.target.value)} /></Field>
            <Field label="API password" hint="Stored encrypted; never shown again"><Input type="password" autoComplete="new-password" value={f.new_router.api_password ?? ""} onChange={(e) => setR("api_password", e.target.value)} /></Field>
          </div>}
        </section>
        <section className="space-y-3">
          <h3 className="font-semibold">3. Packages sold here</h3>
          {!pk ? <Loading /> : <div className="grid gap-2 sm:grid-cols-2">{packages.map((p: any) => (
            <label key={p.id} className="flex cursor-pointer items-center gap-3 rounded-xl border border-slate-200 p-3 text-sm dark:border-white/10">
              <input type="checkbox" checked={f.packages.includes(p.id)} onChange={(e) => set("packages", e.target.checked ? [...f.packages, p.id] : f.packages.filter((x: number) => x !== p.id))} />
              <span className="flex-1"><b>{p.name}</b><span className="block text-xs text-slate-500">{kes(p.price)} · {mins(p.minutes)} · {p.download_mbps} Mbps · {mb(p.data_cap_mb)}</span></span></label>))}</div>}
          <div className="grid gap-3 md:grid-cols-3">
            <Field label="Free minutes per phone per day" hint="0 = off"><Input type="number" min={0} value={f.free_minutes} onChange={(e) => set("free_minutes", e.target.value)} /></Field>
            <Field label="Venue owner's share %"><Input type="number" min={0} max={100} value={f.commission_percent ?? 20} onChange={(e) => set("commission_percent", e.target.value)} /></Field>
            <Field label="Sign-in page title"><Input value={f.portal_title ?? ""} onChange={(e) => set("portal_title", e.target.value)} placeholder={f.name ? `${f.name} Wi-Fi` : "NetPilot Wi-Fi"} /></Field>
          </div>
        </section>
        <div className="flex justify-end gap-2"><Button type="button" variant="ghost" onClick={onClose}>Cancel</Button><Button type="submit" loading={busy}>Create location</Button></div>
      </form>
    </Modal>
  );
}

export function Sticker({ loc }: { loc: any }) {
  const url = `${SITE}/wifi/${loc.slug}`;
  const save = () => { const c = document.getElementById(`np-sticker-${loc.id}`) as HTMLCanvasElement; const a = document.createElement("a"); a.href = c.toDataURL("image/png"); a.download = `wifi-${loc.slug}.png`; a.click(); };
  return (
    <div className="flex flex-wrap items-center gap-4 rounded-xl border border-slate-200 p-4 dark:border-white/10">
      <QRCodeCanvas id={`np-sticker-${loc.id}`} value={url} size={140} marginSize={2} />
      <div className="space-y-1 text-sm">
        <p className="font-semibold">Wall sticker for {loc.name}</p>
        <p className="text-slate-500">For phones that don't open the sign-in page by themselves: scan this, or join “{loc.portal_title}” and type <b>wifi.login</b>.</p>
        <p className="break-all text-xs text-slate-400">{url}</p>
        <Button size="sm" variant="outline" onClick={save}><Download className="h-4 w-4" />Download QR</Button>
      </div>
    </div>
  );
}

export function RouterConfig({ loc, onClose }: { loc: any; onClose: () => void }) {
  const toast = useToast();
  const { data: script } = useApi<string>(`/hotspot/admin/locations/${loc.id}/router-script/`);
  return (
    <Modal open onClose={onClose} title={`MikroTik setup — ${loc.name}`} wide>
      <div className="space-y-4 text-sm">
        <Alert tone="info">Paste this into the router's terminal after replacing the values in &lt;angle brackets&gt;. It sets up the guest network (DHCP, DNS), the hotspot, the walled garden (portal + M-Pesa reachable before paying), RADIUS and a limited API user. Then upload the sign-in page as <b>hotspot/login.html</b>.</Alert>
        <pre className="max-h-80 overflow-auto rounded-xl bg-slate-900 p-4 text-xs text-slate-100">{typeof script === "string" ? script : "Loading…"}</pre>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" onClick={() => download(`/hotspot/admin/locations/${loc.id}/router-script/?download=1`, `netpilot-hotspot-${loc.slug}.rsc`)}><Download className="h-4 w-4" />Router script (.rsc)</Button>
          <Button size="sm" variant="outline" onClick={() => download(`/hotspot/admin/locations/${loc.id}/router-script/?file=login&download=1`, "login.html")}><Download className="h-4 w-4" />Sign-in page (login.html)</Button>
          <Button size="sm" variant="ghost" onClick={() => { navigator.clipboard?.writeText(String(script ?? "")); toast("Copied"); }}>Copy script</Button>
        </div>
        <Sticker loc={loc} />
      </div>
    </Modal>
  );
}

// ------------------------------------------------------------------ packages & bandwidth
function PackageForm({ pkg, onClose, onSaved }: { pkg?: any; onClose: () => void; onSaved: () => void }) {
  const toast = useToast();
  const locs = useLocations();
  const [f, setF] = useState<any>(pkg ? { ...pkg, locations: pkg.locations.map((l: any) => l.id) } : { minutes: 60, download_mbps: 5, upload_mbps: 2, devices: 1, data_cap_mb: "", locations: [] });
  const [busy, setBusy] = useState(false);
  const set = (k: string, v: any) => setF((x: any) => ({ ...x, [k]: v }));
  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true);
    const body = { name: f.name, price: f.price, minutes: f.minutes, download_mbps: f.download_mbps, upload_mbps: f.upload_mbps, devices: f.devices, data_cap_mb: f.data_cap_mb || null, locations: f.locations, is_active: f.is_active ?? true };
    try {
      const r = pkg ? await api(`/hotspot/admin/packages/${pkg.id}/`, { method: "PATCH", json: body }) : await post("/hotspot/admin/packages/", body);
      toast(pkg ? (r.pushed?.routers_failed?.length ? `Saved; couldn't reach ${r.pushed.routers_failed.join(", ")} — retry later` : "Package updated") : "Package created and live at the chosen locations");
      onSaved(); onClose();
    } catch (err: any) { toast(err.message, "error"); }
    setBusy(false);
  };
  return (
    <Modal open onClose={onClose} title={pkg ? `Edit ${pkg.name}` : "New Wi-Fi package"} wide>
      <form className="space-y-4" onSubmit={save} data-no-edit-pause>
        <div className="grid gap-3 md:grid-cols-3">
          <Field label="Name" className="md:col-span-2"><Input required value={f.name ?? ""} onChange={(e) => set("name", e.target.value)} placeholder="Wi-Fi 2 hours" /></Field>
          <Field label="Price (KSh)"><Input required type="number" min={1} value={f.price ?? ""} onChange={(e) => set("price", e.target.value)} /></Field>
          <Field label="Time (minutes)" hint="60 = 1 hour, 1440 = 1 day"><Input required type="number" min={1} value={f.minutes} onChange={(e) => set("minutes", e.target.value)} /></Field>
          <Field label="Download speed (Mbps)"><Input type="number" min={0.5} step={0.5} value={f.download_mbps} onChange={(e) => set("download_mbps", e.target.value)} /></Field>
          <Field label="Upload speed (Mbps)"><Input type="number" min={0.5} step={0.5} value={f.upload_mbps} onChange={(e) => set("upload_mbps", e.target.value)} /></Field>
          <Field label="Data bundle (MB)" hint="Blank = unlimited within the time"><Input type="number" min={0} value={f.data_cap_mb ?? ""} onChange={(e) => set("data_cap_mb", e.target.value)} /></Field>
          <Field label="Devices per purchase"><Input type="number" min={1} max={10} value={f.devices} onChange={(e) => set("devices", e.target.value)} /></Field>
          {pkg && <Field label="On sale"><Select value={String(f.is_active)} onChange={(e) => set("is_active", e.target.value === "true")} options={[{ value: "true", label: "Yes" }, { value: "false", label: "No (hidden)" }]} /></Field>}
        </div>
        <div><p className="mb-2 text-sm font-semibold">Sold at</p><div className="flex flex-wrap gap-2">{locs.map((l) => (
          <label key={l.id} className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-1.5 text-sm dark:border-white/10"><input type="checkbox" checked={f.locations.includes(l.id)} onChange={(e) => set("locations", e.target.checked ? [...f.locations, l.id] : f.locations.filter((x: number) => x !== l.id))} />{l.name}</label>))}</div></div>
        <div className="flex justify-end gap-2"><Button type="button" variant="ghost" onClick={onClose}>Cancel</Button><Button type="submit" loading={busy}>Save</Button></div>
      </form>
    </Modal>
  );
}

export function Packages({ bandwidth = false }: { bandwidth?: boolean }) {
  const { can } = useAuth();
  const { data, reload, error } = useApi<any>("/hotspot/admin/packages/");
  const [edit, setEdit] = useState<any>(null);
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  const manage = can("hotspot.manage");
  return (
    <Card title={bandwidth ? "Speed, data and device limits per package" : "Wi-Fi packages"} subtitle={bandwidth ? "Speeds are applied on every router; data bundles and time are enforced by the router and re-checked by NetPilot every few minutes." : "A package goes on sale at the chosen locations the moment you save it."}
      action={manage && !bandwidth && <Button size="sm" onClick={() => setEdit({})}>New package</Button>}>
      <Table rows={data.results} empty="No Wi-Fi packages yet." columns={[
        { key: "name", label: "Package", render: (p: any) => <span className="font-medium">{p.name}{!p.is_active && <Badge tone="slate" className="ml-2">hidden</Badge>}</span> },
        ...(bandwidth ? [] : [{ key: "price", label: "Price", render: (p: any) => kes(p.price) }]),
        { key: "minutes", label: "Time", render: (p: any) => mins(p.minutes) },
        { key: "speed", label: "Speed (down / up)", render: (p: any) => `${p.download_mbps} / ${p.upload_mbps} Mbps` },
        { key: "data", label: "Data", render: (p: any) => mb(p.data_cap_mb) },
        { key: "devices", label: "Devices" },
        ...(bandwidth ? [{ key: "rate_limit", label: "Router rate limit", render: (p: any) => <span className="font-mono text-xs">{p.rate_limit}</span> }]
          : [{ key: "locations", label: "Locations", render: (p: any) => p.locations.length ? p.locations.map((l: any) => l.name).join(", ") : <span className="text-slate-400">none</span> },
             { key: "sold", label: "Sold (30 days)", render: (p: any) => p.sold_30d ?? 0 }]),
        ...(manage ? [{ key: "act", label: "", render: (p: any) => <Button size="sm" variant="outline" onClick={() => setEdit(p)}>{bandwidth ? "Change limits" : "Edit"}</Button> }] : []),
      ]} />
      {edit && <PackageForm pkg={edit.id ? edit : undefined} onClose={() => setEdit(null)} onSaved={reload} />}
    </Card>
  );
}

// ------------------------------------------------------------------ subscribers
export function Subscribers() {
  const [q, setQ] = useState("");
  const [loc, setLoc] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const qs = new URLSearchParams({ ...(q ? { search: q } : {}), ...(loc ? { location: loc } : {}) }).toString();
  const { data } = useApi<any>(`/hotspot/admin/subscribers/?${qs}`, [qs]);
  const { data: det } = useApi<any>(open ? `/hotspot/admin/subscribers/${open}/` : null, [open]);
  return (
    <div className="space-y-6">
      <Card title="Hotspot customers" subtitle={data ? `${data.count} customers · ${data.online_now} online now. Numbers are partly hidden for privacy.` : ""}
        action={<div className="flex gap-2" data-no-edit-pause><Input placeholder="Search phone" value={q} onChange={(e) => setQ(e.target.value)} /><LocationFilter value={loc} onChange={setLoc} /></div>}>
        {!data ? <Loading /> : <Table rows={data.results.map((r: any) => ({ ...r, id: r.phone }))} onRowClick={(r: any) => setOpen(r.phone)} empty="No hotspot customers yet." columns={[
          { key: "customer", label: "Customer", render: (r: any) => <span className="font-mono">{r.customer}</span> },
          { key: "online", label: "", render: (r: any) => r.online ? <Badge tone="green">online</Badge> : null },
          { key: "purchases", label: "Purchases" }, { key: "spent", label: "Spent", render: (r: any) => (r.spent == null ? "—" : money(r.spent)) },
          { key: "last_location", label: "Last location" }, { key: "last_seen", label: "Last seen", render: (r: any) => dt(r.last_seen) },
          { key: "first_seen", label: "Customer since", render: (r: any) => dt(r.first_seen) }]} />}
      </Card>
      {open && det && <Modal open onClose={() => setOpen(null)} title={`Customer ${det.customer}`} wide>
        <div className="space-y-4">
          <h3 className="font-semibold">Purchases</h3>
          <Table rows={det.purchases} columns={[{ key: "at", label: "When", render: (r: any) => dt(r.at) }, { key: "package", label: "Package" }, { key: "location", label: "Location" }, { key: "amount", label: "Amount", render: (r: any) => (r.amount == null ? "—" : money(r.amount)) }, { key: "status", label: "Payment", render: (r: any) => <Badge tone={PAY_TONE[r.status]}>{r.status}</Badge> }]} />
          <h3 className="font-semibold">Sessions</h3>
          <Table rows={det.sessions} columns={[{ key: "started_at", label: "Started", render: (r: any) => dt(r.started_at) }, { key: "location", label: "Location" }, { key: "package", label: "Package" }, { key: "mb", label: "Data (MB)" }, { key: "status", label: "Status", render: (r: any) => <Badge tone={r.status === "active" ? "green" : "slate"}>{r.status}</Badge> }, { key: "end_reason", label: "Ended because" }]} />
        </div>
      </Modal>}
    </div>
  );
}

// ------------------------------------------------------------------ live sessions
export function LiveSessions() {
  const toast = useToast();
  const { can } = useAuth();
  const [loc, setLoc] = useState("");
  const { data, reload } = useApi<any>(`/hotspot/admin/sessions/${loc ? `?location=${loc}` : ""}`, [loc]);
  const cut = async (r: any) => {
    if (!(await confirmAction(`Disconnect ${r.customer} at ${r.location} now? Their remaining time is lost.`, { danger: true, okLabel: "Disconnect" }))) return;
    try { await post(`/hotspot/admin/sessions/${r.id}/disconnect/`); toast("Disconnected"); reload(); } catch (e: any) { toast(e.message, "error"); }
  };
  return (
    <Card title="Connected right now" subtitle={data ? `${data.count} devices. Data use is refreshed from the routers every 3 minutes.` : ""} action={<LocationFilter value={loc} onChange={setLoc} />}>
      {!data ? <Loading /> : <Table rows={data.results} empty="Nobody is connected right now." columns={[
        { key: "customer", label: "Customer", render: (r: any) => <span className="font-mono">{r.customer || "—"}</span> },
        { key: "location", label: "Location" }, { key: "package", label: "Package" },
        { key: "device", label: "Device", render: (r: any) => <span className="font-mono text-xs">{r.mac || "—"}<br />{r.ip || ""}</span> },
        { key: "time", label: "Time left", render: (r: any) => `${mins(r.minutes_left)}` },
        { key: "data", label: "Data used", render: (r: any) => r.mb_cap ? `${r.mb_used} of ${mb(r.mb_cap)}` : `${r.mb_used} MB` },
        { key: "started_at", label: "Since", render: (r: any) => dt(r.started_at) },
        ...(can("hotspot.manage") ? [{ key: "x", label: "", render: (r: any) => <Button size="sm" variant="outline" onClick={() => cut(r)}>Disconnect</Button> }] : [])]} />}
    </Card>
  );
}

// ------------------------------------------------------------------ M-Pesa payments
export function Payments() {
  const toast = useToast();
  const { can } = useAuth();
  const [status, setStatus] = useState("");
  const [days, setDays] = useState("7");
  const [q, setQ] = useState("");
  const qs = new URLSearchParams({ days, ...(status ? { status } : {}), ...(q ? { search: q } : {}) }).toString();
  const { data, reload } = useApi<any>(`/hotspot/admin/payments/?${qs}`, [qs]);
  const recheck = async (r: any) => {
    try { const x = await post(`/hotspot/admin/payments/${r.id}/recheck/`); toast(`Safaricom says: ${x.payment_status}. Purchase is now ${x.purchase_status}.`); reload(); } catch (e: any) { toast(e.message, "error"); }
  };
  return (
    <div className="space-y-6">
      {data && <div className="grid gap-4 sm:grid-cols-3">
        <Stat icon={CheckCircle2} label="Successful" value={data.counts.paid} tone="green" />
        <Stat icon={CircleDashed} label="Pending" value={data.counts.pending} tone="amber" hint="Waiting for the customer's PIN or Safaricom" />
        <Stat icon={XCircle} label="Failed" value={data.counts.failed} tone="red" hint="Cancelled, wrong PIN, or not enough balance" />
      </div>}
      <Card title="Hotspot M-Pesa payments" action={<div className="flex flex-wrap gap-2" data-no-edit-pause>
        <Input placeholder="Phone or M-Pesa receipt" value={q} onChange={(e) => setQ(e.target.value)} />
        <Select value={status} onChange={(e) => setStatus(e.target.value)} placeholder="All" options={[{ value: "paid", label: "Successful" }, { value: "pending", label: "Pending" }, { value: "failed", label: "Failed" }]} />
        <Select value={days} onChange={(e) => setDays(e.target.value)} options={[{ value: "1", label: "Today" }, { value: "7", label: "7 days" }, { value: "30", label: "30 days" }, { value: "90", label: "90 days" }]} /></div>}>
        {!data ? <Loading /> : <Table rows={data.results} empty="No payments in this period." columns={[
          { key: "created_at", label: "When", render: (r: any) => dt(r.created_at) },
          { key: "customer", label: "Customer", render: (r: any) => <span className="font-mono">{r.customer}</span> },
          { key: "package", label: "Package" }, { key: "location", label: "Location" }, { key: "amount", label: "Amount", render: (r: any) => (r.amount == null ? "—" : money(r.amount)) },
          { key: "status", label: "Status", render: (r: any) => <Badge tone={PAY_TONE[r.status]}>{r.status === "paid" ? "Paid" : r.status === "pending" ? "Pending" : "Failed"}</Badge> },
          { key: "mpesa_receipt", label: "M-Pesa receipt", render: (r: any) => <span className="font-mono text-xs">{r.mpesa_receipt || "—"}</span> },
          { key: "reason", label: "Details", render: (r: any) => <span className="text-xs text-slate-500">{r.status === "failed" ? r.reason : r.voucher ? `Code ${r.voucher}` : r.environment === "demo" ? "demo" : ""}</span> },
          ...(can("hotspot.manage") || can("finance.manage") ? [{ key: "x", label: "", render: (r: any) => r.status === "pending" && r.payment_id ? <Button size="sm" variant="outline" onClick={() => recheck(r)}>Ask Safaricom</Button> : null }] : [])]} />}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------ revenue analytics
export function Revenue() {
  const [period, setPeriod] = useState("daily");
  const [loc, setLoc] = useState("");
  const qs = new URLSearchParams({ period, ...(loc ? { location: loc } : {}) }).toString();
  const { data: d } = useApi<any>(`/hotspot/admin/revenue/?${qs}`, [qs]);
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap justify-end gap-2" data-no-edit-pause>
        <Select value={period} onChange={(e) => setPeriod(e.target.value)} options={[{ value: "daily", label: "Daily (30 days)" }, { value: "weekly", label: "Weekly (12 weeks)" }, { value: "monthly", label: "Monthly (12 months)" }]} />
        <LocationFilter value={loc} onChange={setLoc} />
      </div>
      {!d ? <Loading /> : <>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Stat icon={Wallet} label="Today" value={money(d.windows.today)} />
          <Stat icon={Wallet} label="This week" value={money(d.windows.this_week)} />
          <Stat icon={Wallet} label="This month" value={money(d.windows.this_month)} />
          <Stat icon={Activity} label="Average sale" value={money(d.average_sale)} hint={`${d.purchases} sales in the chart period`} />
        </div>
        <Card title={`Revenue — ${period}`}>{d.series.length ? <MoneyChart><Bars data={d.series} x="period" y="revenue" format={(v) => `KSh ${Number(v).toLocaleString()}`} /></MoneyChart> : <Empty title="No sales in this period yet" />}</Card>
        <div className="grid gap-6 lg:grid-cols-2">
          <Card title="By package"><Table rows={d.by_package.map((r: any, i: number) => ({ ...r, id: i }))} columns={[{ key: "package", label: "Package" }, { key: "purchases", label: "Sales" }, { key: "revenue", label: "Revenue", render: (r: any) => money(r.revenue) }]} /></Card>
          <Card title="By location" subtitle="Venue owner's share uses each location's commission %"><Table rows={d.by_location.map((r: any, i: number) => ({ ...r, id: i }))} columns={[{ key: "location", label: "Location" }, { key: "purchases", label: "Sales" }, { key: "revenue", label: "Revenue", render: (r: any) => money(r.revenue) }, { key: "partner_share", label: "Owner's share", render: (r: any) => money(r.partner_share) }]} /></Card>
        </div>
      </>}
    </div>
  );
}

// ------------------------------------------------------------------ expired
export function Expired() {
  const toast = useToast();
  const { can } = useAuth();
  const { data, reload, error } = useApi<any>("/hotspot/admin/expired/");
  const run = async () => { try { const r = await post("/hotspot/admin/expired/"); toast(`${r.expired} expired by time, ${r.data_cap_ended} by data`); reload(); } catch (e: any) { toast(e.message, "error"); } };
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  return (
    <div className="space-y-6">
      <Alert tone="success"><b>Automatic:</b> {data.checks} If a router can't be reached, the disconnect is retried until it succeeds.</Alert>
      <div className="grid gap-4 sm:grid-cols-4">
        <Stat label="Ended in the last 24 h" value={data.ended_24h} />
        <Stat label="Time used up" value={data.by_reason_24h.time_up ?? 0} />
        <Stat label="Data bundle used up" value={data.by_reason_24h.data_cap ?? 0} />
        <Stat label="Waiting to be disconnected" value={data.waiting.length} tone={data.waiting.length ? "amber" : "green"} hint="Router not reachable yet" />
      </div>
      {data.waiting.length > 0 && <Card title="Waiting for the router" action={can("hotspot.manage") && <Button size="sm" onClick={run}>Check now</Button>}>
        <Table rows={data.waiting} columns={[{ key: "customer", label: "Customer" }, { key: "location", label: "Location" }, { key: "voucher", label: "Code" }, { key: "minutes_overdue", label: "Minutes overdue" }]} />
      </Card>}
      <Card title="Recently ended (7 days)" action={can("hotspot.manage") && !data.waiting.length && <Button size="sm" variant="outline" onClick={run}>Check now</Button>}>
        <Table rows={data.recent} empty="No sessions ended recently." columns={[
          { key: "ended_at", label: "Ended", render: (r: any) => dt(r.ended_at) }, { key: "customer", label: "Customer", render: (r: any) => <span className="font-mono">{r.customer}</span> },
          { key: "location", label: "Location" }, { key: "package", label: "Package" }, { key: "mb", label: "Data (MB)" },
          { key: "reason", label: "Reason" }, { key: "by", label: "By" }]} />
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------ network monitoring
export function Monitoring() {
  const toast = useToast();
  const { can } = useAuth();
  const { data, reload, error } = useApi<any>("/hotspot/admin/monitoring/");
  const [busy, setBusy] = useState(false);
  const check = async () => { setBusy(true); try { await post("/hotspot/admin/monitoring/"); toast("Routers checked"); reload(); } catch (e: any) { toast(e.message, "error"); } setBusy(false); };
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  return (
    <div className="space-y-6">
      <Card title="Hotspot routers" subtitle="Checked automatically every few minutes" action={can("hotspot.manage") && <Button size="sm" loading={busy} onClick={check}><RefreshCw className="h-4 w-4" />Check now</Button>}>
        <Table rows={data.routers} empty="No hotspot routers registered yet." columns={[
          { key: "name", label: "Router", render: (r: any) => <span className="font-medium">{r.name}<span className="block text-xs text-slate-500">{r.host} · {r.method === "radius" ? "RADIUS" : "Router API"}</span></span> },
          { key: "status", label: "Status", render: (r: any) => r.status === "online" && r.minutes_since_seen > 10
            ? <span><Badge tone="amber">Not heard from</Badge><span className="block text-xs text-slate-500">was online</span></span>
            : <Badge tone={NET_TONE[r.status] ?? "slate"}>{r.status}</Badge> },
          { key: "seen", label: "Last seen", render: (r: any) => !r.last_seen_at ? "never" : sinceText(r.minutes_since_seen) },
          { key: "load", label: "CPU / memory", render: (r: any) => r.cpu == null ? "—" : `${Math.round(r.cpu)}% / ${Math.round(r.memory ?? 0)}%` },
          { key: "uptime_hours", label: "Uptime (h)" }, { key: "active_sessions", label: "Users" },
          { key: "locations", label: "Location", render: (r: any) => r.locations.join(", ") || "—" },
          { key: "error", label: "Problem", render: (r: any) => <span className="text-xs text-red-600">{r.error}</span> }]} />
      </Card>
      <Card title="Access points">
        <Table rows={data.access_points} empty="No access points on your hotspot routers. Access points serving home customers are under Access points." columns={[
          { key: "name", label: "Access point" }, { key: "router", label: "Router" }, { key: "ssid", label: "Wi-Fi name" },
          { key: "status", label: "Status", render: (r: any) => <Badge tone={NET_TONE[r.status] ?? "slate"}>{r.status || "unknown"}</Badge> },
          { key: "clients", label: "Clients", render: (r: any) => `${r.clients} / ${r.max_clients}` },
          { key: "load_percent", label: "Load", render: (r: any) => <span className={r.load_percent >= 85 ? "font-semibold text-red-600" : ""}>{r.load_percent}%</span> }]} />
      </Card>
      <Card title="Locations">
        <Table rows={data.locations} columns={[{ key: "name", label: "Location" }, { key: "status", label: "Status", render: (r: any) => <Badge tone={NET_TONE[r.status] ?? "slate"}>{r.status}</Badge> },
          { key: "router", label: "Router", render: (r: any) => r.router || <span className="text-amber-600">No router yet</span> },
          { key: "router_status", label: "Router status", render: (r: any) => <Badge tone={NET_TONE[r.router_status] ?? "slate"}>{r.router_status}</Badge> }, { key: "live", label: "Online now" }]} />
      </Card>
    </div>
  );
}

/** "just now", "12 min ago", "3 h ago", "7 days ago". */
function sinceText(m: number) {
  if (m < 2) return "just now";
  if (m < 90) return `${m} min ago`;
  if (m < 2160) return `${Math.round(m / 60)} h ago`;
  return `${Math.round(m / 1440)} days ago`;
}

// ------------------------------------------------------------------ technical setup
export function SetupGuide() {
  const { data, error } = useApi<any>("/hotspot/admin/setup-checklist/");
  if (error) return <ErrorState error={error} />;
  if (!data) return <Loading />;
  const mark = (ok: boolean | null) => ok === true ? <Badge tone="green">Ready</Badge> : ok === false ? <Badge tone="red">Needs attention</Badge> : <Badge tone="slate">Per router</Badge>;
  return (
    <div className="space-y-6">
      <Card title="Technical components" subtitle="What each part does and whether it's ready">
        <Table rows={data.components.map((c: any, i: number) => ({ ...c, id: i }))} columns={[{ key: "component", label: "Component", render: (c: any) => <b>{c.component}</b> }, { key: "purpose", label: "Purpose" }, { key: "ok", label: "Status", render: (c: any) => mark(c.ok) }, { key: "detail", label: "Details", render: (c: any) => <span className="text-xs text-slate-500">{c.detail}</span> }]} />
      </Card>
      <Card title="Security rules" subtitle="How NetPilot meets each one">
        <Table rows={data.security.map((c: any, i: number) => ({ ...c, id: i }))} columns={[{ key: "rule", label: "Rule", render: (c: any) => <b>{c.rule}</b> }, { key: "ok", label: "", render: (c: any) => mark(c.ok) }, { key: "how", label: "How" }]} />
      </Card>
      <Card title="When the sign-in page doesn't pop up" subtitle="Phones behave differently; NetPilot supports all of these">
        <ol className="list-decimal space-y-2 pl-5 text-sm text-slate-600 dark:text-slate-300">
          <li><b>iPhones and many Androids</b> open the sign-in page by themselves as soon as they join: the router answers the phone's own “is there a sign-in page?” check.</li>
          <li><b>Other phones</b> show a “Sign in to Wi-Fi network” notice — tapping it opens the page.</li>
          <li><b>If nothing appears</b>, customers open their browser and visit any http:// site, or type <b>wifi.login</b>; the router sends them to the page.</li>
          <li><b>Still stuck?</b> The QR wall sticker for each location (Locations → Router setup) opens the page directly.</li>
        </ol>
      </Card>
    </div>
  );
}

export { RouterIcon, Wifi };
