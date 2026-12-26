"use client";
import UnpaidOrders from "@/components/UnpaidOrders";
import { serviceSubscription } from "@/lib/subscriptions";
import { Eye } from "lucide-react";
import { useState } from "react";
import { Alert, Badge, Button, Card, Empty, Field, Input, Loading, Modal, PageHeader, Select, Table, useToast, Secret } from "@/components/ui";
import { get, post } from "@/lib/api";
import { dt, kes } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import PaybillCard from "@/components/PaybillCard";
import UpgradeDialog from "@/components/UpgradeDialog";

export default function SubscriptionPage() {
  const toast = useToast();
  const subs = useApi<any>("/subscriptions/subscriptions/");
  const pkgs = useApi<any>("/catalog/products/?category=internet");
  const [sel, setSel] = useState<any>(null);
  const [modal, setModal] = useState<string>("");
  const [form, setForm] = useState<any>({});
  const [creds, setCreds] = useState<any>(null);
  const events = useApi<any>(sel ? `/subscriptions/subscriptions/${sel.id}/events/` : null, [sel?.id]);
  const list = subs.data?.results ?? [];
  const sub = sel || serviceSubscription(list);
  if (subs.loading) return <Loading />;
  if (!sub) return <div className="space-y-4"><UnpaidOrders subs={list} onChange={subs.reload} /><Empty title="No subscription yet" action={<Button href="/portal/subscribe">Browse packages</Button>} /></div>;

  const act = async (path: string, body: any, msg: string) => {
    try { await post(`/subscriptions/subscriptions/${sub.id}/${path}/`, body); toast(msg); setModal(""); subs.reload(); setSel(null); }
    catch (e: any) { toast(e.message, "error"); }
  };

  return (
    <div>
      <PageHeader title="My subscription" actions={list.length > 1 && <Select aria-label="Subscription" value={sub.id} onChange={(e) => setSel(list.find((s: any) => s.id == e.target.value))} options={list.filter((s: any) => s.status !== "awaiting_payment").map((s: any) => ({ value: s.id, label: `${s.package_name} (${s.status})` }))} />} />
      <UnpaidOrders subs={list} onChange={subs.reload} />
      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2" title={sub.package_name} action={<Badge>{sub.status}</Badge>}>
          <dl className="grid gap-4 text-sm sm:grid-cols-3">
            <div><dt className="text-slate-500">Started</dt><dd className="font-medium">{dt(sub.starts_at)}</dd></div>
            <div><dt className="text-slate-500">Expires</dt><dd className="font-medium">{dt(sub.expires_at)}</dd></div>
            <div><dt className="text-slate-500">Price</dt><dd className="font-medium">{kes(sub.package_price)} / {sub.billing_period}</dd></div>
            <div><dt className="text-slate-500">Speed</dt><dd className="font-medium">{sub.speed ? `${Number(sub.speed.down)}/${Number(sub.speed.up)} Mbps` : "—"}</dd></div>
            <div><dt className="text-slate-500">PPPoE username</dt><dd className="font-mono">{sub.pppoe_username || "—"}</dd></div>
            <div><dt className="text-slate-500">Fair usage applied</dt><dd className="font-medium">{sub.fup_applied ? "Yes" : "No"}</dd></div>
          </dl>
          <label className="mt-5 flex items-center gap-2 text-sm"><input type="checkbox" checked={sub.auto_renew} onChange={() => act("toggle_auto_renew", { auto_renew: !sub.auto_renew }, "Auto-renew updated")} />
            Auto-renew from promotional credit when available</label>
          <div className="mt-5 flex flex-wrap gap-2">
            <Button onClick={() => setModal("change")}>Upgrade / change package</Button>
            <Button variant="outline" onClick={() => setModal("schedule")}>Schedule a change</Button>
            {sub.pppoe_username && <Button variant="outline" onClick={async () => {
              const accts = await get("/network/pppoe/"); const a = accts.results?.find((x: any) => x.username === sub.pppoe_username);
              if (a) setCreds(await get(`/network/pppoe/${a.id}/credentials/`));
            }}><Eye className="h-4 w-4" />Router login details</Button>}
            <Button variant="ghost" onClick={() => setModal("cancel")} className="text-red-600">Request cancellation</Button>
          </div>
          {creds && <Alert tone="info" className="mt-4">PPPoE username <b className="font-mono">{creds.username}</b> · password <Secret value={creds.password} />. Keep these private.</Alert>}
        </Card>
        <Card title="History">
          <ul className="max-h-80 space-y-2 overflow-y-auto text-sm">{(events.data ?? []).map((e: any) => <li key={e.id}><Badge tone="blue">{e.event}</Badge><span className="ml-2 text-slate-500">{dt(e.created_at)}</span></li>)}</ul>
          {!sel && <Button size="sm" variant="ghost" onClick={() => setSel(sub)}>Load history</Button>}
        </Card>
      </div>

      <div className="mt-6"><PaybillCard onPaid={() => subs.reload()} /></div>
      <Modal open={modal === "change"} onClose={() => setModal("")} title="Upgrade or change package">
        {modal === "change" && <UpgradeDialog sub={sub} packages={pkgs.data?.results ?? []} onDone={() => { setModal(""); subs.reload(); setSel(null); }} />}
      </Modal>
      <Modal open={modal === "schedule"} onClose={() => setModal("")} title="Schedule a package change">
        <Field label="New package"><Select value={form.package || ""} onChange={(e) => setForm({ ...form, package: e.target.value })} placeholder="Choose…" options={(pkgs.data?.results ?? []).map((p: any) => ({ value: p.id, label: p.name }))} /></Field>
        <Field label="Effective (defaults to your expiry)" className="mt-3"><Input type="datetime-local" value={form.effective_at || ""} onChange={(e) => setForm({ ...form, effective_at: e.target.value })} /></Field>
        <Button className="mt-4 w-full" disabled={!form.package} onClick={() => act("schedule_change", { package: form.package, effective_at: form.effective_at ? new Date(form.effective_at).toISOString() : undefined }, "Change scheduled")}>Schedule</Button>
      </Modal>
      <Modal open={modal === "cancel"} onClose={() => setModal("")} title="Request cancellation">
        <Field label="Reason"><Select value={form.reason || ""} onChange={(e) => setForm({ ...form, reason: e.target.value })} placeholder="Choose…" options={["price", "speed", "moving", "competitor", "support", "other"]} /></Field>
        <Field label="Anything we should know?" className="mt-3"><Input value={form.details || ""} onChange={(e) => setForm({ ...form, details: e.target.value })} /></Field>
        <Button variant="danger" className="mt-4 w-full" disabled={!form.reason} onClick={() => act("cancel", form, "Cancellation requested — check Support for our response")}>Submit request</Button>
      </Modal>
      <CancellationOffers />
    </div>
  );
}

function CancellationOffers() {
  const toast = useToast();
  const { data, reload } = useApi<any>("/subscriptions/cancellations/");
  const pending = (data?.results ?? []).filter((c: any) => c.status === "pending");
  if (!pending.length) return null;
  return (
    <Card className="mt-6" title="Your cancellation requests">
      <Table rows={pending} columns={[{ key: "reason", label: "Reason" }, { key: "retention_offer", label: "Our offer" },
        { key: "x", label: "", render: (c: any) => <div className="flex gap-2">{c.retention_offer && <Button size="sm" onClick={async () => { try { await post(`/subscriptions/cancellations/${c.id}/accept_offer/`); toast("Offer applied — thank you for staying!"); } catch (e: any) { toast(e.message, "error"); } reload(); }}>Accept offer</Button>}
          <Button size="sm" variant="outline" onClick={async () => { try { await post(`/subscriptions/cancellations/${c.id}/withdraw/`); } catch (e: any) { toast(e.message, "error"); } reload(); }}>Withdraw</Button></div> }]} />
    </Card>
  );
}
