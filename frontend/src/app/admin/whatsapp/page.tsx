"use client";
import TabbedPage from "@/components/TabbedPage";
import WhatsAppInbox from "@/components/WhatsAppInbox";
import WhatsAppSettings from "@/components/WhatsAppSettings";
import { useAuth } from "@/lib/auth";

export default function WhatsAppAdmin() {
  const { can } = useAuth();
  return <TabbedPage title="WhatsApp self-service" subtitle="Customers check their plan, renew with M-Pesa, report faults and track technicians on WhatsApp." tabs={[
    ...(can("support.view") ? [{ value: "inbox", label: "Conversations", render: () => <WhatsAppInbox /> }] : []),
    ...(can("integrations.view") ? [{ value: "settings", label: "Settings & test bot", render: () => <WhatsAppSettings /> }] : []),
  ]} />;
}
