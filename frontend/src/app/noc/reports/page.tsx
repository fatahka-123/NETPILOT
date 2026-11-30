"use client";
import { Download } from "lucide-react";
import { Button, Card, PageHeader } from "@/components/ui";
import { download } from "@/lib/api";

export default function Reports() {
  return (
    <div>
      <PageHeader title="Network reports" subtitle="Performance, availability, bandwidth and incidents." />
      <div className="grid gap-4 sm:grid-cols-3">{["daily", "weekly", "monthly"].map((p) => (
        <Card key={p} title={`${p[0].toUpperCase() + p.slice(1)} performance`}><div className="flex gap-2">
          <Button size="sm" variant="outline" onClick={() => download(`/network/reports/?period=${p}`, `network-${p}.csv`)}><Download className="h-4 w-4" />CSV</Button>
          <Button size="sm" variant="outline" onClick={() => download(`/network/reports/?period=${p}&format_type=pdf`, `network-${p}.pdf`)}>PDF</Button></div></Card>))}
        <Card title="Incident history"><Button size="sm" variant="outline" onClick={() => download("/network/incidents/report/?format_type=pdf", "incidents.pdf")}>PDF</Button></Card>
        <Card title="Customer connectivity"><Button size="sm" variant="outline" onClick={() => download("/analytics/reports/network/", "routers.csv")}>CSV</Button></Card>
      </div>
    </div>
  );
}
