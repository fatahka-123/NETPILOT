"use client";
import ResourcePage from "@/components/ResourcePage";
import { Button, useToast } from "@/components/ui";
import { post } from "@/lib/api";

export default function Maintenance() {
  const toast = useToast();
  return <ResourcePage title="Preventive maintenance" subtitle="Schedules generate work orders automatically when due." endpoint="/support/maintenance-schedules/" canCreate canEdit canDelete
    extraHeader={<Button variant="outline" onClick={async () => { const r = await post("/support/maintenance-schedules/generate_due/"); toast(r.created ? `${r.created} work order${r.created === 1 ? "" : "s"} created and sent to the field team.` : "Nothing is due right now.", "success"); }}>Generate due jobs</Button>}
    columns={[{ key: "name", label: "Schedule" }, { key: "work_type", label: "Type" }, { key: "interval_days", label: "Every (days)" }, { key: "next_due", label: "Next due" }, { key: "is_active", label: "Active", render: (s: any) => s.is_active ? "Yes" : "No" }]}
    fields={[{ name: "name", required: true }, { name: "work_type", type: "select", options: ["maintenance", "inspection", "equipment_replacement"] }, { name: "router", type: "select", optionsFrom: { endpoint: "/network/router-choices/", label: "name" } }, { name: "node", type: "select", optionsFrom: { endpoint: "/network/nodes/", label: "name" } },
      { name: "interval_days", type: "number", required: true }, { name: "next_due", type: "date", required: true }, { name: "default_technician", type: "number" }, { name: "checklist_template", type: "json" }, { name: "notify_customers", type: "checkbox" }, { name: "is_active", type: "checkbox" }]} defaults={{ interval_days: 90, is_active: true }} />;
}
