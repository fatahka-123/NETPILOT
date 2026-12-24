"use client";
/**
 * Load balance: use two or more internet links (Starlink, fibre, 4G…) on one MikroTik.
 * Tick the ports, choose "share the load" or "backup only", turn it on. Each link is checked by pinging the internet
 * through it, so a dish that is up but has no sky connection still counts as down. After turning it on staff have a
 * few minutes to confirm customers can browse; otherwise NetPilot undoes it by itself (like MikroTik's Safe Mode).
 */
import clsx from "clsx";
import { Activity, ArrowDownUp, CheckCircle2, ChevronDown, Copy, Globe2, Layers, Network, Power, RefreshCw, ShieldCheck, Shuffle, Timer, Users, Wifi, XCircle } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { confirmAction } from "@/components/Dialogs";
import { Alert, Badge, Button, Card, DemoBadge, Input, Loading, Modal, PageHeader, Select, useToast } from "@/components/ui";
import { api, post } from "@/lib/api";
import { useApi } from "@/lib/hooks";

type Port = { name: string; type: string; running: boolean; disabled: boolean; address: string; gateway: string; source: string; bridge: string; comment: string; rx_bytes?: number; tx_bytes?: number };
type Health = { port: string; gateway: string; weight: number; role: string; probe: string; up: boolean | null; ping_ms: number | null; loss_percent: number | null; ping_error?: string; carried_by: string | null };
type LB = { router: { id: number; name: string; management: string; demo: boolean }; mode: "share" | "backup"; links: { port: string; gateway: string; weight: number }[]; main_port: string;
  state: "off" | "trial" | "on" | "pending"; state_label: string; seconds_left: number | null; note: string; changed_by: string; turned_on_at: string | null; confirmed_at: string | null;
  ports: Port[]; ports_error: string; can_change?: boolean; health: Health[]; status_error: string; installed: boolean | null; trial_minutes: number; script: string;
  port_setup: { port: string; state: "trial" | "kept" | "restored"; bridge: string; seconds_left: number | null; note: string } | null };
type Pick = { on: boolean; gateway: string; weight: number };

const COLORS = ["bg-electric-500", "bg-emerald-500", "bg-amber-500", "bg-fuchsia-500", "bg-sky-500", "bg-rose-500"];
const TEXT = ["text-electric-500", "text-emerald-500", "text-amber-500", "text-fuchsia-500", "text-sky-500", "text-rose-500"];
const err = (e: any) => e?.message || "Something went wrong";
const mmss = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
const rate = (bps: number) => (bps >= 1e9 ? `${(bps / 1e9).toFixed(1)} Gbps` : bps >= 1e6 ? `${(bps / 1e6).toFixed(1)} Mbps` : `${Math.round(bps / 1e3)} kbps`);

export default function LoadBalance() { return <Suspense><Inner /></Suspense>; }

function Inner() {
  const sp = useSearchParams();
  const routers = useApi<any>("/network/router-choices/");
  const list: any[] = routers.data?.results || [];
  const [rid, setRid] = useState(sp.get("router") || "");
  useEffect(() => { if (!rid && list.length) setRid(String((list.find((r) => r.role === "core") || list[0]).id)); }, [list, rid]);

  return (
    <div className="space-y-5" data-testid="load-balance">
      <PageHeader title={<span className="flex items-center gap-2">Load balance <Badge tone="blue">RouterOS 7</Badge></span>}
        subtitle="Use two or more internet links on one MikroTik. Tick the ports your links are plugged into and turn it on. If one link fails, the others carry all the traffic." />
      <Card>
        <div className="flex flex-wrap items-end gap-3">
          <label className="min-w-[16rem] flex-1">
            <span className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-500">Router</span>
            <Select value={rid} onChange={(e) => setRid(e.target.value)} placeholder="Choose a router" data-testid="lb-router"
              options={list.map((r) => ({ value: String(r.id), label: `${r.name}${r.status && r.status !== "online" ? ` (${r.status})` : ""}` }))} />
          </label>
        </div>
        {routers.loading && <Loading />}
        {!routers.loading && !list.length && <Alert tone="info" className="mt-3">Add a MikroTik router under Network → Routers first.</Alert>}
      </Card>
      {rid && <RouterLB key={rid} id={rid} />}
    </div>
  );
}

function PortSetupCard({ id, ps, manage, onDone }: { id: string; ps: NonNullable<LB["port_setup"]>; manage: boolean; onDone: (d: LB) => void }) {
  const toast = useToast();
  const [left, setLeft] = useState(ps.seconds_left ?? 0);
  const [st, setSt] = useState<any>(null);
  const [ack, setAck] = useState(false);
  const [busy, setBusy] = useState("");
  useEffect(() => setLeft(ps.seconds_left ?? 0), [ps.seconds_left]);
  useEffect(() => { if (ps.state !== "trial") return; const t = setInterval(() => setLeft((s) => Math.max(0, s - 1)), 1000); return () => clearInterval(t); }, [ps.state]);
  const check = async () => { setBusy("check"); try { setSt(await post(`/network/routers/${id}/load-balance/port-status/`)); } catch (e) { toast(err(e), "error"); } setBusy(""); };
  useEffect(() => { if (ps.state === "trial") check(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [ps.port, ps.state]);
  const act = async (what: "port-keep" | "port-restore") => {
    if (what === "port-restore" && !(await confirmAction(`Put ${ps.port} back on the customer bridge? Devices on it may need to reconnect.`))) return;
    setBusy(what);
    try { onDone(await post<LB>(`/network/routers/${id}/load-balance/${what}/`)); toast(what === "port-keep" ? "Port setup kept. Tick the ready internet ports to use load balancing." : "Previous port settings restored.", "success"); }
    catch (e) { toast(err(e), "error"); }
    setBusy("");
  };
  if (ps.state !== "trial") return (
    <Alert tone={ps.state === "kept" ? "success" : "info"}>
      <span>{ps.port}: {ps.note}</span>
      {ps.state === "kept" && manage && <Button size="sm" variant="ghost" className="ml-2" disabled={!!busy} onClick={() => act("port-restore")} data-testid="lb-port-putback">
        Put {ps.port} back on {ps.bridge || "the customer bridge"}</Button>}
    </Alert>
  );
  return (
    <section className="card np-pad ring-1 ring-amber-400/60" data-testid="lb-port-setup">
      <div className="flex flex-wrap items-center gap-4">
        <Countdown left={left} total={10 * 60} />
        <div className="min-w-0 flex-1">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Port setup: {ps.port}</p>
          <p className="font-semibold">{left > 0 ? <>Automatic recovery is armed: {ps.port} goes back on {ps.bridge || "the customer bridge"} in {mmss(left)} unless you keep it.</> : "Time is up: NetPilot is putting the port back (it checks every minute)."}</p>
          {ps.note && <p className="text-xs text-slate-500">{ps.note}</p>}
        </div>
        <Button variant="outline" onClick={check} disabled={busy === "check"} data-testid="lb-port-check"><RefreshCw className="h-4 w-4" /> Check port status</Button>
      </div>
      {st && <Alert tone={st.clash?.length ? "error" : st.status === "bound" ? "success" : "warning"} className="mt-3" data-testid="lb-port-status">
        {st.advice || st.note || `Status: ${st.status}`}{st.address ? <span className="ml-1 font-mono text-xs">({st.address} via {st.gateway})</span> : null}</Alert>}
      <p className="mt-3 text-sm text-slate-500">Check that customers can still browse and that you can still manage the router, then keep the port setup.</p>
      {manage && <div className="mt-3 flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} data-testid="lb-port-ack" />I have checked customer access and router access and want to keep this port setup.</label>
        <Button disabled={!ack || !!busy || left === 0} onClick={() => act("port-keep")} data-testid="lb-port-keep"><CheckCircle2 className="h-4 w-4" /> Keep port setup</Button>
        <Button variant="ghost" disabled={!!busy} onClick={() => act("port-restore")} data-testid="lb-port-restore">Restore previous settings</Button>
      </div>}
    </section>
  );
}

function RouterLB({ id }: { id: string }) {
  const toast = useToast();
  const [data, setData] = useState<LB | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [picks, setPicks] = useState<Record<string, Pick>>({});
  const [mode, setMode] = useState<"share" | "backup">("share");
  const [main, setMain] = useState("");
  const [review, setReview] = useState(false);
  const [ack, setAck] = useState(false);
  const [left, setLeft] = useState<number | null>(null);
  const [speeds, setSpeeds] = useState<Record<string, { down: number; up: number }>>({});
  const [setupPort, setSetupPort] = useState("");
  const last = useRef<{ at: number; ports: Record<string, Port> } | null>(null);

  const absorb = (d: LB, fresh = false) => {
    setData(d); setError("");
    setLeft(d.seconds_left);
    const now = Date.now(), prev = last.current;
    if (prev && now - prev.at > 1500) {
      const s: Record<string, { down: number; up: number }> = {};
      d.ports.forEach((p) => {
        const o = prev.ports[p.name];
        if (o && p.rx_bytes != null && o.rx_bytes != null) {
          const secs = (now - prev.at) / 1000;
          s[p.name] = { down: Math.max(0, ((p.rx_bytes - o.rx_bytes) * 8) / secs), up: Math.max(0, (((p.tx_bytes || 0) - (o.tx_bytes || 0)) * 8) / secs) };
        }
      });
      setSpeeds(s);
    }
    last.current = { at: now, ports: Object.fromEntries(d.ports.map((p) => [p.name, p])) };
    if (fresh) {
      const links = Object.fromEntries(d.links.map((l) => [l.port, l]));
      setPicks(Object.fromEntries(d.ports.map((p) => [p.name, { on: !!links[p.name], gateway: links[p.name]?.gateway || p.gateway || "", weight: links[p.name]?.weight || 1 }])));
      setMode(d.mode || "share");
      setMain(d.main_port || d.links[0]?.port || "");
    }
  };
  const busy = useRef(false);
  const load = async (fresh = false) => {
    if (busy.current && !fresh) return;  // a slow router answer: don't stack another request behind it
    busy.current = true;
    try { absorb(await api<LB>(`/network/routers/${id}/load-balance/`), fresh); } catch (e) { if (fresh || !data) setError(err(e)); }
    busy.current = false;
    setLoading(false);
  };
  useEffect(() => { load(true); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [id]);
  // Live view: link checks and traffic every 10 s while it is on (the site agent's readings change once a minute).
  const live = data && data.state !== "off";
  useEffect(() => {
    const t = setInterval(() => { if (document.visibilityState === "visible" && !review) load(); }, live ? 10000 : 30000);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, live, review]);
  useEffect(() => {
    if (left == null) return;
    const t = setInterval(() => setLeft((s) => (s == null ? s : Math.max(0, s - 1))), 1000);
    return () => clearInterval(t);
  }, [left == null]); // eslint-disable-line react-hooks/exhaustive-deps

  // A port that is on the customer bridge or switched off can't carry a link, even if it was ticked before.
  const chosen = useMemo(() => (data?.ports || []).filter((p) => picks[p.name]?.on && !p.bridge && !p.disabled).map((p) => ({ port: p.name, gateway: picks[p.name].gateway.trim(), weight: picks[p.name].weight })), [data, picks]);
  const totalW = chosen.reduce((a, l) => a + (l.weight || 1), 0) || 1;
  const mainPort = mode === "backup" ? (chosen.find((l) => l.port === main)?.port || chosen[0]?.port || "") : "";
  const problems = [
    chosen.length < 2 && "Tick at least two ports that have an internet link plugged in.",
    chosen.find((l) => !l.gateway) && `Enter the gateway for ${chosen.find((l) => !l.gateway)!.port}.`,
  ].filter(Boolean) as string[];

  if (loading) return <Loading label="Reading the ports on this router…" />;
  if (error) return <Alert tone="error">{error} <Button size="sm" variant="ghost" onClick={() => load(true)}>Try again</Button></Alert>;
  if (!data) return null;
  const manage = !!data.can_change;

  const act = async (what: "on" | "keep" | "off" | "check", body?: any) => {
    try {
      const d = await post<LB>(`/network/routers/${id}/load-balance/${what}/`, body);
      absorb(d, what === "on" || what === "off");
      toast({ on: "Load balancing is on. Check customers can browse, then keep the settings.", keep: "Settings kept.", off: "Load balancing is off.", check: "Links checked." }[what], "success");
      setReview(false); setAck(false);
    } catch (e) { toast(err(e), "error"); }
  };
  const turnOff = async () => {
    if (!(await confirmAction("Turn off load balancing? The router goes back to its normal internet route; customers may see a short pause."))) return;
    await act("off");
  };

  const isOn = data.state !== "off";
  const portIndex = (name: string) => Math.max(0, (data.links.length ? data.links : chosen).findIndex((l) => l.port === name));

  return (
    <>
      {data.router.demo && <DemoBadge label="Demo router: nothing is changed on real equipment" />}
      {data.ports_error && <Alert tone="warning">{data.ports_error}</Alert>}

      {/* ------------------------------------------------------------------ status */}
      <section className={clsx("card np-pad relative overflow-hidden", isOn && "ring-1", data.state === "trial" ? "ring-amber-400/60" : isOn ? "ring-emerald-400/50" : "")} data-testid="lb-status">
        <div className="pointer-events-none absolute -right-16 -top-16 h-48 w-48 rounded-full bg-electric-500/10 blur-3xl" />
        <div className="flex flex-wrap items-center gap-5">
          <div className={clsx("grid h-14 w-14 place-items-center rounded-2xl", data.state === "trial" ? "bg-amber-500/15 text-amber-500" : isOn ? "bg-emerald-500/15 text-emerald-500" : "bg-slate-500/10 text-slate-400")}>
            {data.state === "trial" ? <Timer className="h-7 w-7" /> : <Shuffle className="h-7 w-7" />}
          </div>
          <div className="min-w-0 flex-1">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Load balancing on {data.router.name}</p>
            <p className="text-xl font-bold" data-testid="lb-state">{data.state === "off" ? "Off" : data.state === "trial" ? "On — waiting for you to confirm" : "On"}</p>
            <p className="text-sm text-slate-500">
              {isOn ? `${data.mode === "share" ? "Sharing the load" : "Backup only"} across ${data.links.length} links` : "The router uses its normal internet route."}
              {data.changed_by && ` · last changed by ${data.changed_by}`}
            </p>
          </div>
          {isOn && (
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" onClick={() => act("check")}><RefreshCw className="h-4 w-4" /> Check links now</Button>
              {manage && <Button variant="danger" onClick={turnOff} data-testid="lb-off"><Power className="h-4 w-4" /> Turn off</Button>}
            </div>
          )}
        </div>
        {data.state === "trial" && (
          <div className="mt-4 rounded-xl border border-amber-300/60 bg-amber-50 p-4 dark:border-amber-400/30 dark:bg-amber-500/10" data-testid="lb-trial">
            <div className="flex flex-wrap items-center gap-4">
              <Countdown left={left ?? 0} total={data.trial_minutes * 60} />
              <div className="min-w-0 flex-1 text-sm">
                <p className="font-semibold text-amber-800 dark:text-amber-200">{(left ?? 0) > 0 ? <>Safe mode: NetPilot turns this off by itself in {mmss(left ?? 0)} unless you keep it.</> : <>Time is up: NetPilot is turning it off (it checks every minute).</>}</p>
                {(left ?? 0) === 0 && data.note && <p className="mt-1 text-amber-800/80 dark:text-amber-100/80" data-testid="lb-trial-note">{data.note}</p>}
                <p className="mt-1 text-amber-800/80 dark:text-amber-100/80">Open a few websites from a device on the customer network (hotspot and PPPoE). Router checks alone can&apos;t prove customers can browse.</p>
              </div>
            </div>
            {manage && (
              <div className="mt-3 flex flex-wrap items-center gap-3">
                <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} data-testid="lb-ack" />
                  I have tested browsing from a customer device and want to keep these settings.</label>
                <Button disabled={!ack || (left ?? 0) === 0} onClick={() => act("keep")} data-testid="lb-keep"><CheckCircle2 className="h-4 w-4" /> Keep settings</Button>
              </div>
            )}
          </div>
        )}
        {data.note && data.state !== "trial" && <p className="mt-3 text-xs text-slate-500">{data.note}</p>}
        {data.installed && data.state === "off" && <Alert tone="warning" className="mt-3">This router still has NetPilot load-balance entries. {manage && <Button size="sm" variant="ghost" onClick={() => act("off")}>Remove them</Button>}</Alert>}
      </section>

      {/* ------------------------------------------------------------------ live links */}
      {isOn && (
        <Card title={<span className="flex items-center gap-2"><Activity className="h-4 w-4 text-electric-500" /> Your internet links</span>}
          subtitle="Each link is checked by pinging the internet through it every few seconds; a link that fails hands its traffic to the others.">
          {data.status_error && <Alert tone="warning" className="mb-3">{data.status_error}</Alert>}
          <TrafficShare health={data.health} speeds={speeds} />
          <div className="mt-4 grid gap-3 md:grid-cols-2 xl:grid-cols-3" data-testid="lb-links">
            {data.health.map((h, i) => <LinkCard key={h.port} h={h} i={i} speed={speeds[h.port]} port={data.ports.find((p) => p.name === h.port)} />)}
          </div>
        </Card>
      )}

      {data.port_setup && (data.port_setup.state === "trial" || data.port_setup.note) && <PortSetupCard id={id} ps={data.port_setup} manage={manage} onDone={(d) => absorb(d, true)} />}

      {/* ------------------------------------------------------------------ setup */}
      <Card title={<span className="flex items-center gap-2"><Network className="h-4 w-4 text-electric-500" /> {isOn ? "Change the links" : "Set up load balancing"}</span>}
        subtitle="Tick the ports with an internet link plugged in. A new line plugged into a port on the customer bridge? Click Set up this port next to it first.">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm" data-testid="lb-ports">
            <thead><tr className="border-b text-xs uppercase tracking-wide text-slate-500 dark:border-white/10">
              <th className="px-2 py-2">Use</th><th className="px-2 py-2">Port</th><th className="px-2 py-2">Status</th><th className="px-2 py-2">Address</th><th className="px-2 py-2">Gateway</th>
              {mode === "share" && <th className="px-2 py-2">Share</th>}
            </tr></thead>
            <tbody>
              {data.ports.map((p) => {
                const pk = picks[p.name] || { on: false, gateway: p.gateway, weight: 1 };
                const set = (v: Partial<Pick>) => setPicks((s) => ({ ...s, [p.name]: { ...pk, ...v } }));
                const blocked = !!p.bridge || p.disabled;
                return (
                  <tr key={p.name} className={clsx("border-b border-slate-100 dark:border-white/5", pk.on && "bg-electric-500/5", blocked && "opacity-60")}>
                    <td className="px-2 py-2"><input type="checkbox" aria-label={`Use ${p.name}`} disabled={blocked || !manage} checked={pk.on && !blocked} onChange={(e) => set({ on: e.target.checked })} /></td>
                    <td className="px-2 py-2"><p className="font-mono font-semibold">{p.name}</p><p className="text-xs text-slate-500">{p.type}{p.comment ? ` · ${p.comment}` : ""}</p></td>
                    <td className="px-2 py-2">{p.bridge ? <div className="flex flex-wrap items-center gap-2"><Badge tone="slate">On customer bridge ({p.bridge})</Badge>
                        {manage && ["ether", "sfp"].includes(p.type) && data.port_setup?.state !== "trial" && <Button size="sm" variant="outline" onClick={() => setSetupPort(p.name)} data-testid={`lb-setup-${p.name}`}>Set up this port</Button>}</div> : p.disabled ? <Badge tone="slate">Disabled</Badge> :
                      p.running ? <Badge tone="green">Cable connected</Badge> : <Badge tone="red">No link</Badge>}</td>
                    <td className="px-2 py-2 font-mono text-xs">{p.address || "—"}{p.source && <span className="ml-1 text-slate-400">({p.source})</span>}</td>
                    <td className="px-2 py-2"><Input className="!py-1.5 font-mono text-xs" value={pk.gateway} disabled={blocked || !manage} placeholder="e.g. 192.168.1.1" onChange={(e) => set({ gateway: e.target.value })} /></td>
                    {mode === "share" && <td className="px-2 py-2">
                      {pk.on ? <div className="flex items-center gap-2"><input type="range" min={1} max={10} value={pk.weight} disabled={!manage} onChange={(e) => set({ weight: Number(e.target.value) })} aria-label={`Share for ${p.name}`} />
                        <span className="w-10 text-right text-xs font-semibold">{Math.round((100 * pk.weight) / totalW)}%</span></div> : <span className="text-xs text-slate-400">—</span>}
                    </td>}
                  </tr>
                );
              })}
              {!data.ports.length && !data.ports_error && <tr><td colSpan={6} className="px-2 py-6 text-center text-slate-500">No internet-capable ports found on this router.</td></tr>}
            </tbody>
          </table>
        </div>

        <div className="mt-5 grid gap-3 md:grid-cols-2" role="radiogroup" aria-label="How to use the links">
          <ModeTile disabled={!manage} active={mode === "share"} onClick={() => setMode("share")} icon={Shuffle} title="Share the load" tag="Recommended"
            text="All links are used at the same time. If one fails, the others carry everything. A customer's visit to one website stays on one link, so banking and video don't break." />
          <ModeTile disabled={!manage} active={mode === "backup"} onClick={() => setMode("backup")} icon={ShieldCheck} title="Backup only"
            text="Everything uses your main link. The others take over only when it fails, and hand back when it recovers." />
        </div>
        {mode === "backup" && chosen.length > 0 && (
          <label className="mt-3 block max-w-xs"><span className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-500">Main link</span>
            <Select value={mainPort} onChange={(e) => setMain(e.target.value)} options={chosen.map((l) => ({ value: l.port, label: l.port }))} /></label>
        )}

        {chosen.length >= 2 && <Preview links={chosen} mode={mode} main={mainPort} />}

        {manage ? (
          <div className="mt-5 flex flex-wrap items-center gap-3">
            <Button size="lg" disabled={problems.length > 0} onClick={() => setReview(true)} data-testid="lb-review"><Power className="h-4 w-4" /> {isOn ? "Review changes" : "Turn on load balancing"}</Button>
            <Button variant="ghost" onClick={() => load(true)}><RefreshCw className="h-4 w-4" /> Refresh ports</Button>
            {problems[0] && <span className="text-sm text-slate-500">{problems[0]}</span>}
          </div>
        ) : <Alert tone="info" className="mt-4">You can see load balancing and check the links. Only the owner or a super admin can change it.</Alert>}
      </Card>

      <Modal open={!!setupPort} onClose={() => setSetupPort("")} title="Set up a port for an internet line" wide>
        <div className="space-y-4" data-testid="lb-port-review">
          <p className="text-sm text-slate-500">Choose the port carrying the internet cable from your second modem or router. Other ports stay on the customer bridge.</p>
          <table className="w-full text-left text-sm"><thead><tr className="border-b text-xs uppercase text-slate-500 dark:border-white/10"><th className="py-2">Setting</th><th className="py-2">Current</th><th className="py-2">Proposed</th></tr></thead>
            <tbody>
              <Row k="Physical port connected to the upstream router" a={setupPort} b={setupPort} />
              <Row k="Customer bridge" a={`On ${data.ports.find((p) => p.name === setupPort)?.bridge || "the bridge"}`} b="Taken off the bridge" />
              <Row k="Address" a="From the customer network" b="From the modem (DHCP)" />
              <Row k="Router's current internet, DNS" a="Unchanged" b="Unchanged" />
            </tbody></table>
          <Alert tone="info">NetPilot first checks that your current internet doesn&apos;t come in through {setupPort}. After the change you have <b>{data.trial_minutes} minutes</b> to check customers and router access and keep it; otherwise the port goes back on the customer bridge by itself.
            {" "}If the modem gives out the same addresses as your customers, NetPilot tells you and you restore it — it never renumbers your customer network.</Alert>
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setSetupPort("")}>Cancel</Button>
            <Button onClick={async () => { const port = setupPort; setSetupPort(""); try { absorb(await post<LB>(`/network/routers/${id}/load-balance/port-setup/`, { port }), true); toast(`${port} is set up. Check the port status, then keep it.`, "success"); } catch (e) { toast(err(e), "error"); } }} data-testid="lb-port-apply">Apply these changes</Button>
          </div>
        </div>
      </Modal>

      {data.script && <Commands script={data.script} />}

      <Modal open={review} onClose={() => setReview(false)} title="Review the proposed changes" wide>
        <div className="space-y-4" data-testid="lb-review-modal">
          <table className="w-full text-left text-sm"><thead><tr className="border-b text-xs uppercase text-slate-500 dark:border-white/10"><th className="py-2">Setting</th><th className="py-2">Current</th><th className="py-2">Proposed</th></tr></thead>
            <tbody>
              <Row k="Load balancing" a={isOn ? data.state_label : "Off"} b="On (safe mode)" />
              <Row k="How links are used" a={isOn ? (data.mode === "share" ? "Share the load" : "Backup only") : "—"} b={mode === "share" ? "Share the load" : `Backup only (main: ${mainPort})`} />
              {chosen.map((l) => {
                const cur = isOn ? data.links.find((x) => x.port === l.port) : undefined;  // off: nothing is in use now
                const curTotal = data.links.reduce((a, x) => a + (x.weight || 1), 0) || 1;
                const curText = cur ? `${cur.gateway}${data.mode === "share" ? ` · ${Math.round((100 * (cur.weight || 1)) / curTotal)}%` : cur.port === (data.main_port || data.links[0]?.port) ? " · main" : " · backup"}` : "not used";
                return <Row key={l.port} k={l.port} a={curText}
                  b={`${l.gateway}${mode === "share" ? ` · ${Math.round((100 * l.weight) / totalW)}%` : l.port === mainPort ? " · main" : " · backup"}`} />;
              })}
              {isOn && data.links.filter((x) => !chosen.find((l) => l.port === x.port)).map((x) => <Row key={x.port} k={x.port} a={x.gateway} b="not used" />)}
            </tbody></table>
          <Alert tone="info">NetPilot only adds its own routes, marks and NAT entries (labelled “{"NetPilot LB"}”); nothing else on the router is changed, and turning it off removes exactly those.
            {" "}After turning it on you have <b>{data.trial_minutes} minutes</b> to confirm customers can browse, or it switches back by itself.
            {data.router.management === "agent" && " This router is behind Starlink: the site agent applies it within a minute."}</Alert>
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setReview(false)}>Cancel</Button>
            <Button onClick={() => act("on", { mode, links: chosen, main_port: mainPort })} data-testid="lb-apply"><Power className="h-4 w-4" /> Apply these changes</Button>
          </div>
        </div>
      </Modal>
    </>
  );
}

function Row({ k, a, b }: { k: string; a: string; b: string }) {
  return <tr className="border-b border-slate-100 dark:border-white/5"><td className="py-2 font-medium">{k}</td><td className="py-2 text-slate-500">{a}</td>
    <td className={clsx("py-2", a !== b && "font-semibold text-electric-600 dark:text-electric-300")}>{b}</td></tr>;
}

function ModeTile({ active, onClick, icon: Icon, title, text, tag, disabled }: { active: boolean; onClick: () => void; icon: any; title: string; text: string; tag?: string; disabled?: boolean }) {
  return (
    <button type="button" role="radio" aria-checked={active} onClick={onClick} disabled={disabled}
      className={clsx("rounded-2xl border p-4 text-left transition disabled:cursor-default", active ? "border-electric-500 bg-electric-500/5 shadow-card" : "border-slate-200 dark:border-white/10", !disabled && !active && "hover:border-electric-300")}>
      <div className="flex items-center gap-2">
        <Icon className={clsx("h-5 w-5", active ? "text-electric-500" : "text-slate-400")} />
        <span className="font-semibold">{title}</span>{tag && <Badge tone="blue">{tag}</Badge>}
        <span className={clsx("ml-auto h-4 w-4 rounded-full border-2", active ? "border-electric-500 bg-electric-500 shadow-[inset_0_0_0_3px_white] dark:shadow-[inset_0_0_0_3px_rgb(15,23,42)]" : "border-slate-300")} />
      </div>
      <p className="mt-2 text-sm text-slate-500">{text}</p>
    </button>
  );
}

/** Customers → links: how traffic will flow with these settings. */
function Preview({ links, mode, main }: { links: { port: string; weight: number }[]; mode: string; main: string }) {
  const total = links.reduce((a, l) => a + l.weight, 0) || 1;
  return (
    <div className="mt-5 rounded-2xl border border-dashed border-slate-300 p-4 dark:border-white/15" data-testid="lb-preview">
      <p className="mb-3 text-xs font-semibold uppercase tracking-wide text-slate-500">How traffic will flow</p>
      <div className="flex items-center gap-3">
        <div className="flex shrink-0 flex-col items-center gap-1 text-xs text-slate-500"><Users className="h-6 w-6 text-navy-700 dark:text-white" />Customers</div>
        <div className="flex-1 space-y-2">
          {links.map((l, i) => {
            const pct = mode === "share" ? Math.round((100 * l.weight) / total) : l.port === main ? 100 : 0;
            return (
              <div key={l.port} className="flex items-center gap-3">
                <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-slate-100 dark:bg-white/5">
                  <div className={clsx("h-full rounded-full transition-all duration-500", COLORS[i % 6], mode === "backup" && pct === 0 && "!w-full opacity-20")} style={{ width: `${pct}%` }} />
                </div>
                <span className="w-36 truncate font-mono text-xs">{l.port}</span>
                <span className="w-24 text-right text-xs font-semibold">{mode === "share" ? `${pct}%` : pct ? "all traffic" : "standby"}</span>
              </div>
            );
          })}
        </div>
        <Globe2 className="h-6 w-6 shrink-0 text-slate-400" />
      </div>
    </div>
  );
}

function TrafficShare({ health, speeds }: { health: Health[]; speeds: Record<string, { down: number; up: number }> }) {
  const rows = health.map((h, i) => ({ h, i, total: (speeds[h.port]?.down || 0) + (speeds[h.port]?.up || 0) }));
  const sum = rows.reduce((a, r) => a + r.total, 0);
  return (
    <div data-testid="lb-share">
      <div className="mb-1 flex justify-between text-xs text-slate-500"><span className="flex items-center gap-1"><ArrowDownUp className="h-3.5 w-3.5" /> Traffic right now</span><span>{sum ? rate(sum) : "measuring…"}</span></div>
      <div className="flex h-3 overflow-hidden rounded-full bg-slate-100 dark:bg-white/5">
        {sum > 0 && rows.map((r) => <div key={r.h.port} title={`${r.h.port}: ${rate(r.total)}`} className={clsx("h-full transition-all duration-700", COLORS[r.i % 6])} style={{ width: `${(100 * r.total) / sum}%` }} />)}
      </div>
    </div>
  );
}

function LinkCard({ h, i, speed, port }: { h: Health; i: number; speed?: { down: number; up: number }; port?: Port }) {
  const state = h.up == null ? "unknown" : h.up ? "up" : "down";
  const carrying = h.carried_by && h.carried_by !== h.port ? `Its traffic is going through ${h.carried_by}` : null;
  return (
    <div className={clsx("rounded-2xl border p-4", state === "down" ? "border-red-300 bg-red-50/60 dark:border-red-500/30 dark:bg-red-500/5" : "border-slate-200 dark:border-white/10")}>
      <div className="flex items-center gap-2">
        <span className="relative flex h-3 w-3">
          {state === "up" && <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-60" />}
          <span className={clsx("relative inline-flex h-3 w-3 rounded-full", state === "up" ? "bg-emerald-500" : state === "down" ? "bg-red-500" : "bg-slate-400")} />
        </span>
        <span className="font-mono font-semibold">{h.port}</span>
        <Badge tone={h.role === "backup" ? "slate" : "blue"} className="ml-auto">{h.role === "main" ? "Main" : h.role === "backup" ? "Backup" : "Sharing"}</Badge>
      </div>
      <div className="mt-3 grid grid-cols-3 gap-2 text-center">
        <Metric label="Internet" value={state === "up" ? "Working" : state === "down" ? "Down" : "Checking"} tone={state === "down" ? "text-red-500" : state === "up" ? "text-emerald-500" : ""} />
        <Metric label="Ping" value={h.ping_ms != null ? `${Math.round(h.ping_ms)} ms` : "—"} />
        <Metric label="Loss" value={h.loss_percent != null ? `${h.loss_percent}%` : "—"} />
      </div>
      <div className="mt-3 flex items-center justify-between text-xs text-slate-500">
        <span className={clsx("flex items-center gap-1", TEXT[i % 6])}><Wifi className="h-3.5 w-3.5" /> ↓ {speed ? rate(speed.down) : "…"} · ↑ {speed ? rate(speed.up) : "…"}</span>
        <span className="font-mono">via {h.gateway}</span>
      </div>
      {carrying && <p className="mt-2 flex items-center gap-1 text-xs font-medium text-amber-600"><Layers className="h-3.5 w-3.5" /> {carrying}</p>}
      {state === "down" && <p className="mt-2 flex items-center gap-1 text-xs text-red-600"><XCircle className="h-3.5 w-3.5" /> No internet through this link{port && !port.running ? " (cable unplugged)" : ""}. The other links are carrying its customers.</p>}
      <p className="mt-2 text-[11px] text-slate-400">Checked by pinging {h.probe} through this link{h.ping_error ? ` · ${h.ping_error}` : ""}</p>
    </div>
  );
}

function Metric({ label, value, tone }: { label: string; value: string; tone?: string }) {
  return <div className="rounded-xl bg-slate-50 px-2 py-2 dark:bg-white/5"><p className="text-[11px] uppercase tracking-wide text-slate-500">{label}</p><p className={clsx("text-sm font-bold", tone)}>{value}</p></div>;
}

function Countdown({ left, total }: { left: number; total: number }) {
  const r = 22, c = 2 * Math.PI * r, f = total ? left / total : 0;
  return (
    <div className="relative grid h-14 w-14 shrink-0 place-items-center">
      <svg viewBox="0 0 52 52" className="absolute inset-0 -rotate-90"><circle cx="26" cy="26" r={r} fill="none" strokeWidth="4" className="stroke-amber-200 dark:stroke-amber-500/20" />
        <circle cx="26" cy="26" r={r} fill="none" strokeWidth="4" strokeLinecap="round" className="stroke-amber-500 transition-all duration-1000" strokeDasharray={c} strokeDashoffset={c * (1 - f)} /></svg>
      <span className="text-xs font-bold tabular-nums text-amber-700 dark:text-amber-200" data-testid="lb-countdown">{mmss(left)}</span>
    </div>
  );
}

function Commands({ script }: { script: string }) {
  const [open, setOpen] = useState(false);
  const toast = useToast();
  return (
    <Card>
      <button type="button" className="flex w-full items-center gap-2 text-left" onClick={() => setOpen(!open)}>
        <span className="font-semibold">RouterOS commands</span><span className="text-sm text-slate-500">— exactly what NetPilot puts on the router</span>
        <ChevronDown className={clsx("ml-auto h-4 w-4 transition", open && "rotate-180")} />
      </button>
      {open && <div className="mt-3">
        <div className="mb-2 flex justify-end"><Button size="sm" variant="outline" onClick={() => { navigator.clipboard.writeText(script); toast("Copied", "success"); }}><Copy className="h-3.5 w-3.5" /> Copy</Button></div>
        <pre className="max-h-96 overflow-auto rounded-xl bg-slate-900 p-3 text-xs leading-relaxed text-slate-100">{script}</pre>
      </div>}
    </Card>
  );
}
