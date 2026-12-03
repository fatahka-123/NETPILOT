"use client";
import { LiveSessions } from "@/components/hotspot";
import { PageHeader } from "@/components/ui";

export default function Page() {
  return <div><PageHeader title="Live sessions" subtitle="Devices connected right now, with time and data left." /><LiveSessions /></div>;
}
