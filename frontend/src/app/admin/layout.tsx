"use client";
import {
  Activity, AlertOctagon, Award, BarChart3, Ban, BookOpen, Boxes, Briefcase, Building2, Calculator, CalendarClock, Cable, ClipboardList,
  Cpu, CreditCard, Database, FileText, Gauge, Gift, Handshake, HardDrive, HeartPulse, Inbox, LayoutDashboard, LifeBuoy, ListChecks,
  Map, MapPin, MessageCircle, MessageSquare, MonitorDot, Navigation, NotebookPen, Package, PackageOpen, Phone, Radio, RadioTower,
  Receipt, Recycle, Rocket, Router as RouterIcon, Search, Send, Server, Settings, ShieldAlert, ShieldCheck, ShoppingCart, Smartphone,
  Sparkles, Ticket, TicketCheck, TimerOff, TrendingUp, Truck, Tv, Upload, UserCheck, UserX, Users, Wallet, Wifi, WifiOff, Wrench, Zap,
} from "lucide-react";
import AppShell from "@/components/AppShell";
import { STAFF_ROLES } from "@/lib/auth";

const O = "/admin/ops";

// Arranged like a hotspot/ISP billing panel: one section per job, each folding open.
const NAV = [
  { items: [{ href: "/admin", label: "Dashboard", icon: LayoutDashboard, code: "dashboard.view" }] },
  { title: "Customers", icon: Users, items: [
    { href: "/admin/customers", label: "All customers", icon: Users, code: "customers.view" },
    { href: "/admin/subscriptions", label: "Subscriptions & activation", icon: ClipboardList, code: "subscriptions.view" },
    { href: "/admin/business", label: "Business accounts", icon: Building2, code: "business.manage" },
    { href: "/admin/sales", label: "Leads, sales & coverage", icon: Map, code: "coverage.view" },
    { href: `${O}/customer-map`, label: "Customers' locations", icon: MapPin, code: "customers.view" },
    { href: `${O}/import`, label: "Import from a router", icon: Upload, code: "customers.create" },
  ] },
  { title: "Activation", icon: UserCheck, items: [
    { href: `${O}/users/active`, label: "Active users", icon: UserCheck, code: "subscriptions.view" },
    { href: `${O}/users/expired`, label: "Expired users", icon: TimerOff, code: "subscriptions.view" },
    { href: `${O}/users/online`, label: "Online users", icon: Wifi, code: "subscriptions.view" },
    { href: `${O}/users/offline`, label: "Offline users", icon: WifiOff, code: "subscriptions.view" },
    { href: `${O}/users/roaming`, label: "Roaming users", icon: Navigation, code: "subscriptions.view" },
    { href: `${O}/users/fup`, label: "Fair-usage (FUP) users", icon: Gauge, code: "subscriptions.view" },
    { href: `${O}/users/grace`, label: "Grace period users", icon: CalendarClock, code: "subscriptions.view" },
    { href: `${O}/compensate`, label: "Compensate users", icon: Gift, code: "subscriptions.manage" },
    { href: `${O}/blocked`, label: "Block list", icon: Ban, code: "hotspot.view" },
  ] },
  { title: "Data usage", icon: Activity, items: [
    { href: `${O}/data-usage?period=daily`, label: "Daily usage", icon: Activity, code: "reports.view|network.view" },
    { href: `${O}/data-usage?period=weekly`, label: "Weekly usage", icon: Activity, code: "reports.view|network.view" },
    { href: `${O}/data-usage?period=monthly`, label: "Monthly usage", icon: Activity, code: "reports.view|network.view" },
  ] },
  { title: "Hotspot vouchers", icon: TicketCheck, items: [
    { href: "/admin/hotspot/vouchers", label: "Vouchers & printing", icon: TicketCheck, code: "hotspot.view|finance.vouchers" },
    { href: `${O}/agents`, label: "Voucher agents", icon: Handshake, code: "hotspot.view|finance.vouchers" },
    { href: `${O}/loyalty`, label: "Loyalty points", icon: Award, code: "hotspot.view" },
  ] },
  { title: "Hotspot", icon: Wifi, items: [
    { href: "/admin/hotspot", label: "Hotspot overview", icon: Wifi, code: "hotspot.view" },
    { href: "/admin/hotspot/locations", label: "Locations & sign-in page", icon: MapPin, code: "hotspot.view" },
    { href: "/admin/hotspot/routers", label: "Hotspot routers", icon: RouterIcon, code: "hotspot.view" },
    { href: "/admin/hotspot/access-points", label: "Access points", icon: RadioTower, code: "hotspot.view" },
    { href: "/admin/hotspot/subscribers", label: "Hotspot customers", icon: Users, code: "hotspot.view" },
    { href: "/admin/hotspot/sessions", label: "Live sessions", icon: Activity, code: "hotspot.view" },
    { href: `${O}/device-passes`, label: "TV & device passes", icon: Tv, code: "hotspot.view" },
    { href: "/admin/hotspot/payments", label: "Hotspot M-Pesa payments", icon: Smartphone, code: "hotspot.view" },
    { href: "/admin/hotspot/revenue", label: "Hotspot revenue", icon: TrendingUp, code: "hotspot.view" },
    { href: "/admin/hotspot/expired", label: "Expired hotspot users", icon: TimerOff, code: "hotspot.view" },
    { href: "/admin/hotspot/monitoring", label: "Hotspot monitoring", icon: MonitorDot, code: "hotspot.view" },
    { href: "/admin/hotspot/setup", label: "Hotspot setup", icon: Wrench, code: "hotspot.view" },
  ] },
  { title: "Packages & plans", icon: Package, items: [
    { href: "/admin/packages", label: "Home & business plans", icon: Package, code: "catalog.view" },
    { href: "/admin/hotspot/packages", label: "Hotspot packages", icon: Ticket, code: "hotspot.view" },
    { href: "/admin/hotspot/bandwidth", label: "Bandwidth plans", icon: Gauge, code: "hotspot.view" },
    { href: `${O}/plan-schedule`, label: "Plan schedules & TV plans", icon: CalendarClock, code: "hotspot.view|catalog.view" },
    { href: `${O}/app-bundles`, label: "App-only & social bundles", icon: MessageSquare, code: "hotspot.view|catalog.view" },
  ] },
  { title: "Reports", icon: BarChart3, items: [
    { href: `${O}/reports`, label: "Sales reports", icon: Receipt, code: "reports.view|finance.view" },
    { href: "/admin/reports", label: "Reports & BI", icon: BarChart3, code: "reports.view" },
  ] },
  { title: "Money", icon: Wallet, items: [
    { href: "/admin/finance", label: "Payments, invoices & finance", icon: Wallet, code: "payments.view" },
    { href: `${O}/quotes`, label: "Quotes", icon: FileText, code: "finance.view" },
    { href: `${O}/payment-backup`, label: "M-Pesa backup phone", icon: Phone, code: "payments.view" },
    { href: `${O}/payroll`, label: "Salaries & pay", icon: CreditCard, code: "finance.manage" },
  ] },
  { title: "Support", icon: LifeBuoy, items: [
    { href: "/support-desk", label: "Support tickets & jobs", icon: Ticket, code: "support.view" },
    { href: "/admin/whatsapp", label: "WhatsApp", icon: MessageCircle, code: "support.view" },
    { href: `${O}/technicians`, label: "Track technicians", icon: Truck, code: "support.view|fieldops.manage" },
    { href: `${O}/troubleshoot`, label: "Troubleshooting guide", icon: Search, code: "network.view|support.view" },
  ] },
  { title: "Messages", icon: Send, items: [
    { href: `${O}/messages`, label: "Send & schedule SMS", icon: Send, code: "notifications.manage" },
    { href: "/admin/communications", label: "Broadcasts & templates", icon: Inbox, code: "permissions.manage" },
  ] },
  { title: "Network", icon: Server, items: [
    { href: "/admin/network", label: "Network overview", icon: Radio, code: "network.view" },
    { href: "/admin/network-health", label: "Network health (live)", icon: HeartPulse, code: "network.view" },
    { href: `${O}/router-tools`, label: "Router tools", icon: Wrench, code: "network.view" },
    { href: `${O}/backups`, label: "Router backups", icon: HardDrive, code: "network.view" },
    { href: "/admin/customer-routers", label: "Customer routers", icon: RouterIcon, code: "network.view" },
    { href: "/admin/self-healing", label: "Self-healing network", icon: Sparkles, code: "network.view" },
    { href: `${O}/radius-log`, label: "RADIUS log", icon: ListChecks, code: "network.view" },
    { href: "/admin/speedtests", label: "Speed test", icon: Gauge, code: "quality.view" },
  ] },
  { title: "Fibre & TR-069", icon: Cable, items: [
    { href: `${O}/fiber`, label: "Fibre map", icon: Cable, code: "network.view" },
    { href: `${O}/olt`, label: "OLT & fibre boxes (ONU)", icon: Database, code: "network.view" },
    { href: `${O}/acs`, label: "TR-069 customer routers", icon: Cpu, code: "network.view" },
  ] },
  { title: "Bulk actions", icon: Zap, items: [
    { href: `${O}/bulk`, label: "Bulk changes", icon: Zap, code: "subscriptions.manage|network.manage" },
  ] },
  { title: "Inventory & expenses", icon: PackageOpen, items: [
    { href: `${O}/inventory`, label: "Stock & assets", icon: PackageOpen, code: "finance.view" },
    { href: `${O}/shop`, label: "Shop till (POS)", icon: ShoppingCart, code: "finance.manage|payments.view" },
    { href: `${O}/budgets`, label: "Expenses & budgets", icon: Calculator, code: "finance.view" },
  ] },
  { title: "Growth", icon: Award, items: [
    { href: "/admin/rewards", label: "Rewards & referrals", icon: Award, code: "rewards.view" },
    { href: "/admin/partners", label: "Partners & resellers", icon: Handshake, code: "partners.view" },
    { href: "/admin/ecosystem", label: "Ecosystem admin", icon: Boxes, code: "community.moderate" },
    { href: "/ai", label: "AI Intelligence Centre", icon: Cpu, code: "ai.use_staff" },
  ] },
  { title: "Settings", icon: Settings, items: [
    { href: "/admin/settings", label: "Settings & integrations", icon: Settings, code: "settings.manage" },
    { href: "/admin/employees", label: "Employees & roles", icon: Briefcase, code: "staff.view" },
    { href: `${O}/pages`, label: "Site pages (terms, info)", icon: BookOpen, code: "settings.manage" },
    { href: "/admin/go-live", label: "Go live & health", icon: Rocket, code: "permissions.manage" },
    { href: `${O}/sessions`, label: "Where I'm signed in", icon: ShieldCheck, code: "" },
  ] },
  { title: "Security & logs", icon: ShieldAlert, items: [
    { href: "/admin/security", label: "Security & fraud", icon: ShieldAlert, code: "audit.view" },
    { href: "/admin/audit", label: "Audit trail", icon: AlertOctagon, code: "audit.view" },
    { href: `${O}/recycle-bin`, label: "Recycle bin", icon: Recycle, code: "audit.view" },
  ] },
  { title: "Tools", icon: NotebookPen, items: [
    { href: `${O}/notebook`, label: "My notebook", icon: NotebookPen, code: "" },
  ] },
];

export default function Layout({ children }: { children: React.ReactNode }) {
  return <AppShell portal="Admin Command Centre" nav={NAV} allow={(_, role) => STAFF_ROLES.includes(role)}>{children}</AppShell>;
}
