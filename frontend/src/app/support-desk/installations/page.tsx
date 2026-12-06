"use client";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";
import { useAuth } from "@/lib/auth";
import { kes } from "@/lib/format";

export default function Installations() {
  const { can } = useAuth();
  const manage = can("fieldops.manage");
  return <ResourcePage title="Installation requests" endpoint="/support/installations/" filters={[{ name: "status", label: "Status", options: ["submitted", "coverage_check", "survey_scheduled", "approved", "scheduled", "in_progress", "completed", "not_feasible", "cancelled"] }]}
    columns={[{ key: "number", label: "Request" }, { key: "customer_name", label: "Customer" }, statusCol(), { key: "preliminary_assessment", label: "Estimate", render: (r: any) => r.preliminary_assessment?.feasible === false ? "Outside coverage" : kes(r.preliminary_assessment?.estimated_fee) },
      { key: "coverage_result", label: "Zone", render: (r: any) => r.coverage_result?.zone || r.coverage_result?.nearest_zone || "—" }, { key: "installation_fee", label: "Fee", render: (r: any) => kes(r.installation_fee) }, dateCol("created_at", "Received")]}
    actions={!manage ? [] : [{ label: "Approve", endpoint: (r: any) => `/support/installations/${r.id}/approve/`, show: (r: any) => ["submitted", "coverage_check"].includes(r.status) },
      { label: "Schedule", endpoint: (r: any) => `/support/installations/${r.id}/schedule/`, show: (r: any) => ["submitted", "approved", "coverage_check", "survey_scheduled"].includes(r.status), prompt: { field: "technician", label: "Technician", optionsFrom: { endpoint: "/support/work-orders/technicians/", label: "label" }, when: { field: "scheduled_start", label: "Date and time" } },
        body: () => ({ scheduled_start: new Date(Date.now() + 864e5).toISOString(), work_type: "installation" }) },
      { label: "Site survey", endpoint: (r: any) => `/support/installations/${r.id}/schedule/`, show: (r: any) => ["coverage_check", "submitted"].includes(r.status), prompt: { field: "technician", label: "Technician for the site survey", optionsFrom: { endpoint: "/support/work-orders/technicians/", label: "label" }, when: { field: "scheduled_start", label: "Date and time" } }, body: () => ({ scheduled_start: new Date(Date.now() + 864e5).toISOString(), work_type: "site_survey" }) },
      { label: "Not feasible", endpoint: (r: any) => `/support/installations/${r.id}/reject/`, show: (r: any) => !["completed", "not_feasible", "cancelled"].includes(r.status), prompt: { field: "reason", label: "Reason (customer is registered as demand)" } }]} />;
}
