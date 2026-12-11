"use client";
import { Bot, ClipboardList, Gauge, MapPin, Router } from "lucide-react";
import AppShell from "@/components/AppShell";

export default function Layout({ children }: { children: React.ReactNode }) {
  return <AppShell portal="Technician portal" nav={[{ items: [{ href: "/tech", label: "My jobs", icon: ClipboardList }, { href: "/tech/field-tickets", label: "Field tickets", icon: ClipboardList }, { href: "/tech/install-router", label: "Install a router", icon: Router }, { href: "/tech/speedtest", label: "Speed test", icon: Gauge }, { href: "/noc/topology", label: "Network map", icon: MapPin, code: "network.view" }, { href: "/ai?assistant=technician", label: "AI assistant", icon: Bot }] }]}
    allow={(can) => can("fieldops.view")}>{children}</AppShell>;
}
