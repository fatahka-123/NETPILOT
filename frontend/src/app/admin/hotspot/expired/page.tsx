"use client";
import { Expired } from "@/components/hotspot";
import { PageHeader } from "@/components/ui";

export default function Page() {
  return <div><PageHeader title="Expired subscriptions" subtitle="Users are disconnected automatically when their time or data runs out." /><Expired /></div>;
}
