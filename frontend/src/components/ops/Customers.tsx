"use client";
/** Customers: Add new user, the customer page (details, history, traffic, data use, messages, FUP, health, timeline)
 *  and its Recharge / Edit / Sync / Send message / passwords actions. Service only ever starts from a payment
 *  (or the one-off installation-day access) — the server enforces it. */
import dynamic from "next/dynamic";
import { SpeedCheck } from "@/components/ops/SpeedCheck";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { Activity, ArrowLeft, Copy, Eye, KeyRound, MessageCircle, Phone, Plus, RefreshCw, Send, Trash2, UserPlus, Wallet, X } from "lucide-react";
import { confirmAction } from "@/components/Dialogs";
import ResourcePage from "@/components/ResourcePage";
import { Alert, Badge, Button, Card, Field, Input, Loading, Modal, PageHeader, Select, Table, Tabs, Textarea, useToast, Secret } from "@/components/ui";
import { ApiError, api, post } from "@/lib/api";
import { clock, dt, kes, money } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { TelegramConnect } from "@/components/ops/Renewals";

const LocationPicker = dynamic(() => import("@/components/LocationPicker"), { ssr: false, loading: () => <div className="h-72 animate-pulse rounded-xl bg-slate-100 dark:bg-white/5" /> });
const GroupBars = dynamic(() => import("@/components/Charts").then((m) => m.GroupBars), { ssr: false });
const err = (e: any) => e?.message || "Something went wrong";
export const bytes = (n: number) => { if (!n) return "0 B"; const u = ["B", "KB", "MB", "GB", "TB"]; const i = Math.min(4, Math.floor(Math.log(n) / Math.log(1024))); return `${(n / 1024 ** i).toFixed(i ? 1 : 0)} ${u[i]}`; };
const bps = (n: number) => !n ? "0 bps" : n >= 1e6 ? `${(n / 1e6).toFixed(2)} Mbps` : n >= 1e3 ? `${(n / 1e3).toFixed(0)} kbps` : `${n} bps`;
const TYPES = [{ value: "pppoe", label: "PPPoE" }, { value: "hotspot", label: "Hotspot" }, { value: "static", label: "Static IP" }, { value: "other", label: "Others (no internet plan)" }];

/* ---------------------------------------------------------------- custom details (ID number, ONU serial…) */
function Attributes({ value, onChange }: { value: [string, string][]; onChange: (v: [string, string][]) => void }) {
  return (
    <div className="space-y-2">
      {value.length === 0 && <p className="text-sm text-slate-500">No custom details yet. Add things like ID number, ONU serial or contract number.</p>}
      {value.map(([k, v], i) => (
        <div key={i} className="flex gap-2">
          <Input aria-label="Detail name" placeholder="e.g. ID number" value={k} onChange={(e) => onChange(value.map((x, j) => j === i ? [e.target.value, x[1]] : x))} />
          <Input aria-label="Detail value" placeholder="Value" value={v} onChange={(e) => onChange(value.map((x, j) => j === i ? [x[0], e.target.value] : x))} />
          <button type="button" aria-label="Remove detail" className="rounded p-2 text-red-500 hover:bg-red-50 dark:hover:bg-red-500/10" onClick={() => onChange(value.filter((_, j) => j !== i))}><X className="h-4 w-4" /></button>
        </div>
      ))}
      <div className="flex flex-wrap gap-2">
        <Button type="button" size="sm" variant="outline" onClick={() => onChange([...value, ["", ""]])}><Plus className="h-4 w-4" />Add detail</Button>
        {["ID number", "ONU serial", "Contract number", "Router serial"].filter((s) => !value.some(([k]) => k === s)).map((s) => (
          <button type="button" key={s} className="rounded-full bg-slate-100 px-2.5 py-1 text-xs dark:bg-white/10" onClick={() => onChange([...value, [s, ""]])}>+ {s}</button>))}
      </div>
    </div>
  );
}
const toObj = (a: [string, string][]) => Object.fromEntries(a.filter(([k]) => k.trim()));

/* ---------------------------------------------------------------- how the customer pays */
function PayChoice({ opts, method, setMethod, f, setF, plan, allowInstall, hotspot }: any) {
  const choices = hotspot ? [{ value: "none", label: "Don't activate now" }, { value: "mpesa", label: "Send M-Pesa prompt to the customer's phone" }] : [
    { value: "none", label: "Don't activate now — it starts when the customer pays" },
    { value: "mpesa", label: "Send M-Pesa prompt to the customer's phone" },
    { value: "mpesa_code", label: "Customer already paid by M-Pesa — enter the M-Pesa code" },
    ...(opts?.can?.finance ? [{ value: "cash", label: "Cash received — record the receipt" }, { value: "bank", label: "Bank deposit — record the slip number" }] : []),
    ...(allowInstall && opts?.can?.subscriptions ? [{ value: "install_day", label: "Installation day — internet until midnight today (once per customer)" }] : []),
  ];
  return (
    <div className="space-y-3">
      <Field label="How does the customer pay?"><Select value={method} onChange={(e) => setMethod(e.target.value)} options={choices} /></Field>
      {method === "mpesa" && <Field label="M-Pesa number" hint="Leave empty to use the customer's phone"><Input value={f.pay_phone || ""} onChange={(e) => setF({ ...f, pay_phone: e.target.value })} placeholder="0712 345 678" /></Field>}
      {method === "mpesa_code" && <Field label="M-Pesa code" hint="From the customer's M-Pesa SMS. It must be a payment that reached you without a matching account."><Input value={f.mpesa_code || ""} onChange={(e) => setF({ ...f, mpesa_code: e.target.value.toUpperCase() })} placeholder="SGH7K2L9QP" /></Field>}
      {(method === "cash" || method === "bank") && <div className="grid gap-3 sm:grid-cols-2">
        <Field label={method === "cash" ? "Receipt number" : "Bank slip / reference"}><Input value={f.reference || ""} onChange={(e) => setF({ ...f, reference: e.target.value })} /></Field>
        <Field label="Amount (KES)" hint={plan ? `Plan price ${kes(plan.price)}` : undefined}><Input type="number" value={f.amount ?? plan?.price ?? ""} onChange={(e) => setF({ ...f, amount: e.target.value })} /></Field></div>}
      {method === "install_day" && <Alert tone="info">Internet runs until midnight tonight so you can test the installation. The customer pays to continue. Recorded with your name, once per customer.</Alert>}
      {!opts?.can?.finance && !hotspot && <p className="text-xs text-slate-500">Recording cash or bank money needs a finance role.</p>}
    </div>
  );
}

/* ================================================================= Add new user */
export function AddUser() { return <Suspense><AddUserInner /></Suspense>; }
function AddUserInner() {
  const sp = useSearchParams();
  const router = useRouter();
  const toast = useToast();
  const { data: opts } = useApi<any>("/ops/customers/form-options/");
  const [f, setF] = useState<any>({ service_type: "pppoe", router: "", plan: "", sms_groups: [], send_welcome: true, welcome_channel: "sms" });
  const [attrs, setAttrs] = useState<[string, string][]>([]);
  const [method, setMethod] = useState("none");
  const [activate, setActivate] = useState(false);
  const [more, setMore] = useState(false);
  const [dups, setDups] = useState<any[]>([]);
  const [done, setDone] = useState<any>(null);
  const [ips, setIps] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (opts?.suggested_password && !f.password) setF((x: any) => ({ ...x, password: opts.suggested_password })); }, [opts]); // eslint-disable-line
  // Lead → customer: the lead's details fill the form.
  useEffect(() => {
    const id = sp.get("lead");
    if (!id) return;
    api(`/coverage/leads/${id}/`).then((l: any) => {
      setF((x: any) => ({ ...x, full_name: l.name, phone: l.phone, email: l.email || "", address: l.address || "", notes: l.notes || "",
        coordinates: l.latitude ? `${l.latitude}, ${l.longitude}` : "", lead: l.id }));
      if (l.latitude || l.address) setMore(true);
    }).catch(() => {});
  }, [sp]);
  // Duplicates while typing (phone / email / username).
  useEffect(() => {
    const t = setTimeout(() => {
      if (!f.phone && !f.email && !f.username && !(f.full_name || "").trim().includes(" ")) return setDups([]);
      api(`/ops/customers/duplicates/?phone=${encodeURIComponent(f.phone || "")}&email=${encodeURIComponent(f.email || "")}&username=${encodeURIComponent(f.username || "")}&name=${encodeURIComponent(f.full_name || "")}`)
        .then((d: any) => setDups(d.results)).catch(() => {});
    }, 500);
    return () => clearTimeout(t);
  }, [f.phone, f.email, f.username, f.full_name]);
  useEffect(() => {
    if (f.service_type !== "static" || !f.router) return setIps([]);
    api(`/ops/router-free-ips/${f.router}/${f.plan ? `?plan=${f.plan}` : ""}`).then((d: any) => setIps(d.results)).catch(() => setIps([]));
  }, [f.service_type, f.router, f.plan]);
  const plans = useMemo(() => (opts?.plans || []).filter((p: any) => (f.service_type === "hotspot" ? p.type === "hotspot" : p.type === f.service_type)
    && (f.service_type !== "hotspot" || !f.router || !p.routers.length || p.routers.includes(+f.router))), [opts, f.service_type, f.router]);
  const plan = plans.find((p: any) => String(p.id) === String(f.plan));
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  const submit = async (allowDuplicate = false) => {
    setBusy(true);
    try {
      const body = { ...f, attributes: toObj(attrs), activate: activate && f.plan ? method : "none", allow_duplicate: allowDuplicate };
      const r = await post("/ops/customers/add/", body);
      if (f.lead) await api(`/coverage/leads/${f.lead}/`, { method: "PATCH", body: JSON.stringify({ stage: "won", converted_customer: r.id }) }).catch(() => {});
      setDone(r);
      toast("Customer added", "success");
    } catch (e: any) {
      if (e instanceof ApiError && e.data?.duplicate) { setDups(e.data.duplicate); toast("This customer may already exist — see below", "error"); }
      else toast(err(e), "error");
    }
    setBusy(false);
  };
  if (!opts) return <Loading />;
  if (done) return (
    <div className="mx-auto max-w-xl space-y-4">
      <PageHeader title="Customer added" subtitle={`Account ${done.account}`} />
      <Card>
        <dl className="space-y-2 text-sm">
          <div className="flex justify-between"><dt className="text-slate-500">Username</dt><dd className="font-mono">{done.username}</dd></div>
          <div className="flex justify-between"><dt className="text-slate-500">Password</dt><dd><Secret value={done.password} /></dd></div>
          {done.pppoe_password && <div className="flex justify-between"><dt className="text-slate-500">PPPoE password</dt><dd><Secret value={done.pppoe_password} /></dd></div>}
        </dl>
        <Button size="sm" variant="outline" className="mt-3" onClick={() => { navigator.clipboard.writeText(`Account: ${done.account}\nUsername: ${done.username}\nPassword: ${done.password}${done.pppoe_password ? `\nPPPoE password: ${done.pppoe_password}` : ""}`); toast("Copied", "success"); }}><Copy className="h-4 w-4" />Copy login details</Button>
        {done.welcome && <p className="mt-2 text-sm text-emerald-600">Welcome message with the login details sent.</p>}
        {done.activation && <Alert tone="success" className="mt-3">{done.activation.message}</Alert>}
        <p className="mt-3 text-xs text-slate-500">These passwords are shown once. Write them down or send them to the customer.</p>
      </Card>
      <div className="flex gap-2"><Button href={`/admin/customers/${done.id}`}>Open customer</Button><Button variant="outline" onClick={() => { setDone(null); setF({ service_type: f.service_type, router: f.router, plan: "", sms_groups: [], send_welcome: true, welcome_channel: "sms", password: opts.suggested_password }); setAttrs([]); setActivate(false); }}>Add another</Button></div>
    </div>
  );
  return (
    <form className="mx-auto max-w-4xl space-y-6" onSubmit={(e) => { e.preventDefault(); submit(false); }}>
      <PageHeader back="/admin/ops/users-directory" title="Add new user" subtitle="Everything in one form: login, service, router, plan and how they pay. Nobody gets internet until they pay (or installation day)." />
      <Card title="Who">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Full name *"><Input required value={f.full_name || ""} onChange={set("full_name")} /></Field>
          <Field label="Phone number *"><Input required type="tel" value={f.phone || ""} onChange={set("phone")} placeholder="0712 345 678" /></Field>
          <Field label="Username" hint="Empty = the phone number"><Input value={f.username || ""} onChange={set("username")} placeholder="e.g. 254712345678" /></Field>
          <Field label="Password" hint="For the customer's account. A random one is suggested."><Input type="password" value={f.password || ""} onChange={set("password")} /></Field>
          {(f.service_type === "pppoe" || f.service_type === "static") && <Field label="PPPoE password" hint="Only staff can change it. Empty = same as the password above."><Input type="password" value={f.pppoe_password || ""} onChange={set("pppoe_password")} /></Field>}
        </div>
        {dups.length > 0 && <Alert tone="warning" className="mt-3">
          <p className="font-medium">This customer may already exist:</p>
          <ul className="mt-1 list-disc pl-5">{dups.map((d) => <li key={`${d.id}${d.matched}`}><Link className="link" href={`/admin/customers/${d.id}`} target="_blank">{d.name} ({d.account})</Link> — same {d.matched}</li>)}</ul>
          <Button type="button" size="sm" variant="outline" className="mt-2" onClick={() => submit(true)}>It's a different person — add anyway</Button>
        </Alert>}
      </Card>
      <Card title="Service">
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Service type"><Select value={f.service_type} onChange={(e) => setF({ ...f, service_type: e.target.value, plan: "" })} options={TYPES} /></Field>
          <Field label="Router"><Select value={f.router} onChange={(e) => setF({ ...f, router: e.target.value })} placeholder="Select router" options={opts.routers.map((r: any) => ({ value: String(r.id), label: `${r.name}${r.status !== "online" ? ` (${r.status})` : ""}` }))} /></Field>
          {f.service_type === "static" && <Field label="IP address *" hint={ips.length ? `${ips.length} free addresses${f.plan ? " in this plan's pool — leave empty to take the next one" : " on this router"}` : f.router ? "Type one — no free list from this router" : "Choose the router first"}>
            <Input list="free-ips" value={f.ip_address || ""} onChange={set("ip_address")} placeholder="10.20.0.15" /><datalist id="free-ips">{ips.map((ip) => <option key={ip} value={ip} />)}</datalist></Field>}
          <Field label="SMS group" hint="For group messages"><Select value={f.sms_groups[0] || ""} onChange={(e) => setF({ ...f, sms_groups: e.target.value ? [e.target.value] : [] })} placeholder="None (optional)" options={opts.sms_groups.map((g: any) => ({ value: String(g.id), label: g.name }))} /></Field>
        </div>
        {f.service_type !== "other" && <>
          <label className="mt-4 flex items-center gap-2 text-sm font-medium"><input type="checkbox" checked={activate} onChange={(e) => setActivate(e.target.checked)} />Activate now?</label>
          {activate && <div className="mt-3 space-y-3 rounded-xl border border-slate-200 p-4 dark:border-white/10">
            <Field label="Service plan" hint={!plans.length ? "No plans for this service type (and router)." : undefined}>
              <Select value={f.plan} onChange={set("plan")} placeholder="Select plan" options={plans.map((p: any) => ({ value: String(p.id), label: `${p.name} — ${kes(p.price)}${p.speed ? ` · ${p.speed}` : ""}` }))} /></Field>
            {f.plan && <PayChoice opts={opts} method={method} setMethod={setMethod} f={f} setF={setF} plan={plan} allowInstall hotspot={f.service_type === "hotspot"} />}
          </div>}
          {!activate && <p className="mt-1 text-xs text-slate-500">You can also choose the plan now and let the customer pay later — tick "Activate now" and pick "Don't activate now".</p>}
        </>}
      </Card>
      <Card title="Location & more" action={<button type="button" className="text-sm link" onClick={() => setMore(!more)}>{more ? "Hide" : "Show"}</button>}>
        {!more ? <p className="text-sm text-slate-500">Email, location and custom details are optional. Add them only if needed.</p> : <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Email"><Input type="email" value={f.email || ""} onChange={set("email")} /></Field>
            <Field label="Address"><Input value={f.address || ""} onChange={set("address")} placeholder="Estate, house, landmark" /></Field>
          </div>
          <Field label="Coordinates"><Input value={f.coordinates || ""} onChange={set("coordinates")} placeholder="-1.286389, 36.817223" /></Field>
          <LocationPicker value={f.coordinates || ""} onChange={(c) => setF((x: any) => ({ ...x, coordinates: c }))} />
          <div><p className="mb-2 text-sm font-medium">Custom details</p><Attributes value={attrs} onChange={setAttrs} /></div>
          <Field label="Notes"><Textarea rows={2} value={f.notes || ""} onChange={set("notes")} /></Field>
        </div>}
      </Card>
      <Card>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.send_welcome} onChange={(e) => setF({ ...f, send_welcome: e.target.checked })} />Send a welcome message with the login details and how to pay</label>
        {f.send_welcome && <div className="mt-2 w-56"><Select aria-label="Welcome message channel" value={f.welcome_channel} onChange={set("welcome_channel")} options={[{ value: "sms", label: "by SMS" }, { value: "whatsapp", label: "by WhatsApp" }, { value: "both", label: "by SMS and WhatsApp" }]} /></div>}
      </Card>
      <div className="flex gap-2"><Button type="submit" loading={busy}><UserPlus className="h-4 w-4" />Save customer</Button><Button type="button" variant="outline" href="/admin/ops/users-directory">Cancel</Button></div>
    </form>
  );
}

/* ================================================================= Recharge */
export function RechargeModal({ customer, open, onClose, onDone }: { customer: any; open: boolean; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const { data: opts } = useApi<any>(open ? "/ops/customers/form-options/" : null, [open]);
  const [type, setType] = useState("");
  const [f, setF] = useState<any>({});
  const [method, setMethod] = useState("mpesa");
  const [res, setRes] = useState<any>(null);
  useEffect(() => { if (open && customer) { setType(customer.service_type === "other" ? "pppoe" : customer.service_type); setF({ plan: customer.plan?.product || "", router: customer.router_id || "" }); setRes(null); setMethod("mpesa"); } }, [open]); // eslint-disable-line
  const plans = (opts?.plans || []).filter((p: any) => p.type === type && (type !== "hotspot" || !f.router || !p.routers.length || p.routers.includes(+f.router)));
  const plan = plans.find((p: any) => String(p.id) === String(f.plan));
  return (
    <Modal open={open} onClose={onClose} title={`Recharge — ${customer?.name || ""}`}>
      {!opts ? <Loading /> : res ? <div className="space-y-3"><Alert tone="success">{res.message}</Alert><Button onClick={() => { onClose(); onDone(); }}>Done</Button></div> : <div className="space-y-3">
        <div className="flex flex-wrap gap-2">{[["hotspot", "Hotspot plans"], ["pppoe", "PPPoE plans"], ["static", "Static IP plans"]].map(([v, l]) => (
          <label key={v} className="flex items-center gap-1.5 text-sm"><input type="radio" name="rtype" checked={type === v} onChange={() => { setType(v); setF({ ...f, plan: "" }); setMethod("mpesa"); }} />{l}</label>))}</div>
        <Field label="Router"><Select value={String(f.router || "")} onChange={(e) => setF({ ...f, router: e.target.value })} placeholder="Select router" options={opts.routers.map((r: any) => ({ value: String(r.id), label: r.name }))} /></Field>
        <Field label="Service plan"><Select value={String(f.plan || "")} onChange={(e) => setF({ ...f, plan: e.target.value })} placeholder="Select plan" options={plans.map((p: any) => ({ value: String(p.id), label: `${p.name} — ${kes(p.price)}` }))} /></Field>
        {plan && <PayChoice opts={opts} method={method} setMethod={setMethod} f={f} setF={setF} plan={plan} allowInstall hotspot={type === "hotspot"} />}
        {plan && type !== "hotspot" && Number(customer.balance) >= Number(plan.price) && <button className="text-sm link" onClick={() => setMethod("balance")}>Use the account balance ({kes(customer.balance)}) instead</button>}
        {method === "balance" && <Alert tone="info">{kes(plan?.price)} will be taken from the account balance of {kes(customer.balance)}.</Alert>}
        <Button disabled={!plan || method === "none"} onClick={async () => {
          try { setRes(await post(`/ops/customers/${customer.id}/recharge/`, { ...f, method, phone: f.pay_phone })); toast("Recharge started", "success"); }
          catch (e) { toast(err(e), "error"); }
        }}>Recharge now</Button>
      </div>}
    </Modal>
  );
}

/* ================================================================= Custom plan */
function CustomPlanModal({ c, open, onClose, onDone }: { c: any; open: boolean; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const running = ["active", "grace"].includes(c?.plan?.status);
  const [f, setF] = useState<any>({});
  const [res, setRes] = useState<any>(null);
  useEffect(() => { if (open) { setF({ name: "", download_mbps: "", upload_mbps: "", price: "", days: 30, when: "auto" }); setRes(null); } }, [open]);
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  return (
    <Modal open={open} onClose={onClose} title={`Custom plan — ${c?.name || ""}`}>
      {res ? <div className="space-y-3"><Alert tone="success">{res.message}</Alert>
        <p className="text-sm text-slate-500">The plan is private: other customers can't see or buy it. You'll find it under Packages/Plans if you want to give the same deal to someone else.</p>
        <Button onClick={() => { onClose(); onDone(); }}>Done</Button></div>
        : <form className="space-y-3" onSubmit={async (e) => {
          e.preventDefault();
          try { setRes(await post(`/ops/customers/${c.id}/custom-plan/`, f)); toast("Custom plan saved", "success"); } catch (x) { toast(err(x), "error"); }
        }}>
          <p className="text-sm text-slate-500">Set any speed and price for this customer. NetPilot creates a private plan only you and your staff can see.</p>
          <Field label="Plan name" hint="Optional — e.g. the customer's name and speed"><Input value={f.name || ""} onChange={set("name")} placeholder={`${c?.name || "Customer"} — 8 Mbps`} /></Field>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Download speed (Mbps)"><Input type="number" min={0.1} step="any" required value={f.download_mbps} onChange={set("download_mbps")} data-testid="cp-down" /></Field>
            <Field label="Upload speed (Mbps)"><Input type="number" min={0.1} step="any" required value={f.upload_mbps} onChange={set("upload_mbps")} data-testid="cp-up" /></Field>
            <Field label="Price (KES)"><Input type="number" min={1} step="any" required value={f.price} onChange={set("price")} data-testid="cp-price" /></Field>
            <Field label="Lasts (days)"><Input type="number" min={1} max={400} required value={f.days} onChange={set("days")} data-testid="cp-days" /></Field>
          </div>
          {running && <Field label="When should it start?" hint={`${c.plan?.name || "The current plan"} is running now.`}>
            <Select value={f.when} onChange={set("when")} options={[{ value: "auto", label: "At the next renewal (recommended)" }, { value: "now", label: "Now — switch immediately (no refund or extra charge)" }]} /></Field>}
          {!running && <Alert tone="info">Nothing is running right now: the customer moves to this plan straight away. Then use <b>Recharge</b> to collect the payment.</Alert>}
          <Button type="submit" data-testid="cp-save">Save custom plan</Button>
        </form>}
    </Modal>
  );
}

/* ================================================================= Edit */
function EditModal({ c, open, onClose, onDone }: { c: any; open: boolean; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const { data: opts } = useApi<any>(open ? "/ops/customers/form-options/" : null, [open]);
  const [f, setF] = useState<any>({});
  const [attrs, setAttrs] = useState<[string, string][]>([]);
  const [ips, setIps] = useState<string[]>([]);
  useEffect(() => {
    if (!open || !c) return;
    setF({ full_name: c.name, phone: c.phone, email: c.email, username: c.username, router: c.router_id || "", ip_address: c.static_ip || "",
      sms_groups: c.sms_groups.map(String), address: c.location?.address || "", coordinates: c.location?.latitude ? `${c.location.latitude}, ${c.location.longitude}` : "", notes: c.notes || "" });
    setAttrs(Object.entries(c.attributes || {}) as any);
  }, [open]); // eslint-disable-line
  useEffect(() => { if (open && c?.service_type === "static" && f.router) api(`/ops/router-free-ips/${f.router}/`).then((d: any) => setIps(d.results)).catch(() => {}); }, [open, f.router]); // eslint-disable-line
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  const home = c?.service_type === "pppoe" || c?.service_type === "static";
  return (
    <Modal open={open} onClose={onClose} title="Edit customer" wide>
      {!opts ? <Loading /> : <form className="space-y-4" onSubmit={async (e) => {
        e.preventDefault();
        const body: any = { ...f, attributes: toObj(attrs) };
        if (!body.password) delete body.password;
        if (!body.pppoe_password) delete body.pppoe_password;
        if (!home) { delete body.username; delete body.router; delete body.ip_address; }
        try { const r = await post(`/ops/customers/${c.id}/edit/`, body); toast(r.router || "Saved", "success"); onClose(); onDone(); } catch (x) { toast(err(x), "error"); }
      }}>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Full name"><Input value={f.full_name || ""} onChange={set("full_name")} /></Field>
          <Field label="Phone number"><Input value={f.phone || ""} onChange={set("phone")} /></Field>
          <Field label="Email"><Input type="email" value={f.email || ""} onChange={set("email")} /></Field>
          <Field label="Password" hint="Keep blank to not change it"><Input type="password" value={f.password || ""} onChange={set("password")} autoComplete="new-password" /></Field>
          {home && <Field label="Username (PPPoE login)"><Input value={f.username || ""} onChange={set("username")} /></Field>}
          {home && <Field label="PPPoE password" hint="Only staff can change it. Blank = unchanged"><Input type="password" value={f.pppoe_password || ""} onChange={set("pppoe_password")} autoComplete="new-password" /></Field>}
          <Field label="Service type" hint="Changes with the plan — use Recharge to move to another type of plan"><Input value={TYPES.find((t) => t.value === c?.service_type)?.label || ""} disabled /></Field>
          {home && <Field label="Router"><Select value={String(f.router || "")} onChange={set("router")} placeholder="Select router (optional)" options={opts.routers.map((r: any) => ({ value: String(r.id), label: r.name }))} /></Field>}
          {c?.service_type === "static" && <Field label="IP address"><Input list="edit-free-ips" value={f.ip_address || ""} onChange={set("ip_address")} /><datalist id="edit-free-ips">{ips.map((ip) => <option key={ip} value={ip} />)}</datalist></Field>}
          <Field label="SMS groups">
            <div className="flex flex-wrap gap-3 pt-1">{opts.sms_groups.length === 0 ? <span className="text-sm text-slate-500">No SMS groups yet</span> : opts.sms_groups.map((g: any) => (
              <label key={g.id} className="flex items-center gap-1.5 text-sm"><input type="checkbox" checked={(f.sms_groups || []).includes(String(g.id))}
                onChange={(e) => setF({ ...f, sms_groups: e.target.checked ? [...(f.sms_groups || []), String(g.id)] : (f.sms_groups || []).filter((x: string) => x !== String(g.id)) })} />{g.name}</label>))}</div></Field>
          <Field label="Address"><Input value={f.address || ""} onChange={set("address")} /></Field>
          <Field label="Coordinates"><Input value={f.coordinates || ""} onChange={set("coordinates")} /></Field>
        </div>
        <LocationPicker value={f.coordinates || ""} onChange={(v) => setF((x: any) => ({ ...x, coordinates: v }))} height={220} />
        <div><p className="mb-2 text-sm font-medium">Custom details</p><Attributes value={attrs} onChange={setAttrs} /></div>
        <Field label="Notes"><Textarea rows={2} value={f.notes || ""} onChange={set("notes")} /></Field>
        <p className="text-xs text-slate-500">Fair usage (FUP) for this customer is set on the FUP tab.</p>
        <div className="flex gap-2"><Button type="submit">Save changes</Button><Button type="button" variant="outline" onClick={onClose}>Close</Button></div>
      </form>}
    </Modal>
  );
}

/* ================================================================= Send message */
const TEMPLATES = [
  ["Payment reminder", "Hi {name}, your internet plan is due. Pay with M-Pesa using account number {account}. Thank you!"],
  ["Outage notice", "Hi {name}, we are fixing a network problem in your area. Service will be back shortly. Sorry for the inconvenience."],
  ["Technician visit", "Hi {name}, our technician will visit you today to check your connection. Please be available."],
  ["Thank you", "Hi {name}, thank you for being our customer! Reply here anytime you need help."],
];
function MessageModal({ c, open, onClose, onDone }: any) {
  const toast = useToast();
  const [ch, setCh] = useState("sms");
  const [text, setText] = useState("");
  useEffect(() => { if (open) setText(""); }, [open]);
  return (
    <Modal open={open} onClose={onClose} title={`Send message to ${c?.name}`}>
      <div className="space-y-3">
        <Field label="Send by"><Select value={ch} onChange={(e) => setCh(e.target.value)} options={[{ value: "sms", label: "SMS" }, { value: "whatsapp", label: "WhatsApp" }, { value: "telegram", label: "Telegram" }, { value: "both", label: "SMS and WhatsApp" }, ...(c?.email ? [{ value: "email", label: "Email" }] : [])]} /></Field>
        {ch === "telegram" && c?.id && <TelegramConnect customerId={c.id} />}
        <div className="flex flex-wrap gap-1.5">{TEMPLATES.map(([l, t]) => <button key={l} type="button" className="rounded-full bg-slate-100 px-2.5 py-1 text-xs dark:bg-white/10" onClick={() => setText(t)}>{l}</button>)}</div>
        <Field label="Message" hint={`${text.length} characters · {name} and {account} are filled in for you`}><Textarea rows={4} value={text} onChange={(e) => setText(e.target.value)} /></Field>
        <Button disabled={text.trim().length < 2} onClick={async () => {
          try { const r = await post(`/ops/customers/${c.id}/message/`, { channel: ch, text }); const bad = r.results.filter((x: any) => x.status === "failed");
            toast(bad.length ? `Not sent: ${bad[0].error || "provider error"}` : "Message sent", bad.length ? "error" : "success"); onClose(); onDone(); } catch (e) { toast(err(e), "error"); }
        }}><Send className="h-4 w-4" />Send</Button>
      </div>
    </Modal>
  );
}

/* ================================================================= live traffic */
function Traffic({ id }: { id: string }) {
  const [pts, setPts] = useState<any[]>([]);
  const [last, setLast] = useState<any>(null);
  const [on, setOn] = useState(true);
  const prev = useRef<any>(null);
  useEffect(() => {
    if (!on) return;
    let stop = false;
    const tick = async () => {
      const d: any = await api(`/ops/customers/${id}/traffic/`).catch((e) => ({ online: false, message: err(e) }));
      if (stop) return;
      setLast(d);
      if (!d.online) return;
      let up = d.upload_bps, down = d.download_bps;
      if (d.source === "counters") {
        const p = prev.current; prev.current = { t: Date.now(), rx: d.rx_bytes, tx: d.tx_bytes };
        if (!p) return;
        const s = (Date.now() - p.t) / 1000;
        up = Math.max(0, ((d.rx_bytes - p.rx) * 8) / s); down = Math.max(0, ((d.tx_bytes - p.tx) * 8) / s);
      }
      setPts((x) => [...x.slice(-39), { t: clock(new Date(), true), download: +(down / 1e6).toFixed(2), upload: +(up / 1e6).toFixed(2) }]);
    };
    tick();
    const t = setInterval(tick, 3000);
    return () => { stop = true; clearInterval(t); };
  }, [id, on]);
  const now = pts[pts.length - 1];
  return (
    <Card title="Traffic monitor" subtitle="Live speed of this customer's connection, read from the router every 3 seconds" action={<Button size="sm" variant="outline" onClick={() => setOn(!on)}>{on ? "Pause" : "Resume"}</Button>}>
      {last && !last.online ? <Alert tone="info">{last.message || "Not connected right now."}</Alert> : <>
        <div className="mb-3 grid grid-cols-2 gap-3 text-center">
          <div className="rounded-lg bg-emerald-50 p-3 dark:bg-emerald-500/10"><p className="text-xs text-slate-500">↓ Download</p><p className="text-xl font-bold" data-testid="live-down">{now ? bps(now.download * 1e6) : "…"}</p></div>
          <div className="rounded-lg bg-sky-50 p-3 dark:bg-sky-500/10"><p className="text-xs text-slate-500">↑ Upload</p><p className="text-xl font-bold">{now ? bps(now.upload * 1e6) : "…"}</p></div>
        </div>
        <GroupBars data={pts} x="t" ys={[{ key: "download", name: "Download Mbps", color: "#10b981" }, { key: "upload", name: "Upload Mbps", color: "#0ea5e9" }]} height={200} format={(v: number) => `${v}`} />
        {last?.simulated && <p className="mt-1 text-xs text-violet-600">Demo router — simulated numbers.</p>}
      </>}
    </Card>
  );
}

/* ================================================================= FUP */
function FupTab({ c, onDone }: { c: any; onDone: () => void }) {
  const toast = useToast();
  const { data: opts } = useApi<any>("/ops/customers/form-options/");
  const [f, setF] = useState<any>({ ...c.fup });
  const st = c.fup.status;
  const slowPlans = (opts?.plans || []).filter((p: any) => p.type === "pppoe" || p.type === "static");
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card title="Fair usage (FUP)">
        <dl className="space-y-2 text-sm">
          <div className="flex justify-between"><dt className="text-slate-500">FUP applied</dt><dd>{st.applies ? `${st.label} (${st.source})` : st.label}</dd></div>
          <div className="flex justify-between"><dt className="text-slate-500">Status</dt><dd>{st.slowed ? <Badge tone="amber">Slowed — {st.switch_plan}</Badge> : <Badge tone="green">Normal speed</Badge>}</dd></div>
          {st.applies && <div><div className="flex justify-between"><dt className="text-slate-500">Used this period</dt><dd>{bytes(st.used_bytes)} of {bytes(st.limit_bytes)}</dd></div>
            <div className="mt-1 h-2 rounded-full bg-slate-100 dark:bg-white/10"><div className={`h-2 rounded-full ${st.percent >= 100 ? "bg-red-500" : st.percent >= 70 ? "bg-amber-500" : "bg-emerald-500"}`} style={{ width: `${Math.min(100, st.percent)}%` }} /></div></div>}
        </dl>
      </Card>
      <Card title="Set FUP for this customer">
        <div className="space-y-3">
          <Field label="Fair usage (FUP)" hint="Overrides the plan's FUP for this customer only."><Select value={f.mode} onChange={(e) => setF({ ...f, mode: e.target.value })} options={[{ value: "follow", label: "Follow plan FUP (default)" }, { value: "profile", label: "Use a FUP profile" }, { value: "custom", label: "Custom limit for this customer" }]} /></Field>
          {f.mode === "profile" && <Field label="FUP profile" hint={<span>Manage profiles in <Link className="link" href="/admin/ops/fup-profiles">FUP profiles</Link></span> as any}>
            <Select value={String(f.profile || "")} onChange={(e) => setF({ ...f, profile: e.target.value })} placeholder="Select FUP profile" options={(opts?.fup_profiles || []).map((p: any) => ({ value: String(p.id), label: `${p.name} (${p.label})` }))} /></Field>}
          {f.mode === "custom" && <>
            <div className="flex gap-2"><Field label="Custom limit" className="flex-1"><Input type="number" min="0" step="0.1" value={f.limit_value ?? ""} onChange={(e) => setF({ ...f, limit_value: e.target.value })} placeholder="e.g. 10" /></Field>
              <Field label="Unit" className="w-24"><Select value={f.unit} onChange={(e) => setF({ ...f, unit: e.target.value })} options={["MB", "GB", "TB"]} /></Field></div>
            <Field label="Limit period" hint="A daily limit resets at midnight. The 7 and 30 day limits count from the recharge date and start afresh at the end of each period.">
              <Select value={f.period} onChange={(e) => setF({ ...f, period: e.target.value })} options={[{ value: "day", label: "Per day" }, { value: "7d", label: "Per 7 days" }, { value: "30d", label: "Per 30 days" }]} /></Field>
            <Field label="Switch to when limit is hit" hint="The slower plan applied once the limit is used up. Full speed returns when the period starts afresh.">
              <Select value={String(f.switch_plan || "")} onChange={(e) => setF({ ...f, switch_plan: e.target.value })} placeholder="Select plan" options={slowPlans.map((p: any) => ({ value: String(p.id), label: `${p.name}${p.speed ? ` (${p.speed})` : ""}` }))} /></Field>
          </>}
          <Button onClick={async () => { try { await post(`/ops/customers/${c.id}/fup/`, f); toast("FUP saved", "success"); onDone(); } catch (e) { toast(err(e), "error"); } }}>Save FUP</Button>
        </div>
      </Card>
    </div>
  );
}

export function FupProfiles() {
  return <ResourcePage title="FUP profiles" endpoint="/ops/fup-profiles/" canCreate canEdit createLabel="Add FUP profile"
    subtitle="Reusable fair-usage rules. Choose one for a customer on their FUP tab. After the limit, the customer runs at the slower plan's speed until the period starts afresh."
    columns={[{ key: "name", label: "Name" }, { key: "limit_value", label: "Limit", render: (p: any) => `${Number(p.limit_value)} ${p.unit}` },
      { key: "period", label: "Period", render: (p: any) => ({ day: "Per day", "7d": "Per 7 days", "30d": "Per 30 days" } as any)[p.period] }, { key: "switch_plan_name", label: "Then switch to" }]}
    fields={[{ name: "name", required: true }, { name: "limit_value", type: "number", required: true, label: "Limit" }, { name: "unit", type: "select", options: ["MB", "GB", "TB"] },
      { name: "period", type: "select", options: [{ value: "day", label: "Per day" }, { value: "7d", label: "Per 7 days" }, { value: "30d", label: "Per 30 days" }] },
      { name: "switch_plan", type: "select", required: true, label: "Switch to plan", optionsFrom: { endpoint: "/catalog/products/?category=internet&page_size=200", label: "name" } }, { name: "note" }]} />;
}

/* ================================================================= the customer page */
export function CustomerProfile({ id, extraTabs = [] }: { id: string; extraTabs?: { value: string; label: string; render: () => React.ReactNode }[] }) {
  const toast = useToast();
  const router = useRouter();
  const inAdmin = (usePathname() || "").startsWith("/admin");
  const { data: c, loading, reload, error } = useApi<any>(`/ops/customers/${id}/profile/`);
  const [tab, setTab] = useState("orders");
  const [modal, setModal] = useState("");
  const [pw, setPw] = useState<any>(null);
  const [usageSplit, setUsageSplit] = useState(true);
  const opened = useRef(false);
  useEffect(() => {  // ?do=recharge|edit|message (from the users list) opens that window once the page is loaded
    if (!c || opened.current) return;
    opened.current = true;
    const a = new URLSearchParams(window.location.search).get("do");
    if (a && ["recharge", "edit", "message"].includes(a)) setModal(a);
  }, [c]);
  if (error && !c) return <Alert tone="error">{err(error)}</Alert>;
  if (loading && !c) return <Loading />;
  const h = c.health;
  const wa = (c.phone || "").replace(/[^\d]/g, "");
  const rows: [string, React.ReactNode][] = [
    ["Username", <span key="u" className="font-mono">{c.username}</span>], ["Account", c.account], ["Phone number", c.phone || "—"], ["Email", c.email || "—"],
    ["IP address", c.ip_address || "—"], ["Router", c.router || "—"], ["Service type", TYPES.find((t) => t.value === c.service_type)?.label || c.service_type],
    ["Plan", c.plan ? <span key="p">{c.plan.name} <Badge>{c.plan.status}</Badge></span> : "None"], ["Ends", c.plan?.expires_at ? dt(c.plan.expires_at) : "—"],
    ["Balance", money(c.balance)], ["Promo credit", money(c.credit)],
    ["Invoices", c.unpaid_invoices.length ? <Link key="i" className="link" href="/admin/invoices">{c.unpaid_invoices.length} unpaid</Link> : "None unpaid"],
    ["Auto renewal", c.auto_renew ? "Yes" : "No"], ["Created on", dt(c.created_at)], ["Last login", c.last_login ? dt(c.last_login) : "Never"],
    ...Object.entries(c.attributes || {}).map(([k, v]) => [k, String(v)] as [string, React.ReactNode]),
  ];
  const tabs = [
    { value: "orders", label: `${c.orders.length} Order history` }, { value: "activations", label: `${c.activations.length} Activation history` },
    { value: "speed", label: "Check speed" }, { value: "traffic", label: "Traffic monitor" }, { value: "usage", label: "Data usage" }, { value: "messages", label: "Notifications" }, { value: "fup", label: "FUP" },
    { value: "timeline", label: "Timeline" }, ...extraTabs.map((t) => ({ value: t.value, label: t.label })),
  ];
  return (
    <div>
      {inAdmin ? <Link href="/admin/ops/users-directory" className="mb-3 inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-800 dark:hover:text-white"><ArrowLeft className="h-4 w-4" />Back to users</Link>
        : <button type="button" onClick={() => router.back()} className="mb-3 inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-800 dark:hover:text-white"><ArrowLeft className="h-4 w-4" />Back</button>}
      <div className="grid gap-6 lg:grid-cols-[22rem_1fr]">
        <div className="space-y-4">
          <Card>
            <div className="flex flex-col items-center text-center">
              <span className="flex h-16 w-16 items-center justify-center rounded-full bg-electric-500 text-2xl font-bold text-white">{(c.name || "?")[0].toUpperCase()}</span>
              <h1 className="mt-2 text-lg font-bold">{c.name}</h1>
              <p className="flex items-center gap-1.5 text-xs">{c.online ? <><span className="h-2 w-2 rounded-full bg-emerald-500" />Online{c.uptime ? ` · ${c.uptime}` : ""}</> : <><span className="h-2 w-2 rounded-full bg-slate-400" />Offline</>}</p>
            </div>
            <dl className="mt-4 divide-y divide-slate-100 text-sm dark:divide-white/10">{rows.map(([k, v]) => <div key={k} className="flex justify-between gap-3 py-1.5"><dt className="text-slate-500">{k}</dt><dd className="text-right">{v}</dd></div>)}</dl>
            {c.can.manage && <div className="mt-3 rounded-lg bg-slate-50 p-2 text-sm dark:bg-white/5">
              {pw ? <div className="space-y-1"><div className="flex justify-between"><span className="text-slate-500">PPPoE password</span><Secret value={pw.pppoe_password} /></div><p className="text-xs text-slate-500">{pw.note}</p></div>
                : <button className="flex items-center gap-1.5 link" onClick={async () => { try { setPw(await post(`/ops/customers/${id}/passwords/`)); } catch (e) { toast(err(e), "error"); } }}><KeyRound className="h-4 w-4" />Show PPPoE password (recorded)</button>}
            </div>}
            <div className="mt-4 grid grid-cols-2 gap-2">
              <Button onClick={() => setModal("recharge")}><Wallet className="h-4 w-4" />Recharge</Button>
              {c.can.manage && <Button variant="outline" onClick={() => setModal("edit")}>Edit</Button>}
              {c.can.custom_plan && c.service_type !== "hotspot" && <Button variant="outline" onClick={() => setModal("custom")} data-testid="custom-plan">Custom plan</Button>}
              {c.can.manage && <Button variant="outline" onClick={async () => { try { const r = await post(`/ops/customers/${id}/sync/`); toast(r.message, "success"); reload(); } catch (e) { toast(err(e), "error"); } }}><RefreshCw className="h-4 w-4" />Sync</Button>}
              <Button variant="outline" onClick={() => setModal("message")}><Send className="h-4 w-4" />Send message</Button>
              {c.phone && <Button variant="outline" href={`tel:${c.phone}`}><Phone className="h-4 w-4" />Call</Button>}
              {wa && <Button variant="outline" onClick={() => window.open(`https://wa.me/${wa}`, "_blank", "noopener")}><MessageCircle className="h-4 w-4" />WhatsApp</Button>}
              <Button variant="ghost" onClick={() => router.back()}>Back</Button>
              {c.can.owner && <Button variant="ghost" className="text-red-600" onClick={async () => {
                if (!(await confirmAction(`Delete ${c.name}? Only customers without a running plan, money on account or payments can be deleted.`, { danger: true }))) return;
                try { await post(`/ops/customers/${id}/delete/`); toast("Customer deleted", "success"); router.push("/admin/ops/users-directory"); } catch (e) { toast(err(e), "error"); }
              }}><Trash2 className="h-4 w-4" />Delete</Button>}
            </div>
          </Card>
          <Card title="Customer health" subtitle="How likely they are to keep paying">
            <div className="flex items-center gap-3"><span className={`text-3xl font-bold ${h.score >= 70 ? "text-emerald-600" : h.score >= 45 ? "text-amber-600" : "text-red-600"}`} data-testid="health">{h.score}</span><Badge tone={h.score >= 70 ? "green" : h.score >= 45 ? "amber" : "red"}>{h.level}</Badge></div>
            <ul className="mt-2 list-disc pl-5 text-sm text-slate-500">{h.reasons.map((r: string) => <li key={r}>{r}</li>)}</ul>
            {h.actions.length > 0 && <><p className="mt-3 text-sm font-medium">Suggested next steps</p><ul className="mt-1 space-y-1 text-sm">{h.actions.map((a: string) => <li key={a}>→ {a}</li>)}</ul></>}
          </Card>
        </div>
        <div className="min-w-0">
          <Tabs value={tab} onChange={setTab} tabs={tabs} />
          {tab === "orders" && <Card><Table rows={c.orders} noDetails empty="No orders yet." columns={[{ key: "plan", label: "Plan name" }, { key: "gateway", label: "Gateway" }, { key: "router", label: "Routers" },
            { key: "type", label: "Type" }, { key: "price", label: "Plan price", render: (o: any) => money(o.price) }, { key: "created_at", label: "Created on", render: (o: any) => dt(o.created_at) },
            { key: "completed_at", label: "Payment completed on", render: (o: any) => o.completed_at ? dt(o.completed_at) : "—" }, { key: "status", label: "Status", render: (o: any) => <Badge>{o.status}</Badge> },
            { key: "receipt", label: "M-Pesa code", render: (o: any) => o.receipt || "—" }]} /></Card>}
          {tab === "activations" && <Card><Table rows={c.activations} noDetails empty="No activations yet." columns={[{ key: "invoice", label: "Invoice" }, { key: "username", label: "Username" }, { key: "plan", label: "Plan name" },
            { key: "price", label: "Plan price", render: (a: any) => money(a.price) }, { key: "type", label: "Type", render: (a: any) => TYPES.find((t) => t.value === a.type)?.label.split(" (")[0] || a.type }, { key: "created_at", label: "Created on", render: (a: any) => dt(a.created_at) },
            { key: "expires_on", label: "Expires on", render: (a: any) => a.expires_on ? dt(a.expires_on) : "—" }, { key: "method", label: "Method" }]} /></Card>}
          {tab === "speed" && <SpeedCheck customerId={id} />}
          {tab === "traffic" && <Traffic id={id} />}
          {tab === "usage" && <div className="space-y-4">
            <div className="flex justify-end"><button className="text-sm link" onClick={() => setUsageSplit(!usageSplit)}>{usageSplit ? "Hide upload & download" : "Show upload & download"}</button></div>
            <div className="grid gap-4 sm:grid-cols-3">{[["today", "Today's data usage"], ["week", "Weekly data usage"], ["month", "Monthly data usage"]].map(([k, l]) => (
              <Card key={k} title={l}><dl className="space-y-1 text-sm">
                {usageSplit && <><div className="flex justify-between"><dt className="text-slate-500">↑ Upload</dt><dd>{bytes(c.usage[k].upload)}</dd></div>
                  <div className="flex justify-between"><dt className="text-slate-500">↓ Download</dt><dd>{bytes(c.usage[k].download)}</dd></div></>}
                <div className="flex justify-between font-semibold"><dt>Total</dt><dd>{bytes(c.usage[k].total)}</dd></div></dl></Card>))}</div>
            <Card title="Last 30 days"><GroupBars data={c.usage.daily.map((x: any) => ({ day: x.date.slice(5), download: +(x.download / 1e9).toFixed(2), upload: +(x.upload / 1e9).toFixed(2) }))} x="day"
              ys={usageSplit ? [{ key: "download", name: "Download", color: "#10b981" }, { key: "upload", name: "Upload", color: "#0ea5e9" }] : [{ key: "download", name: "Download", color: "#10b981" }]} format={(v: number) => `${v} GB`} height={220} /></Card>
          </div>}
          {tab === "messages" && <Card action={<Button size="sm" onClick={() => setModal("message")}><Send className="h-4 w-4" />Send message</Button>}>
            <Table rows={c.messages} noDetails empty="No messages sent yet." columns={[{ key: "when", label: "When", render: (m: any) => dt(m.when) }, { key: "channel", label: "Channel", render: (m: any) => m.channel.toUpperCase() },
              { key: "to", label: "To" }, { key: "message", label: "Message", render: (m: any) => <span className="whitespace-pre-line">{m.message}</span> },
              { key: "status", label: "Status", render: (m: any) => <span title={m.error}><Badge>{m.status}</Badge></span> }]} /></Card>}
          {tab === "fup" && <FupTab c={c} onDone={reload} />}
          {tab === "timeline" && <Card title="Everything that happened" subtitle="Payments, activations and messages, newest first">
            {c.timeline.length === 0 ? <p className="text-sm text-slate-500">Nothing yet.</p> : <ol className="relative ml-3 border-l border-slate-200 dark:border-white/10">{c.timeline.map((t: any, i: number) => (
              <li key={i} className="mb-3 ml-4"><span className={`absolute -left-1.5 mt-1.5 h-3 w-3 rounded-full ${t.kind === "payment" ? "bg-emerald-500" : t.kind === "activation" ? "bg-electric-500" : "bg-amber-500"}`} />
                <p className="text-xs text-slate-500">{dt(t.when)}</p><p className="text-sm">{t.text}</p></li>))}</ol>}
          </Card>}
          {extraTabs.map((t) => tab === t.value && <div key={t.value}>{t.render()}</div>)}
        </div>
      </div>
      <RechargeModal customer={c} open={modal === "recharge"} onClose={() => setModal("")} onDone={reload} />
      <CustomPlanModal c={c} open={modal === "custom"} onClose={() => setModal("")} onDone={reload} />
      <EditModal c={c} open={modal === "edit"} onClose={() => setModal("")} onDone={reload} />
      <MessageModal c={c} open={modal === "message"} onClose={() => setModal("")} onDone={reload} />
    </div>
  );
}
