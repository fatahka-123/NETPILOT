"use client";
import { Monitoring } from "@/components/hotspot";
import { PageHeader } from "@/components/ui";

export default function Page() {
  return <div><PageHeader title="Network monitoring" subtitle="Router status, connectivity and access-point load." /><Monitoring /></div>;
}
