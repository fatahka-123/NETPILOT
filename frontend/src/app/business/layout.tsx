"use client";
import { Building2 } from "lucide-react";
import AppShell from "@/components/AppShell";

export default function Layout({ children }: { children: React.ReactNode }) {
  return <AppShell portal="NetPilot Business" nav={[{ items: [{ href: "/business", label: "Business dashboard", icon: Building2 }, { href: "/business/payments", label: "Billing & payments", icon: Building2 }, { href: "/business/support", label: "Priority support", icon: Building2 }, { href: "/business/security", label: "NetPilot Secure", icon: Building2 }] }]}
    allow={(can, role) => role === "business_customer" || role === "institutional_customer" || can("business.manage")}>{children}</AppShell>;
}
