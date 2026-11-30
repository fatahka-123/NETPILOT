"use client";
import ResourcePage, { statusCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { Badge } from "@/components/ui";

export default function BusinessAdmin() {
  return <TabbedPage title="Business accounts" tabs={[
    { value: "accounts", label: "Accounts", render: () => <ResourcePage title="Business accounts" endpoint="/business/accounts/" canCreate canEdit
      columns={[{ key: "company_name", label: "Company" }, { key: "industry", label: "Industry" }, { key: "support_tier", label: "Support", render: (b: any) => <Badge tone="blue">{b.support_tier}</Badge> }, { key: "sla_uptime_target", label: "SLA %" }, { key: "is_institution", label: "Institution", render: (b: any) => b.is_institution ? "Yes" : "" }]}
      fields={[{ name: "customer", type: "number", required: true, hint: "Customer ID (business type)" }, { name: "company_name", required: true }, { name: "registration_number" }, { name: "kra_pin" }, { name: "industry" }, { name: "billing_email", type: "email" }, { name: "account_manager", type: "number" }, { name: "support_tier", type: "select", options: ["standard", "priority", "premium"] }, { name: "sla_uptime_target", type: "number" }, { name: "centralized_billing", type: "checkbox" }, { name: "is_institution", type: "checkbox" }]} /> },
    { value: "branches", label: "Branches", render: () => <ResourcePage title="Branches" endpoint="/business/branches/" canCreate canEdit columns={[{ key: "business", label: "Business" }, { key: "name", label: "Branch" }, { key: "contact_name", label: "Contact" }, { key: "contact_phone", label: "Phone" }]}
      fields={[{ name: "business", type: "select", required: true, optionsFrom: { endpoint: "/business/accounts/", label: "company_name" } }, { name: "name", required: true }, { name: "location", type: "number" }, { name: "subscription", type: "number" }, { name: "contact_name" }, { name: "contact_phone" }]} /> },
    { value: "services", label: "Productivity marketplace", render: () => <ResourcePage title="Productivity services" endpoint="/business/productivity-services/" canCreate canEdit columns={[{ key: "name", label: "Service" }, { key: "category", label: "Category" }, { key: "provider", label: "Provider" }, { key: "is_partner_billed", label: "Partner-billed", render: (s: any) => s.is_partner_billed ? "Yes" : "" }]}
      fields={[{ name: "name", required: true }, { name: "category", type: "select", options: ["pos", "inventory", "accounting", "email", "hosting", "domain", "cloud_storage", "backup", "communication"] }, { name: "provider", required: true }, { name: "description", type: "textarea" }, { name: "product", type: "number" }, { name: "signup_url" }, { name: "is_partner_billed", type: "checkbox" }, { name: "is_active", type: "checkbox" }]} /> },
    { value: "requests", label: "Service requests", render: () => <ResourcePage title="Business service requests" endpoint="/business/service-requests/" canEdit columns={[{ key: "business", label: "Business" }, { key: "request_type", label: "Type" }, { key: "details", label: "Details" }, statusCol()]} fields={[{ name: "status", type: "select", options: ["submitted", "in_progress", "completed", "declined"] }]} /> },
  ]} />;
}
