"use client";
import { SetupGuide } from "@/components/hotspot";
import { PageHeader } from "@/components/ui";

export default function Page() {
  return <div><PageHeader title="Technical setup" subtitle="Components, security rules and how phones reach the sign-in page." /><SetupGuide /></div>;
}
