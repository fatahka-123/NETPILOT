"use client";
import WhatsAppInbox from "@/components/WhatsAppInbox";
import { PageHeader } from "@/components/ui";

export default function WhatsAppPage() {
  return (
    <div>
      <PageHeader title="WhatsApp" subtitle="Customers' WhatsApp chats. The bot answers on its own; anyone who asks for a person is listed first." />
      <WhatsAppInbox />
    </div>
  );
}
