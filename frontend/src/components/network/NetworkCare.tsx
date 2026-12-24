"use client";
/** Network care screens: planned maintenance calendar, IP address conflicts, reconnecting PPPoE customers. */
import { useEffect, useState } from "react";
import { Alert, Badge, Button, Card, ErrorState, Loading, Select, Stat, Table } from "@/components/ui";
import { api } from "@/lib/api";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { AlertTriangle, RefreshCw, Users } from "lucide-react";

const day = (d: string) => new Date(`${d}T12:00:00`).toLocaleDateString("en-KE", { weekday: "short", day: "numeric", month: "short" });
const time = (d: string) => new Date(d).toLocaleTimeString("en-KE", { hour: "2-digit", minute: "2-digit", timeZone: "Africa/Nairobi" });

// ------------------------------------------------------------------------------------------------ planned maintenance
export function MaintenanceCalendar() {
  const { data, error, reload } = useApi<any>("/network/care/calendar/?days=60");
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Loading />;
  const byDay: Record<string, any[]> = {};
  data.rows.forEach((r: any) => { (byDay[r.day] = byDay[r.day] || []).push(r); });
  return (
    <Card title="Planned maintenance calendar" subtitle="Customers on the routers, sites or areas you tick are warned on WhatsApp and in their app the day before (24 hours ahead). Nothing is sent for work more than a day away yet."
      action={<Badge tone={data.upcoming ? "blue" : "slate"}>{data.upcoming} upcoming</Badge>}>
      {!data.rows.length ? <p className="py-6 text-center text-sm text-slate-500">No planned work. Use “Plan maintenance” below to add some.</p> :
        <div className="space-y-4" data-testid="maintenance-calendar">{Object.entries(byDay).map(([d, rows]) => (
          <div key={d}>
            <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">{day(d)}</p>
            <div className="space-y-2">{rows.map((r: any) => (
              <div key={r.id} className={`flex flex-wrap items-start justify-between gap-3 rounded-xl border p-3 dark:border-white/10 ${r.past ? "border-slate-100 opacity-70" : "border-slate-200"}`}>
                <div>
                  <p className="font-semibold">{time(r.starts)}{r.ends ? `–${time(r.ends)}` : ""} · {r.title}</p>
                  <p className="text-sm text-slate-500">{r.where.join(", ") || "No routers/sites ticked — nobody will be warned"} · {r.customers} customer{r.customers === 1 ? "" : "s"}</p>
                </div>
                <div className="text-right text-xs">
                  {r.held ? <Badge tone="amber">Messages held</Badge> : r.warned_at ? <Badge tone="green">Warned {dt(r.warned_at)}</Badge>
                    : r.past ? <Badge>Done</Badge> : <Badge tone="blue">Warning goes {dt(r.warn_at)}</Badge>}
                  <p className="mt-1 font-mono text-slate-400">{r.reference}</p>
                </div>
              </div>))}</div>
          </div>))}</div>}
    </Card>
  );
}

// ------------------------------------------------------------------------------------------------ IP conflicts
function useRouterPick() {
  const { data } = useApi<any>("/network/router-choices/");
  const routers: any[] = data?.results || [];
  const [rid, setRid] = useState("");
  useEffect(() => {
    if (rid || !routers.length) return;
    const pick = routers.find((r) => !r.sample && r.status === "online") || routers.find((r) => !r.sample) || routers[0];
    setRid(String(pick.id));
  }, [routers, rid]);
  return { routers, rid, setRid };
}

export function IpConflicts() {
  const { routers, rid, setRid } = useRouterPick();
  const [n, setN] = useState(0);
  const { data, loading } = useApi<any>(rid ? `/ops/routers/${rid}/ip-conflicts/` : null, [rid, n]);
  return (
    <div className="space-y-4" data-testid="ip-conflicts">
      <Card title="IP address conflicts" subtitle="Two devices using the same address knock each other offline (a camera, printer or customer router with a wrong fixed address is the usual cause). This reads the router's address table and DHCP leases — nothing is changed."
        action={<div className="flex items-center gap-2"><div className="w-60"><Select aria-label="Router" value={rid} onChange={(e) => setRid(e.target.value)} placeholder="Select router…"
          options={routers.map((r) => ({ value: String(r.id), label: `${r.name}${r.sample ? " (sample)" : ""} — ${r.status}` }))} /></div>
          <Button variant="outline" size="sm" loading={loading} disabled={!rid} onClick={() => setN(n + 1)}>Check again</Button></div>}>
        {!rid ? <p className="text-sm text-slate-500">Add a router first.</p> : loading && !data ? <Loading /> : data?.error ? <Alert tone="warning">{data.error}</Alert>
          : !data?.rows?.length ? <Alert tone="success">No conflicts — {data?.checked ?? 0} addresses checked on {data?.router}.</Alert>
          : <Table noDetails rows={data.rows.map((r: any, i: number) => ({ ...r, id: i }))} columns={[
              { key: "ip", label: "Address", render: (r: any) => <span className="font-mono">{r.ip}</span> }, { key: "kind", label: "Problem", render: (r: any) => <Badge tone="red">{r.kind}</Badge> },
              { key: "devices", label: "Devices", render: (r: any) => <ul className="space-y-0.5 text-xs">{r.devices.map((d: any, i: number) => <li key={i}><span className="font-mono">{d.mac || d.port}</span>{d.name ? ` · ${d.name}` : ""} <span className="text-slate-400">({d.seen_in.join(", ")})</span></li>)}</ul> },
              { key: "fix", label: "What to do", render: (r: any) => <span className="text-sm">{r.fix}</span> }]} />}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ PPPoE reconnects
export function Reconnects() {
  const [days, setDays] = useState("7");
  const { data, error, reload } = useApi<any>(`/network/care/reconnects/?days=${days}`, [days]);
  if (error) return <ErrorState error={error} retry={reload} />;
  return (
    <div className="space-y-4" data-testid="reconnects">
      {!data ? <Loading /> : <>
        <div className="grid gap-4 sm:grid-cols-3">
          <Stat icon={AlertTriangle} label="Customers reconnecting a lot" value={data.rows.length} tone={data.rows.length ? "amber" : "green"} hint="4+ times a day, or 12+ in the period" />
          <Stat icon={RefreshCw} label="Reconnects recorded" value={data.tracked} hint={`Last ${data.days} days`} />
          <Stat icon={Users} label="Worst today" value={data.rows[0]?.today ?? 0} hint={data.rows[0]?.customer || "—"} />
        </div>
        <Card title="Home customers whose connection keeps dropping" subtitle="Worked out from the 5-minute router check: each time a login's connection is newer than before, it dropped and came back. Frequent drops usually mean a loose or damaged cable, a weak signal, or power cuts at the customer's home."
          action={<Select aria-label="Period" value={days} onChange={(e) => setDays(e.target.value)} options={[{ value: "1", label: "Last 24 hours" }, { value: "7", label: "Last 7 days" }, { value: "30", label: "Last 30 days" }]} />}>
          <Table noDetails rows={data.rows.map((r: any) => ({ ...r, id: r.account_id }))} empty={data.tracked ? "No customer is reconnecting often — good." : "Nothing recorded yet. Reconnects are counted from now on, every 5 minutes, on routers that are reporting."}
            columns={[{ key: "customer", label: "Customer", render: (r: any) => (r.account ? `${r.account} · ${r.customer}` : r.customer || "—") }, { key: "login", label: "Login", render: (r: any) => <span className="font-mono text-xs">{r.login}</span> },
              { key: "router", label: "Router" }, { key: "today", label: "Today", render: (r: any) => <Badge tone={r.today >= 10 ? "red" : r.today >= 4 ? "amber" : "slate"}>{r.today}</Badge> },
              { key: "week", label: "In period" }, { key: "last", label: "Last drop", render: (r: any) => dt(r.last) }, { key: "hint", label: "Likely cause", render: (r: any) => <span className="text-xs text-slate-500">{r.hint}</span> }]} />
        </Card>
      </>}
    </div>
  );
}

export const audienceOf = (id: number) => api<any>(`/network/incidents/${id}/audience/`);
