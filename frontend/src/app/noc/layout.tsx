"use client";
import { Activity, AlertTriangle, Sparkles, Gauge, House, Wifi, HeartPulse, FileBarChart, GitBranch, LayoutDashboard, ListChecks, Network, Radio, Router, Satellite, Settings2, Users } from "lucide-react";
import AppShell from "@/components/AppShell";

const NAV = [
  { items: [{ href: "/noc", label: "Network overview", icon: LayoutDashboard }, { href: "/noc/health", label: "Network health (live)", icon: HeartPulse }, { href: "/noc/topology", label: "Topology map", icon: GitBranch }] },
  { title: "Infrastructure", items: [
    { href: "/noc/routers", label: "MikroTik routers", icon: Router }, { href: "/noc/customer-routers", label: "Customer routers", icon: House }, { href: "/noc/access-points", label: "Access points", icon: Wifi }, { href: "/noc/starlink", label: "Starlink upstream", icon: Satellite },
    { href: "/noc/inventory", label: "Nodes, APs & VLANs", icon: Network }, { href: "/noc/subscribers", label: "Subscribers (PPPoE/RADIUS)", icon: Users }, { href: "/noc/speedtests", label: "Customer speeds", icon: Gauge, code: "quality.view" },
  ] },
  { title: "Operations", items: [
    { href: "/noc/alerts", label: "Alerts", icon: AlertTriangle }, { href: "/noc/self-healing", label: "Self-healing", icon: Sparkles }, { href: "/noc/incidents", label: "Incidents & maintenance", icon: Radio },
    { href: "/noc/changes", label: "Config changes", icon: Settings2, code: "network.manage" }, { href: "/noc/provisioning", label: "Provisioning jobs", icon: ListChecks },
    { href: "/noc/reports", label: "Reports", icon: FileBarChart }, { href: "/ai?assistant=network", label: "AI network assistant", icon: Activity, code: "ai.network" },
  ] },
];

export default function Layout({ children }: { children: React.ReactNode }) {
  return <AppShell portal="Network Operations Centre" nav={NAV} allow={(can) => can("network.view")}>{children}</AppShell>;
}
