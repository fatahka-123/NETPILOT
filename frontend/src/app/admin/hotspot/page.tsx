"use client";
import Link from "next/link";
import { Overview } from "@/components/hotspot";
import { Button, PageHeader } from "@/components/ui";
import { useAuth } from "@/lib/auth";

export default function Page() {
  const { can } = useAuth();
  return <div><PageHeader title="Public hotspot overview" subtitle={can("finance.view") ? "Live customers, revenue and locations across your public Wi-Fi." : "Live customers, purchases and locations across your public Wi-Fi."}
    actions={can("hotspot.manage") && <Button href="/admin/hotspot/locations?new=1">New location</Button>} /><Overview /></div>;
}
