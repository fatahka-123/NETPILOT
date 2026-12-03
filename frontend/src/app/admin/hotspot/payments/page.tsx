"use client";
import { Payments } from "@/components/hotspot";
import { PageHeader } from "@/components/ui";

export default function Page() {
  return <div><PageHeader title="M-Pesa payments" subtitle="Every hotspot payment: successful, pending and failed." /><Payments /></div>;
}
