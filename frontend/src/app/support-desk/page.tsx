"use client";
import { ask } from "@/components/Dialogs";
import { useState, useEffect } from "react";
import ResourcePage, { dateCol } from "@/components/ResourcePage";
import { Badge, Button, Card, Field, Input, Loading, Modal, Select, Textarea, useToast, ErrorState } from "@/components/ui";
import { post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dt } from "@/lib/format";
import { useApi } from "@/lib/hooks";

import { TicketPanel } from "@/components/support/TicketPanel";

export default function Queue() {
  const [open, setOpen] = useState<number | null>(null);
  // Links such as /support-desk?ticket=12 (from Admin → Communications) open that ticket straight away.
  useEffect(() => {
    const id = Number(new URLSearchParams(window.location.search).get("ticket"));
    if (id) setOpen(id);
  }, []);
  return (
    <>
      <ResourcePage title="Ticket queue" endpoint="/support/tickets/" exportPath="/support/tickets/report/" canCreate createLabel="Log ticket for customer" onRowClick={(t: any) => setOpen(t.id)}
        filters={[{ name: "status", label: "Status", options: ["open", "assigned", "in_progress", "awaiting_customer", "escalated", "resolved", "closed"] }, { name: "priority", label: "Priority", options: ["low", "normal", "high", "urgent"] }, { name: "category", label: "Category", options: ["no_internet", "slow", "intermittent", "billing", "installation", "router", "account", "complaint", "hotspot", "security", "other"] }]}
        columns={[{ key: "number", label: "Ticket", render: (t: any) => <span className="font-mono">{t.number}</span> }, { key: "subject", label: "Subject", render: (t: any) => <span><span className="font-medium">{t.subject}</span><span className="block text-xs text-slate-500">{t.customer_name} · {t.channel}</span></span> },
          { key: "priority", label: "Priority", render: (t: any) => <Badge tone={t.priority === "urgent" ? "red" : t.priority === "high" ? "amber" : "slate"}>{t.priority}</Badge> }, { key: "status", label: "Status", render: (t: any) => <Badge>{t.status}</Badge> },
          { key: "assigned_to_name", label: "Agent" }, { key: "resolution_due_at", label: "Due", render: (t: any) => <span className={new Date(t.resolution_due_at) < new Date() && !["resolved", "closed"].includes(t.status) ? "font-semibold text-red-600" : ""}>{dt(t.resolution_due_at)}</span> }, dateCol("created_at", "Opened")]}
        fields={[{ name: "customer", type: "customer", required: true }, { name: "subject", required: true }, { name: "description", type: "textarea", required: true }, { name: "category", type: "select", options: ["no_internet", "slow", "intermittent", "billing", "installation", "router", "account", "relocation", "complaint", "hotspot", "security", "other"] }, { name: "priority", type: "select", options: ["low", "normal", "high", "urgent"] }, { name: "channel", type: "select", options: ["phone", "walk_in", "email", "whatsapp", "sms"] }]} />
      <Modal open={!!open} onClose={() => setOpen(null)} title="Ticket" wide>{open && <TicketPanel id={open} close={() => setOpen(null)} />}</Modal>
    </>
  );
}
