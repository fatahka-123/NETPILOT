"use client";
import { Packages } from "@/components/hotspot";
import { PageHeader } from "@/components/ui";

export default function Page() {
  return <div><PageHeader title="Packages" subtitle="Create Wi-Fi packages (1 hour, 2 hours, daily, data bundles) and choose where they're sold." /><Packages /></div>;
}
