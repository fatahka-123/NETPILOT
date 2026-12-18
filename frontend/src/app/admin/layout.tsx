"use client";
import {
  Antenna, RefreshCw,
  Activity, AlertOctagon, AlertTriangle, Award, Box, Satellite, BarChart3, Ban, Bot, Plus, BookOpen, Boxes, Briefcase, Building2, Calculator, CalendarClock, Cable, ClipboardList,
  Cpu, CreditCard, Database, FileText, Gauge, Gift, Handshake, HardDrive, HeartPulse, Inbox, LayoutDashboard, LifeBuoy, ListChecks,
  Map, MapPin, MessageCircle, MessageSquare, MonitorDot, Navigation, NotebookPen, Package, PackageOpen, Phone, Radio, RadioTower,
  Receipt, Recycle, Rocket, Router as RouterIcon, Search, Send, Server, Settings, ShieldAlert, ShieldCheck, ShoppingCart, Smartphone,
  Palette, Sparkles, Ticket, TicketCheck, Download, TimerOff, TrendingUp, Truck, Tv, Upload, UserCheck, UserPlus, UserX, Users, Wallet, Wifi, WifiOff, Wrench, Zap,
  Shuffle,
} from "lucide-react";
import AppShell from "@/components/AppShell";
import { STAFF_ROLES } from "@/lib/auth";

const O = "/admin/ops";

// Arranged like a hotspot/ISP billing panel: one section per job, each folding open.
// Pinned for everyone until they choose their own (star any page to change).
const FAVOURITES = [`${O}/auto-notifications`, `${O}/acs`, `${O}/tutorials`, `${O}/sms-setup`, `${O}/pages`, `${O}/vouchers`, `${O}/users-directory`,
  `${O}/routers`, `${O}/ip-addresses`, `${O}/customer-map`, `${O}/troubleshoot`, "/ai", `${O}/import`, "/admin/customer-routers", `${O}/ppp`,
  `${O}/device-passes`, `${O}/cleanup`, `${O}/leads`, `${O}/expired-check`, `${O}/print-vouchers`, `${O}/self-install`, "/admin/hotspot/access-points"];

// Suggested quick actions (up to 6) — each person can change theirs from the top bar or the dashboard.
const QUICK = ["/admin/customers", `${O}/users-directory`, "/admin/hotspot/vouchers", `${O}/print-vouchers`, `${O}/messages`, `${O}/routers`];

const NAV = [
  { items: [{ href: "/admin", label: "Dashboard", icon: LayoutDashboard, code: "dashboard.view" },
    { href: `${O}/company-progress`, label: "Company progress", icon: TrendingUp, code: "reports.view|dashboard.view" }] },
  { title: "Customers", icon: Users, items: [
    { href: `${O}/add-user`, label: "Add new user", icon: UserPlus, code: "customers.create|customers.manage" },
    { href: `${O}/users-directory`, label: "All users", icon: Users, code: "customers.view" },
    { href: "/admin/customers", label: "Customer accounts", icon: Users, code: "customers.view" },
    { href: `${O}/leads`, label: "Leads", icon: TrendingUp, code: "sales.manage|coverage.view" },
    { href: `${O}/fup-profiles`, label: "FUP profiles", icon: Gauge, code: "customers.view" },
    { href: "/admin/subscriptions", label: "Subscriptions & activation", icon: ClipboardList, code: "subscriptions.view" },
    { href: "/admin/business", label: "Business accounts", icon: Building2, code: "business.manage" },
    { href: "/admin/sales", label: "Leads, sales & coverage", icon: Map, code: "coverage.view" },
    { href: `${O}/customer-map`, label: "Customers' locations", icon: MapPin, code: "customers.view" },
    { href: `${O}/import`, label: "Import users (router / CSV)", icon: Upload, code: "customers.create" },
  ] },
  { title: "Activation", icon: UserCheck, items: [
    { href: `${O}/users/all`, label: "Prepaid users (all)", icon: Users, code: "subscriptions.view" },
    { href: `${O}/users/active`, label: "Active users", icon: UserCheck, code: "subscriptions.view" },
    { href: `${O}/users/expired`, label: "Expired users", icon: TimerOff, code: "subscriptions.view" },
    { href: `${O}/users/online`, label: "Online users", icon: Wifi, code: "subscriptions.view" },
    { href: `${O}/users/offline`, label: "Offline users", icon: WifiOff, code: "subscriptions.view" },
    { href: `${O}/users/roaming`, label: "Roaming users", icon: Navigation, code: "subscriptions.view" },
    { href: `${O}/users/fup`, label: "Fair-usage (FUP) users", icon: Gauge, code: "subscriptions.view" },
    { href: `${O}/users/grace`, label: "Grace period users", icon: CalendarClock, code: "subscriptions.view" },
    { href: `${O}/hotspot-server`, label: "Disable hotspot server", icon: WifiOff, code: "network.view" },
    { href: `${O}/compensate`, label: "Compensate users", icon: Gift, code: "subscriptions.manage" },
    { href: `${O}/blocked`, label: "Block list", icon: Ban, code: "hotspot.view" },
  ] },
  { title: "Data usage", icon: Activity, items: [
    { href: `${O}/data-usage?period=daily`, label: "Daily usage", icon: Activity, code: "reports.view|network.view" },
    { href: `${O}/data-usage?period=weekly`, label: "Weekly usage", icon: Activity, code: "reports.view|network.view" },
    { href: `${O}/data-usage?period=monthly`, label: "Monthly usage", icon: Activity, code: "reports.view|network.view" },
  ] },
  { title: "Hotspot vouchers", icon: TicketCheck, items: [
    { href: `${O}/vouchers`, label: "All vouchers", icon: TicketCheck, code: "hotspot.view" },
    { href: `${O}/add-vouchers`, label: "Add vouchers", icon: Plus, code: "hotspot.manage" },
    { href: "/admin/hotspot/vouchers", label: "Release voucher batches", icon: TicketCheck, code: "hotspot.view|finance.vouchers" },
    { href: `${O}/print-vouchers`, label: "Print vouchers", icon: FileText, code: "hotspot.view" },
    { href: `${O}/vouchers-unused`, label: "Unused vouchers", icon: Ticket, code: "hotspot.view" },
    { href: `${O}/vouchers-used`, label: "Used vouchers", icon: TicketCheck, code: "hotspot.view" },
    { href: `${O}/users/vouchers`, label: "Voucher customers", icon: Users, code: "hotspot.view|subscriptions.view" },
    { href: `${O}/voucher-stock`, label: "Automatic voucher stock", icon: Bot, code: "hotspot.view" },
    { href: `${O}/agents`, label: "Voucher agents", icon: Handshake, code: "hotspot.view|finance.vouchers" },
    { href: `${O}/agent-sales`, label: "Agent sales report", icon: BarChart3, code: "hotspot.view|finance.view" },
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
  { title: "Packages/Plans", icon: Package, items: [
    { href: "/admin/packages", label: "Home & business plans", icon: Package, code: "catalog.view" },
    { href: "/admin/hotspot/packages", label: "Hotspot Plans", icon: Ticket, code: "hotspot.view" },
    { href: "/admin/plans/pppoe", label: "PPPOE Plans", icon: Cable, code: "catalog.view" },
    { href: "/admin/plans/static", label: "Static IP Plans", icon: MapPin, code: "catalog.view" },
    { href: "/admin/hotspot/bandwidth", label: "Bandwidth Plans", icon: Gauge, code: "catalog.view|hotspot.view" },
    { href: "/admin/plans/advanced-bandwidth", label: "Advanced Bandwidth", icon: Gauge, code: "catalog.view|hotspot.view" },
    { href: "/admin/plans/qos", label: "Quality of Service", icon: Activity, code: "catalog.view|hotspot.view" },
    { href: "/admin/plans/trials", label: "Hotspot Trials", icon: Gift, code: "hotspot.view" },
    { href: "/admin/plans/fup", label: "FUP", icon: TimerOff, code: "catalog.view" },
    { href: `${O}/plan-schedule`, label: "Schedule Plans", icon: CalendarClock, code: "hotspot.view|catalog.view" },
    { href: "/admin/plans/tv", label: "TV Plans", icon: Tv, code: "hotspot.view" },
    { href: "/admin/plans/social", label: "Social Media Bundles", icon: MessageSquare, code: "hotspot.view" },
    { href: `${O}/app-bundles`, label: "App Only Packages", icon: MessageSquare, code: "hotspot.view|catalog.view" },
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
  { title: "Tickets", icon: TicketCheck, items: [
    { href: `${O}/field-tickets`, label: "Field tickets & installations", icon: Wrench, code: "fieldops.view" },
    { href: `${O}/support-tickets`, label: "Support tickets", icon: Ticket, code: "support.view" },
  ] },
  { title: "Support", icon: LifeBuoy, items: [
    { href: "/support-desk", label: "Support desk & jobs", icon: Ticket, code: "support.view" },
    { href: "/admin/whatsapp", label: "WhatsApp", icon: MessageCircle, code: "support.view" },
    { href: `${O}/technicians`, label: "Track technicians", icon: Truck, code: "support.view|fieldops.manage" },
    { href: `${O}/troubleshoot`, label: "Troubleshooting guide", icon: Search, code: "network.view|support.view" },
  ] },
  { title: "Messages", icon: Send, items: [
    { href: `${O}/messages`, label: "Send & schedule SMS", icon: Send, code: "notifications.manage" },
    { href: `${O}/auto-notifications`, label: "Automatic messages & reminders", icon: CalendarClock, code: "notifications.manage|settings.manage" },
    { href: `${O}/sms-setup`, label: "SMS & WhatsApp setup", icon: MessageSquare, code: "notifications.manage|settings.manage" },
    { href: "/admin/communications", label: "Broadcasts & templates", icon: Inbox, code: "permissions.manage" },
  ] },
  { title: "Devices", icon: HardDrive, items: [
    { href: "/admin/devices", label: "All devices", icon: LayoutDashboard, code: "network.view" },
    { href: "/admin/devices/add", label: "Add a device", icon: Plus, code: "network.view" },
    { href: "/admin/devices/guide", label: "Install & setup guides", icon: BookOpen, code: "network.view" },
    { href: "/admin/devices/starlink", label: "Starlink dishes", icon: Satellite, code: "network.view" },
    { href: `${O}/routers`, label: "MikroTik routers", icon: RouterIcon, code: "network.view" },
    { href: "/admin/devices/access-points", label: "Access points", icon: Wifi, code: "network.view" },
    { href: "/admin/devices/omada", label: "TP-Link Omada", icon: RadioTower, code: "network.view" },
    { href: "/admin/devices/ruijie", label: "Ruijie / Reyee Cloud", icon: Radio, code: "network.view" },
    { href: "/admin/devices/olts", label: "OLTs", icon: Server, code: "network.view" },
    { href: "/admin/devices/radius", label: "RADIUS server", icon: ShieldCheck, code: "network.view" },
    { href: "/admin/devices/links", label: "Wireless links, switches & UPS", icon: Antenna, code: "network.view" },
    { href: "/admin/devices/router-upkeep", label: "Router updates & templates", icon: RefreshCw, code: "network.view" },
    { href: "/admin/customer-routers", label: "Customer routers", icon: Smartphone, code: "network.view" },
    { href: `${O}/olt`, label: "OLT & fibre boxes (ONU)", icon: Box, code: "network.view" },
    { href: `${O}/acs`, label: "TR-069 customer routers", icon: Cpu, code: "network.view" },
    { href: "/admin/network-health", label: "Performance (live)", icon: Activity, code: "network.view" },
    { href: "/admin/devices/map", label: "Network map", icon: Map, code: "network.view" },
    { href: "/admin/devices/alerts", label: "Device alerts", icon: AlertTriangle, code: "network.view" },
    { href: `${O}/backups`, label: "Router backups", icon: Database, code: "network.view" },
  ] },
  { title: "Network", icon: Server, items: [
    { href: "/admin/network", label: "Network overview", icon: Radio, code: "network.view" },
    { href: "/admin/network-health", label: "Network health (live)", icon: HeartPulse, code: "network.view" },
    { href: `${O}/routers`, label: "Routers", icon: RouterIcon, code: "network.view" },
    { href: `${O}/self-install`, label: "Self install / replace router", icon: Download, code: "network.manage" },
    { href: `${O}/router-tools`, label: "Router tools", icon: Wrench, code: "network.view" },
    { href: `${O}/load-balance`, label: "Load balance", icon: Shuffle, code: "network.view" },
    { href: `${O}/incidents`, label: "Incidents & maintenance", icon: AlertTriangle, code: "network.view" },
    { href: `${O}/ip-addresses`, label: "IP addresses", icon: MapPin, code: "network.view" },
    { href: `${O}/ppp`, label: "PPP (PPPoE)", icon: Cable, code: "network.view" },
    { href: `${O}/expired-check`, label: "Expired user getting internet", icon: AlertOctagon, code: "network.view" },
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
    { href: `${O}/cleanup`, label: "Clean up old accounts", icon: UserX, code: "audit.view" },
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
    { href: `${O}/layout-settings`, label: "Look & layout", icon: Palette, code: "" },
    { href: `${O}/staff-roles`, label: "Staff & roles", icon: Users, code: "staff.view" },
    { href: "/admin/employees", label: "Employees, shifts & permissions", icon: Briefcase, code: "staff.view" },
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
    { href: `${O}/tutorials`, label: "Tutorials", icon: BookOpen, code: "" },
    { href: `${O}/notebook`, label: "My notebook", icon: NotebookPen, code: "" },
  ] },
];

export default function Layout({ children }: { children: React.ReactNode }) {
  return <AppShell portal="Admin Command Centre" nav={NAV} favourites={FAVOURITES} quickActions={QUICK} allow={(_, role) => STAFF_ROLES.includes(role)}>{children}</AppShell>;
}
