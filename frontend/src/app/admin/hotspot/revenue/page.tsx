"use client";
import { Revenue } from "@/components/hotspot";
import { PageHeader } from "@/components/ui";

export default function Page() {
  return <div><PageHeader title="Revenue analytics" subtitle="Daily, weekly and monthly hotspot revenue by package and location." /><Revenue /></div>;
}
