"use client";
import NetPilotSpeedtest from "@/components/NetPilotSpeedtest";
import OoklaSpeedtest from "@/components/OoklaSpeedtest";
import { Card, Loading, PageHeader, Table } from "@/components/ui";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";

export default function Page() {
  const mine = useApi<any>("/quality/speed-tests/?page_size=50");
  return (
    <div className="space-y-6">
      <PageHeader title="Speed test" subtitle="Prove the speed at every installation and fault visit: run the NetPilot Speed Test at the customer's home and it's saved on their record." />
      <NetPilotSpeedtest mode="staff" onSaved={() => mine.reload()} />
      <OoklaSpeedtest mode="staff" compact onSaved={() => mine.reload()} />
      <Card title="My recent tests">
        {mine.loading ? <Loading /> : <Table rows={mine.data?.results ?? []} empty="No tests yet." columns={[
          { key: "created_at", label: "When", render: (r: any) => dt(r.created_at) },
          { key: "customer_name", label: "Customer", render: (r: any) => r.customer_name ?? "—" },
          { key: "download_mbps", label: "Down / Up", render: (r: any) => `${Number(r.download_mbps).toFixed(1)} / ${Number(r.upload_mbps).toFixed(1)} Mbps` },
          { key: "percent_of_plan", label: "Of plan", render: (r: any) => r.percent_of_plan == null ? "—" : `${r.percent_of_plan}%` },
          { key: "note", label: "Note" },
        ]} />}
      </Card>
    </div>
  );
}
