"use client";
import ResourcePage, { dateCol, statusCol } from "@/components/ResourcePage";

export default function Provisioning() {
  return <ResourcePage title="Provisioning jobs" subtitle="Subscriber activations, suspensions and profile changes with step-by-step results and automatic rollback." endpoint="/network/provisioning-jobs/"
    filters={[{ name: "status", label: "Status", options: ["queued", "running", "succeeded", "failed", "rolled_back", "simulated"] }, { name: "action", label: "Action", options: ["provision", "suspend", "restore", "change_profile", "deprovision", "fup"] }]}
    columns={[dateCol("created_at", "When"), { key: "subscription", label: "Subscription" }, { key: "action", label: "Action" }, statusCol(), { key: "steps", label: "Steps", render: (j: any) => <span className="text-xs">{j.steps.map((s: any) => `${s.ok ? "✓" : "✗"} ${s.step}`).join("  ")}</span> }, { key: "error", label: "Error", render: (j: any) => <span className="text-xs text-red-600">{j.error}</span> }]}
    actions={[{ label: "Retry", endpoint: (j: any) => `/network/provisioning-jobs/${j.id}/retry/`, show: (j: any) => ["failed", "rolled_back"].includes(j.status) }]} />;
}
