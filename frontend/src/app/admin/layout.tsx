"use client";
import { Activity, Award, BarChart3, Boxes, Briefcase, Building2, ClipboardList, Cpu, FileText, Gauge, Handshake, HeartPulse, Inbox, LayoutDashboard, Map, MapPin, MessageCircle, MonitorDot, Package, RadioTower, Rocket, Router as RouterIcon, Settings, ShieldAlert, ShieldCheck, Smartphone, Sparkles, Ticket, TicketCheck, TimerOff, TrendingUp, Users, Wallet, Wifi, Wrench } from "lucide-react";
import AppShell from "@/components/AppShell";
import { STAFF_ROLES } from "@/lib/auth";

const NAV = [
  { items: [{ href: "/admin", label: "Executive dashboard", icon: LayoutDashboard, code: "dashboard.view" }] },
  { title: "Operations", items: [
    { href: "/admin/customers", label: "Customers", icon: Users, code: "customers.view" },
    { href: "/admin/subscriptions", label: "Subscriptions", icon: ClipboardList, code: "subscriptions.view" },
    { href: "/admin/packages", label: "Packages & catalog", icon: Package, code: "catalog.view" },
    { href: "/admin/sales", label: "Sales & coverage", icon: Map, code: "coverage.view" },
    { href: "/admin/business", label: "Business accounts", icon: Building2, code: "business.manage" },
    { href: "/admin/whatsapp", label: "WhatsApp", icon: MessageCircle, code: "support.view" },
  ] },
  { label: "Public hotspot", items: [
    { href: "/admin/hotspot", label: "Hotspot overview", icon: Wifi, code: "hotspot.view" },
    { href: "/admin/hotspot/locations", label: "Hotspot locations", icon: MapPin, code: "hotspot.view" },
    { href: "/admin/hotspot/routers", label: "MikroTik routers", icon: RouterIcon, code: "hotspot.view" },
    { href: "/admin/hotspot/access-points", label: "Access points", icon: RadioTower, code: "hotspot.view" },
    { href: "/admin/hotspot/packages", label: "Packages", icon: Ticket, code: "hotspot.view" },
    { href: "/admin/hotspot/subscribers", label: "Subscribers", icon: Users, code: "hotspot.view" },
    { href: "/admin/hotspot/sessions", label: "Live sessions", icon: Activity, code: "hotspot.view" },
    { href: "/admin/hotspot/payments", label: "M-Pesa payments", icon: Smartphone, code: "hotspot.view" },
    { href: "/admin/hotspot/revenue", label: "Revenue analytics", icon: TrendingUp, code: "hotspot.view" },
    { href: "/admin/hotspot/vouchers", label: "Vouchers", icon: TicketCheck, code: "hotspot.view|finance.vouchers" },
    { href: "/admin/hotspot/bandwidth", label: "Bandwidth management", icon: Gauge, code: "hotspot.view" },
    { href: "/admin/hotspot/expired", label: "Expired subscriptions", icon: TimerOff, code: "hotspot.view" },
    { href: "/admin/hotspot/monitoring", label: "Network monitoring", icon: MonitorDot, code: "hotspot.view" },
    { href: "/admin/hotspot/setup", label: "Technical setup", icon: Wrench, code: "hotspot.view" },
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
    { href: "/admin/communications", label: "Communications", icon: Inbox, code: "permissions.manage" },
    { href: "/admin/go-live", label: "Go live & health", icon: Rocket, code: "permissions.manage" },
    { href: "/admin/speedtests", label: "Speed test", icon: Gauge, code: "quality.view" },
    { href: "/admin/network-health", label: "Network health (live)", icon: HeartPulse, code: "network.view" },
    { href: "/admin/customer-routers", label: "Customer routers", icon: RouterIcon, code: "network.view" },
    { href: "/admin/self-healing", label: "Self-healing network", icon: Sparkles, code: "network.view" },
    { href: "/admin/audit", label: "Audit trail", icon: ShieldCheck, code: "audit.view" },
    { href: "/admin/network", label: "Network overview", icon: FileText, code: "network.view" },
  ] },
];

export default function Layout({ children }: { children: React.ReactNode }) {
  return <AppShell portal="Admin Command Centre" nav={NAV} allow={(_, role) => STAFF_ROLES.includes(role)}>{children}</AppShell>;
}
