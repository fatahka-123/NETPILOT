"use client";
import { Heart, Package, ShoppingBag, Store } from "lucide-react";
import EcosystemShell from "@/components/EcosystemShell";

export default function Layout({ children }: { children: React.ReactNode }) {
  return <EcosystemShell portal="NetPilot Market" extra={[{ href: "/market", label: "Browse", icon: ShoppingBag }, { href: "/market/orders", label: "My orders & quotes", icon: Package }, { href: "/market?tab=favorites", label: "Favourites", icon: Heart }, { href: "/market/vendor", label: "Sell on Market", icon: Store }]}>{children}</EcosystemShell>;
}
