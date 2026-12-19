"use client";
import { AreaSeries } from "@/components/Charts";
import ResourcePage from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { Alert, Badge, Button, Card, Loading, Stat, Table } from "@/components/ui";
import { download } from "@/lib/api";
import { dt, kes, money } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { Activity, Building2, Receipt, ShieldCheck } from "lucide-react";
import { AppNudge } from "@/components/AppInstall";

function Overview() {
  const { data, error, loading } = useApi<any>("/business/accounts/dashboard/");
  const acct = useApi<any>("/business/accounts/");
  if (loading) return <Loading />;
  if (error) return <Alert tone="info">{error.message} Contact your account manager to link your login to a business account.</Alert>;
  const id = acct.data?.results?.[0]?.id;
  return (
    <div className="space-y-6">
      <AppNudge />
      <div className="grid gap-4 sm:grid-cols-4">
        <Stat icon={Building2} label="Branches" value={data.branches.length} hint={`Support tier: ${data.support_tier}`} />
        <Stat icon={ShieldCheck} label={`Uptime (${data.sla.period_days}d)`} value={data.sla.uptime_percent != null ? `${data.sla.uptime_percent}%` : "—"} hint={`Target ${data.sla.target}% · ${data.sla.met ? "met" : "not met"}`} tone={data.sla.met ? "green" : "amber"} />
        <Stat icon={Receipt} label="Outstanding balance" value={money(data.billing.outstanding)} tone={+data.billing.outstanding > 0 ? "amber" : "green"} />
        <Stat icon={Activity} label="Open tickets" value={data.open_tickets} />
      </div>
      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2" title="Data usage (30 days)" action={data.usage.simulated && <Badge tone="amber">Simulated</Badge>}>
          {data.usage.has_data ? <AreaSeries data={data.usage.daily} x="date" y={["download_gb", "upload_gb"]} format={(v) => `${v} GB`} /> : <p className="text-sm text-slate-500">No usage data yet.</p>}
        </Card>
        <Card title="Service level" action={id && <Button size="sm" variant="outline" onClick={() => download(`/business/accounts/${id}/sla/?export=1&format_type=pdf`, "sla-report.pdf")}>PDF report</Button>}>
          <p className="text-sm">Incidents: <b>{data.sla.incidents}</b></p><p className="text-sm">Downtime: <b>{data.sla.downtime_minutes} min</b></p><p className="text-sm">Tickets: <b>{data.sla.tickets}</b></p><p className="mt-2 text-xs text-slate-500">{data.sla.method}</p>
        </Card>
      </div>
      <Card title="Branches & connections"><Table rows={data.branches} columns={[{ key: "name", label: "Branch" }, { key: "package", label: "Package" }, { key: "status", label: "Status", render: (b: any) => <Badge>{b.status}</Badge> }, { key: "expires_at", label: "Renews", render: (b: any) => dt(b.expires_at) }, { key: "employees", label: "Devices" }]} /></Card>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Recent payments"><Table rows={data.billing.recent_payments} columns={[{ key: "mpesa_receipt", label: "Receipt" }, { key: "amount", label: "Amount", render: (p: any) => money(p.amount) }, { key: "verified_at", label: "Date", render: (p: any) => dt(p.verified_at) }]} /></Card>
        <Card title="Equipment"><Table rows={data.equipment} columns={[{ key: "equipment_type", label: "Type" }, { key: "make", label: "Make" }, { key: "model", label: "Model" }, { key: "serial_number", label: "Serial" }]} /></Card>
      </div>
    </div>
  );
}

export default function Business() {
  return <TabbedPage title="Business dashboard" subtitle="Branches, employee access, guest Wi-Fi, SLA and business services" tabs={[
    { value: "overview", label: "Overview", render: () => <Overview /> },
    { value: "branches", label: "Branches", render: () => <ResourcePage title="Branches" endpoint="/business/branches/" canEdit columns={[{ key: "name", label: "Branch" }, { key: "contact_name", label: "Contact" }, { key: "contact_phone", label: "Phone" }]} fields={[{ name: "name", required: true }, { name: "contact_name" }, { name: "contact_phone" }]} /> },
    { value: "access", label: "Employee access", render: () => <ResourcePage title="Employee devices" subtitle="Each change goes to our network team as a ticket; they apply it on your branch router. Synced shows Yes once it's done." endpoint="/business/employee-access/" canCreate canEdit canDelete
      columns={[{ key: "employee_name", label: "Employee" }, { key: "device_label", label: "Device" }, { key: "mac_address", label: "MAC" }, { key: "policy", label: "Policy" }, { key: "synced_to_router", label: "Synced", render: (r: any) => r.synced_to_router ? "Yes" : "Pending" }]}
      fields={[{ name: "branch", type: "select", required: true, optionsFrom: { endpoint: "/business/branches/", label: "name" } }, { name: "employee_name", required: true }, { name: "device_label" }, { name: "mac_address", hint: "AA:BB:CC:DD:EE:FF" }, { name: "policy", type: "select", options: [{ value: "full", label: "Full access" }, { value: "work_hours", label: "Work hours only" }, { value: "restricted", label: "Restricted (filtered)" }, { value: "blocked", label: "Blocked" }] }, { name: "is_active", type: "checkbox" }]} defaults={{ policy: "full", is_active: true }} /> },
    { value: "guest", label: "Guest Wi-Fi", render: () => <ResourcePage title="Guest networks" subtitle="Each change goes to our network team as a ticket; they set it up on your branch router." endpoint="/business/guest-networks/" canCreate canEdit canDelete
      columns={[{ key: "ssid", label: "SSID" }, { key: "bandwidth_limit_mbps", label: "Limit (Mbps)" }, { key: "client_isolation", label: "Isolation", render: (g: any) => g.client_isolation ? "On" : "Off" }, { key: "is_enabled", label: "Enabled", render: (g: any) => g.is_enabled ? "Yes" : "No" }]}
      fields={[{ name: "branch", type: "select", required: true, optionsFrom: { endpoint: "/business/branches/", label: "name" } }, { name: "ssid", required: true }, { name: "bandwidth_limit_mbps", type: "number" }, { name: "client_isolation", type: "checkbox" }, { name: "requires_voucher", type: "checkbox" }, { name: "is_enabled", type: "checkbox" }]} defaults={{ bandwidth_limit_mbps: 5, client_isolation: true, is_enabled: true }} /> },
    { value: "services", label: "Business services", render: () => <div className="space-y-6">
      <ResourcePage title="Productivity services" subtitle="Domains, email, cloud backup, accounting and more from vetted partners." endpoint="/business/productivity-services/" columns={[{ key: "name", label: "Service" }, { key: "category", label: "Category" }, { key: "provider", label: "Provider" }, { key: "description", label: "Description" }]} />
      <ResourcePage title="Service requests" endpoint="/business/service-requests/" canCreate columns={[{ key: "request_type", label: "Type" }, { key: "details", label: "Details" }, { key: "status", label: "Status", render: (r: any) => <Badge>{r.status}</Badge> }]}
        fields={[{ name: "service", type: "select", optionsFrom: { endpoint: "/business/productivity-services/", label: "name" } }, { name: "branch", type: "select", optionsFrom: { endpoint: "/business/branches/", label: "name" } }, { name: "request_type", type: "select", options: ["service_activation", "upgrade", "static_ip", "new_branch", "relocation", "other"] }, { name: "details", type: "textarea", required: true }]} defaults={{ request_type: "service_activation" }} /></div> },
    { value: "admins", label: "Account admins", render: () => <ResourcePage title="Account administrators" endpoint="/business/admins/" columns={[{ key: "user_email", label: "User" }, { key: "role", label: "Role" }]} /> },
  ]} />;
}
