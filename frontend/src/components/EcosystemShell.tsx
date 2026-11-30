"use client";
import { Briefcase, Film, GraduationCap, Home, ShoppingBag, Store, Users } from "lucide-react";
import AppShell from "./AppShell";
import { homeFor, useAuth } from "@/lib/auth";

/** Shared navigation for the NetPilot ecosystem apps (Academy, Market, Community, Careers, Entertainment). */
export default function EcosystemShell({ portal, children, extra = [] }: { portal: string; children: React.ReactNode; extra?: any[] }) {
  const { user } = useAuth();
  return (
    <AppShell portal={portal} nav={[
      ...(extra.length ? [{ title: portal, items: extra }] : []),
      { title: "NetPilot ecosystem", items: [
        { href: "/learn", label: "Academy", icon: GraduationCap }, { href: "/market", label: "Market", icon: ShoppingBag },
        { href: "/community", label: "Community", icon: Users }, { href: "/careers", label: "Careers", icon: Briefcase }, { href: "/play", label: "Entertainment", icon: Film },
      ] },
      ...(user ? [{ items: [{ href: homeFor(user), label: "My portal", icon: user.role === "marketplace_vendor" ? Store : Home }] }] : []),
    ]}>{children}</AppShell>
  );
}
