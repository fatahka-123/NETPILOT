"use client";
import { Check, Minus } from "lucide-react";
import ResourcePage, { statusCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { Badge, Card, Loading, ErrorState } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const ROLES = ["super_admin", "isp_owner", "operations_manager", "network_admin", "finance_manager", "support_agent", "field_technician", "sales_agent", "business_partner", "residential_customer", "business_customer", "institutional_customer", "hotspot_customer", "marketplace_vendor", "academy_instructor", "academy_student"];

function Matrix() {
  const { data, error } = useApi<any>("/accounts/roles/matrix/");
  if (error) return <ErrorState error={error} />;
  if (!data) return <Loading />;
  const perms = Object.keys(data.permissions);
  return (
    <Card title="Permissions matrix" subtitle="Defaults per role. Super administrators can edit role permissions; every change is audited.">
      <div className="overflow-x-auto"><table className="text-xs">
        <thead><tr><th className="sticky left-0 bg-white p-2 text-left dark:bg-charcoal-800">Permission</th>{data.roles.map((r: any) => <th key={r.role} className="p-2 [writing-mode:vertical-rl]">{r.label}</th>)}</tr></thead>
        <tbody>{perms.map((p) => <tr key={p} className="border-t border-slate-100 dark:border-white/5"><td className="sticky left-0 bg-white p-2 dark:bg-charcoal-800" title={data.permissions[p]}><span className="font-mono">{p}</span></td>
          {data.roles.map((r: any) => <td key={r.role} className="p-2 text-center">{r.permissions[p] ? <Check className="mx-auto h-4 w-4 text-emerald-500" /> : <Minus className="mx-auto h-3 w-3 text-slate-300" />}</td>)}</tr>)}</tbody>
      </table></div>
    </Card>
  );
}

export default function Employees() {
  const { can } = useAuth();
  return <TabbedPage title="Employees & roles" tabs={[
    { value: "users", label: "Staff accounts", render: () => <ResourcePage title="Staff" endpoint="/accounts/users/" canCreate={can("staff.manage")} canEdit={can("staff.manage")} canDelete={can("staff.manage")} filters={[{ name: "role", label: "Role", options: ROLES }]}
      columns={[{ key: "full_name", label: "Name", render: (u: any) => <span><span className="font-medium">{u.full_name || "—"}</span><span className="block text-xs text-slate-500">{u.email}</span></span> }, { key: "role_label", label: "Role", render: (u: any) => <Badge tone="blue">{u.role_label}</Badge> },
        { key: "is_active", label: "Status", render: (u: any) => <Badge>{u.is_active ? "active" : "suspended"}</Badge> }, { key: "mfa_enabled", label: "2FA", render: (u: any) => u.mfa_enabled ? "On" : "Off" }, { key: "last_login", label: "Last login", render: (u: any) => dt(u.last_login) }]}
      fields={[{ name: "email", type: "email", required: true }, { name: "first_name" }, { name: "last_name" }, { name: "phone", type: "tel" }, { name: "role", type: "select", required: true, options: ROLES, hint: "Changing roles requires permissions.manage" }, { name: "password", type: "password", createOnly: true, hint: "Leave blank to send a reset link instead" }, { name: "is_active", type: "checkbox" }, { name: "extra_permissions", type: "json", hint: 'Additional permission codes, e.g. ["reports.view"]' }]} defaults={{ is_active: true, role: "support_agent" }} /> },
    { value: "profiles", label: "Employee profiles", render: () => <ResourcePage title="Employee profiles" endpoint="/accounts/employees/" canCreate={can("staff.manage")} canEdit={can("staff.manage")}
      columns={[{ key: "employee_number", label: "No." }, { key: "user_detail", label: "Name", render: (e: any) => e.user_detail?.full_name }, { key: "job_title", label: "Title" }, { key: "is_on_duty", label: "On duty", render: (e: any) => <Badge>{e.is_on_duty ? "active" : "offline"}</Badge> }, { key: "open_tasks", label: "Open work", render: (e: any) => `${e.open_tasks.tickets} tickets · ${e.open_tasks.work_orders} jobs` }]}
      fields={[{ name: "user", type: "select", label: "Staff member", required: true, optionsFrom: { endpoint: "/accounts/users/?is_active=true", label: "email" } }, { name: "employee_number", required: true }, { name: "department", type: "select", optionsFrom: { endpoint: "/accounts/departments/", label: "name" } }, { name: "job_title" }, { name: "hire_date", type: "date" }, { name: "is_on_duty", type: "checkbox" }, { name: "skills", type: "json" }]} /> },
    { value: "departments", label: "Departments", render: () => <ResourcePage title="Departments" endpoint="/accounts/departments/" canCreate canEdit canDelete columns={[{ key: "name", label: "Name" }]} fields={[{ name: "name", required: true }]} /> },
    { value: "shifts", label: "Shifts", render: () => <ResourcePage title="Shifts" endpoint="/accounts/shifts/" canCreate canEdit canDelete columns={[{ key: "employee", label: "Employee" }, { key: "starts_at", label: "Start", render: (s: any) => dt(s.starts_at) }, { key: "ends_at", label: "End", render: (s: any) => dt(s.ends_at) }, { key: "notes", label: "Notes" }]}
      fields={[{ name: "employee", type: "select", required: true, optionsFrom: { endpoint: "/accounts/employees/", label: "employee_number" } }, { name: "starts_at", type: "datetime-local", required: true }, { name: "ends_at", type: "datetime-local", required: true }, { name: "notes" }]} /> },
    { value: "activity", label: "Staff activity", render: () => <ResourcePage title="Login events" endpoint="/accounts/login-events/" columns={[{ key: "email_attempted", label: "Email" }, { key: "event", label: "Event", render: (e: any) => <Badge>{e.event}</Badge> }, { key: "ip_address", label: "IP" }, { key: "created_at", label: "When", render: (e: any) => dt(e.created_at) }]} /> },
    { value: "matrix", label: "Permissions matrix", render: () => <Matrix /> },
    { value: "roles", label: "Edit roles", render: () => <ResourcePage title="Roles" endpoint="/accounts/roles/" canEdit={can("permissions.manage")} columns={[{ key: "name", label: "Role" }, { key: "permissions", label: "Permissions", render: (r: any) => <span className="font-mono text-xs">{r.permissions.join(", ")}</span> }]} fields={[{ name: "permissions", type: "json", required: true }]} /> },
  ]} />;
}
