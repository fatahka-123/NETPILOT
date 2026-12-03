"use client";
import { Packages } from "@/components/hotspot";
import { PageHeader } from "@/components/ui";

export default function Page() {
  return <div><PageHeader title="Bandwidth management" subtitle="Control speeds, data bundles and devices for each package." /><Packages bandwidth /></div>;
}
