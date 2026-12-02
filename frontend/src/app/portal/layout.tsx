"use client";
import { Activity, Camera, Cloud, CreditCard, Gift, Headphones, Home, LayoutDashboard, Lightbulb, MessageCircle, Package, Wifi, Wrench } from "lucide-react";
import AppShell from "@/components/AppShell";

const NAV = [
  { items: [
    { href: "/portal", label: "Dashboard", icon: LayoutDashboard },
    { href: "/portal/subscription", label: "My subscription", icon: Package },
    { href: "/portal/internet", label: "Internet & speed", icon: Activity },
    { href: "/portal/payments", label: "Payments & bills", icon: CreditCard },
    { href: "/portal/support", label: "Support", icon: Headphones },
    { href: "/portal/whatsapp", label: "WhatsApp", icon: MessageCircle },
    { href: "/portal/installation", label: "Installation", icon: Wrench },
  ] },
  { title: "My services", items: [
    { href: "/portal/home", label: "Home Wi-Fi & family", icon: Home },
    { href: "/portal/rewards", label: "Rewards & referrals", icon: Gift },
    { href: "/portal/security", label: "Security & CCTV", icon: Camera },
    { href: "/portal/smart", label: "Smart living", icon: Lightbulb },
    { href: "/portal/cloud", label: "Cloud storage", icon: Cloud },
    { href: "/portal/hotspot", label: "Wi-Fi vouchers", icon: Wifi },
  ] },
];

export default function Layout({ children }: { children: React.ReactNode }) {
  return <AppShell portal="Customer portal" nav={NAV}>{children}</AppShell>;
}
