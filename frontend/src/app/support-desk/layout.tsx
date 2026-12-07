"use client";
import { BarChart3, Gauge, CalendarClock, ClipboardList, Headphones, MessageCircle, MessageSquare, Wrench } from "lucide-react";
import AppShell from "@/components/AppShell";

const NAV = [{ items: [
  { href: "/support-desk", label: "Ticket queue", icon: Headphones }, { href: "/support-desk/chats", label: "Live chats", icon: MessageSquare },
  { href: "/support-desk/whatsapp", label: "WhatsApp", icon: MessageCircle, code: "support.view" },
  { href: "/support-desk/installations", label: "Installations", icon: ClipboardList, code: "fieldops.view" }, { href: "/support-desk/work-orders", label: "Work orders", icon: Wrench, code: "fieldops.view" },
  { href: "/support-desk/maintenance", label: "Maintenance", icon: CalendarClock, code: "fieldops.manage" }, { href: "/support-desk/analytics", label: "Performance", icon: BarChart3, code: "support.view" }, { href: "/support-desk/speedtests", label: "Customer speeds", icon: Gauge, code: "quality.view" },
] }];

export default function Layout({ children }: { children: React.ReactNode }) {
  return <AppShell portal="Support & Field Operations" nav={NAV} allow={(can) => can("support.view") || can("fieldops.view")}>{children}</AppShell>;
}
