"use client";
import { Subscribers } from "@/components/hotspot";
import { PageHeader } from "@/components/ui";

export default function Page() {
  return <div><PageHeader title="Subscribers" subtitle="Everyone who has bought or used hotspot Wi-Fi." /><Subscribers /></div>;
}
