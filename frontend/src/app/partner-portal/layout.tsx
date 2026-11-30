"use client";
import { Handshake } from "lucide-react";
import AppShell from "@/components/AppShell";

export default function Layout({ children }: { children: React.ReactNode }) {
  return <AppShell portal="Partner & reseller portal" nav={[{ items: [{ href: "/partner-portal", label: "Partner dashboard", icon: Handshake }] }]} allow={(can) => can("partners.portal") || can("hotspot.partner")}>{children}</AppShell>;
}
