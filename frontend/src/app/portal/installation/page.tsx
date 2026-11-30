"use client";
import { useState } from "react";
import { ResourceForm } from "@/components/ResourcePage";
import { Alert, Badge, Card, PageHeader, Table, useToast } from "@/components/ui";
import { post } from "@/lib/api";
import { date, kes } from "@/lib/format";
import { useApi } from "@/lib/hooks";

export default function Installation() {
  const toast = useToast();
  const reqs = useApi<any>("/support/installations/");
  const [gps, setGps] = useState<{ latitude?: string; longitude?: string }>({});
  const list = reqs.data?.results ?? [];
  return (
    <div>
      <PageHeader title="Installation" subtitle="Request a new connection and track progress." />
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Request installation">
          <button type="button" className="link mb-4 text-sm" onClick={() => navigator.geolocation?.getCurrentPosition((p) => setGps({ latitude: p.coords.latitude.toFixed(6), longitude: p.coords.longitude.toFixed(6) }))}>
            {gps.latitude ? `📍 Location captured (${gps.latitude}, ${gps.longitude})` : "Share my exact location (optional, improves the estimate)"}</button>
          <ResourceForm key={gps.latitude || "x"} submitLabel="Submit request" initial={{ ...gps, gps_consent: !!gps.latitude }} fields={[
            { name: "address_line", label: "Address / house", required: true }, { name: "estate" }, { name: "town" }, { name: "landmark" },
            { name: "package", type: "select", optionsFrom: { endpoint: "/catalog/products/?category=internet", label: "name" } },
            { name: "preferred_date", type: "date" }, { name: "notes", type: "textarea" },
            { name: "latitude" }, { name: "longitude" }, { name: "gps_consent", type: "checkbox", label: "I consent to storing my GPS location" },
          ]} onSubmit={async (d) => { await post("/support/installations/", d); toast("Request submitted"); reqs.reload(); }} />
        </Card>
        <Card title="My requests">
          {list.map((r: any) => (
            <div key={r.id} className="mb-4 rounded-xl border border-slate-200 p-4 dark:border-white/10">
              <div className="flex items-center justify-between"><p className="font-semibold">{r.number}</p><Badge>{r.status}</Badge></div>
              {r.preliminary_assessment?.feasible === false ? <Alert tone="warning" className="mt-2">{r.preliminary_assessment.notes?.[0]}</Alert> : (
                <div className="mt-2 text-sm text-slate-600 dark:text-slate-300">
                  <p>Preliminary estimate: <b>{kes(r.preliminary_assessment?.estimated_fee)}</b>, about {r.preliminary_assessment?.estimated_days} days.</p>
                  {r.preliminary_assessment?.notes?.map((n: string) => <p key={n}>• {n}</p>)}
                  <p className="mt-1 text-xs text-slate-500">{r.preliminary_assessment?.disclaimer}</p>
                </div>)}
              {r.preferred_date && <p className="mt-2 text-xs text-slate-500">Preferred date: {date(r.preferred_date)}</p>}
            </div>
          ))}
          {!list.length && <p className="text-sm text-slate-500">No requests yet.</p>}
        </Card>
      </div>
    </div>
  );
}
