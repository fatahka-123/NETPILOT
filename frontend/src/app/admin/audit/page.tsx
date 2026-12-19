"use client";
import ResourcePage, { dateCol } from "@/components/ResourcePage";
import TabbedPage from "@/components/TabbedPage";
import { Badge } from "@/components/ui";

export default function Audit() {
  return <TabbedPage title="Audit trail" subtitle="Immutable record of suspensions, package changes, payment adjustments, refunds, router changes, permission changes and logins." tabs={[
    { value: "audit", label: "Audit log", render: () => <ResourcePage title="Audit log" endpoint="/core/audit-logs/" exportPath="/core/audit-logs/export/"
      filters={[{ name: "category", label: "Category", options: ["auth", "customer", "subscription", "payment", "network", "permission", "data_access", "ai", "settings", "general"] }]}
      columns={[dateCol("created_at", "When"), { key: "actor_label", label: "Actor" }, { key: "category", label: "Category", render: (a: any) => <Badge tone="blue">{a.category}</Badge> }, { key: "action", label: "Action", render: (a: any) => <span className="font-mono text-xs">{a.action}</span> }, { key: "target_repr", label: "Target" }, { key: "ip_address", label: "IP" }]} /> },
    { value: "logins", label: "Authentication history", render: () => <ResourcePage title="Login events" endpoint="/accounts/login-events/" filters={[{ name: "event", label: "Event", options: ["login_success", "login_failed", "login_locked", "mfa_failed", "logout", "password_reset_requested"] }]}
      columns={[dateCol("created_at", "When"), { key: "email_attempted", label: "Email" }, { key: "event", label: "Event", render: (e: any) => <Badge>{e.event}</Badge> }, { key: "ip_address", label: "IP" }, { key: "user_agent", label: "Device", render: (e: any) => <span className="line-clamp-1 max-w-xs text-xs">{e.user_agent}</span> }]} /> },
    { value: "ai", label: "AI actions", render: () => <ResourcePage title="AI tool executions" endpoint="/ai/tool-executions/" filters={[{ name: "status", label: "Status", options: ["completed", "executed", "proposed", "approved", "rejected", "denied", "error"] }]}
      columns={[dateCol("created_at", "When"), { key: "user", label: "User" }, { key: "tool", label: "Tool", render: (t: any) => <span className="font-mono text-xs">{t.tool}</span> }, { key: "status", label: "Status", render: (t: any) => <Badge>{t.status}</Badge> }, { key: "linked_object", label: "Object" }]} /> },
    { value: "retention", label: "Data retention", render: () => <ResourcePage title="Retention policies" subtitle="Applied every day. Removed when older than the days set (minimum 30): connection_logs, ai_conversations, support_chats (closed), camera_recordings. Never removed, whatever the days: payment_records, invoices, receipts, audit_logs, tax records. Support tickets are kept." endpoint="/core/retention-policies/" canCreate canEdit columns={[{ key: "data_type", label: "Data" }, { key: "retention_days", label: "Days" }, { key: "legal_basis", label: "Basis" }]} fields={[{ name: "data_type", required: true }, { name: "retention_days", type: "number", required: true }, { name: "legal_basis" }, { name: "description", type: "textarea" }]} /> },
    { value: "privacy", label: "Privacy requests", render: () => <ResourcePage title="Data subject requests" endpoint="/core/privacy-requests/" columns={[dateCol("created_at", "Received"), { key: "user", label: "User" }, { key: "request_type", label: "Type", render: (r: any) => <Badge tone="blue">{r.request_type}</Badge> }, { key: "status", label: "Status", render: (r: any) => <Badge>{r.status}</Badge> }, { key: "details", label: "Details" }]}
      actions={[{ label: "Fulfil", endpoint: (r: any) => `/core/privacy-requests/${r.id}/fulfil/`, show: (r: any) => r.status === "pending", confirm: "Fulfil this request? Deletion anonymises the account." }]} /> },
  ]} />;
}
