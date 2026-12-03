"use client";
import { Award, BarChart3, Boxes, Briefcase, Building2, ClipboardList, Cpu, FileText, Handshake, LayoutDashboard, Map, MessageCircle, Package, Settings, ShieldAlert, ShieldCheck, Users, Wallet, Wifi } from "lucide-react";
import AppShell from "@/components/AppShell";
import { STAFF_ROLES } from "@/lib/auth";

const NAV = [
  { items: [{ href: "/admin", label: "Executive dashboard", icon: LayoutDashboard, code: "dashboard.view" }] },
  { title: "Operations", items: [
    { href: "/admin/customers", label: "Customers", icon: Users, code: "customers.view" },
    { href: "/admin/subscriptions", label: "Subscriptions", icon: ClipboardList, code: "subscriptions.view" },
    { href: "/admin/packages", label: "Packages & catalog", icon: Package, code: "catalog.view" },
    { href: "/admin/sales", label: "Sales & coverage", icon: Map, code: "coverage.view" },
    { href: "/admin/hotspots", label: "Hotspots", icon: Wifi, code: "hotspot.view" },
    { href: "/admin/business", label: "Business accounts", icon: Building2, code: "business.manage" },
    { href: "/admin/whatsapp", label: "WhatsApp", icon: MessageCircle, code: "support.view" },
  ] },
  { title: "Finance", items: [{ href: "/admin/finance", label: "NetPilot Pay & finance", icon: Wallet, code: "payments.view" }] },
  { title: "Growth", items: [
    { href: "/admin/rewards", label: "Rewards & referrals", icon: Award, code: "rewards.view" },
    { href: "/admin/partners", label: "Partners & resellers", icon: Handshake, code: "partners.view" },
    { href: "/admin/ecosystem", label: "Ecosystem admin", icon: Boxes, code: "community.moderate" },
  ] },
  { title: "Insight", items: [
    { href: "/admin/reports", label: "Reports & BI", icon: BarChart3, code: "reports.view" },
    { href: "/ai", label: "AI Intelligence Centre", icon: Cpu, code: "ai.use_staff" },
  ] },
  { title: "Administration", items: [
    { href: "/admin/employees", label: "Employees & roles", icon: Briefcase, code: "staff.view" },
    { href: "/admin/settings", label: "Settings & integrations", icon: Settings, code: "settings.manage" },
    { href: "/admin/security", label: "Security & fraud", icon: ShieldAlert, code: "audit.view" },
    { href: "/admin/audit", label: "Audit trail", icon: ShieldCheck, code: "audit.view" },
    { href: "/noc", label: "Network Operations", icon: FileText, code: "network.view" },
  ] },
];

export default function Layout({ children }: { children: React.ReactNode }) {
  return <AppShell portal="Admin Command Centre" nav={NAV} allow={(_, role) => STAFF_ROLES.includes(role)}>{children}</AppShell>;
}
