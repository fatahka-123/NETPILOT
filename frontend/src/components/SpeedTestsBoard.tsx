"use client";
/** Staff view: everyone's speed tests against their plan, slowest first when filtered, plus the NetPilot Speed Test to run one. */
import { useState } from "react";
import NetPilotSpeedtest from "./NetPilotSpeedtest";
import { Badge, Card, Loading, PageHeader, Select, Table } from "./ui";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";

export default function SpeedTestsBoard({ title = "Speed tests" }: { title?: string }) {
  const [source, setSource] = useState("");
  const [only, setOnly] = useState("all");
  const tests = useApi<any>(`/quality/speed-tests/?page_size=200${source ? `&source=${source}` : ""}`);
  let rows: any[] = tests.data?.results ?? [];
  if (only === "slow") rows = rows.filter((r) => r.percent_of_plan != null && r.percent_of_plan < 50);
  if (only === "ok") rows = rows.filter((r) => r.percent_of_plan != null && r.percent_of_plan >= 85);
  const tone = (p: number | null) => (p == null ? "slate" : p >= 85 ? "green" : p >= 50 ? "amber" : "red");
  return (
    <div className="space-y-6">
      <PageHeader title={title} subtitle="Speeds customers, technicians and staff measured, compared with the plan each customer pays for." />
      <NetPilotSpeedtest mode="staff" onSaved={() => tests.reload()} />
      <Card title="Results" action={<div className="flex gap-2">
        <Select aria-label="Which test" value={source} onChange={(e) => setSource(e.target.value)} options={[{ value: "", label: "All tests" }, { value: "ookla", label: "Speedtest by Ookla" }, { value: "netpilot", label: "NetPilot Speed Test" }]} />
        <Select aria-label="Show" value={only} onChange={(e) => setOnly(e.target.value)} options={[{ value: "all", label: "All results" }, { value: "slow", label: "Below half the plan" }, { value: "ok", label: "Getting the plan speed" }]} />
      </div>}>
        {tests.loading ? <Loading /> : <Table rows={rows} empty="No speed tests yet." columns={[
          { key: "created_at", label: "When", render: (r: any) => dt(r.created_at) },
          { key: "customer_name", label: "Customer", render: (r: any) => r.customer_name ? <span>{r.customer_name} <span className="font-mono text-xs text-slate-500">{r.account_number}</span></span> : <span className="text-slate-400">—</span> },
          { key: "download_mbps", label: "Down / Up", render: (r: any) => `${Number(r.download_mbps).toFixed(1)} / ${Number(r.upload_mbps).toFixed(1)} Mbps` },
          { key: "latency_ms", label: "Ping", render: (r: any) => `${Math.round(r.latency_ms)} ms` },
          { key: "percent_of_plan", label: "Of plan", render: (r: any) => <Badge tone={tone(r.percent_of_plan) as any}>{r.percent_of_plan == null ? "no plan" : `${r.percent_of_plan}% of ${r.package_download_mbps} Mbps`}</Badge> },
          { key: "connection_type", label: "Via", render: (r: any) => r.connection_type === "ethernet" ? "Cable" : r.connection_type === "wifi" ? "Wi-Fi" : "—" },
          { key: "source", label: "Test", render: (r: any) => r.source === "ookla" ? "Ookla" : "NetPilot" },
          { key: "tested_by", label: "By", render: (r: any) => <span className="text-xs">{r.tested_by}{r.note ? ` — ${r.note}` : ""}</span> },
        ]} />}
      </Card>
    </div>
  );
}
