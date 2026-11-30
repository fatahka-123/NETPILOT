"use client";
import { Bot } from "lucide-react";
import AppShell from "@/components/AppShell";
import { STAFF_ROLES, homeFor, useAuth } from "@/lib/auth";

export default function Layout({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  return <AppShell portal="AI Intelligence Centre" nav={[{ items: [{ href: "/ai", label: "AI Intelligence Centre", icon: Bot }, ...(user ? [{ href: homeFor(user), label: "Back to my portal", icon: Bot }] : [])] }]}
    allow={(can, role) => STAFF_ROLES.includes(role) && can("ai.use_staff")}>{children}</AppShell>;
}
