"use client";
import { Badge, Button, Card, PageHeader, Table } from "@/components/ui";
import { remaining } from "@/lib/format";
import { useApi } from "@/lib/hooks";

export default function Hotspot() {
  const v = useApi<any>("/hotspot/me/");
  const near = useApi<any>("/hotspot/locations/nearby/");
  return (
    <div>
      <PageHeader title="Wi-Fi vouchers" subtitle="Public Wi-Fi access you've bought at NetPilot hotspots." />
      <Card title="My vouchers"><Table rows={v.data ?? []} empty="No vouchers yet." columns={[{ key: "code", label: "Code", render: (x: any) => <span className="font-mono">{x.code}</span> }, { key: "package", label: "Package" }, { key: "location", label: "Location" },
        { key: "status", label: "Status", render: (x: any) => <Badge>{x.status}</Badge> }, { key: "remaining_seconds", label: "Time left", render: (x: any) => x.remaining_seconds == null ? "Not started" : remaining(x.remaining_seconds) }]} /></Card>
      <Card className="mt-6" title="Nearby hotspots"><div className="grid gap-3 sm:grid-cols-2">{(near.data ?? []).map((h: any) => <div key={h.id} className="flex items-center justify-between rounded-xl border border-slate-200 p-4 dark:border-white/10"><div><p className="font-medium">{h.name}</p><p className="text-sm text-slate-500">{h.address}</p></div><Button size="sm" href={`/wifi/${h.slug}`}>Buy access</Button></div>)}</div></Card>
    </div>
  );
}
