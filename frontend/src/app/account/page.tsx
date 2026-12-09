"use client";
import { ArrowLeft } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { AccountContent } from "@/components/AccountSettings";
import { accountHref } from "@/lib/portals";
import AppShell from "@/components/AppShell";
import { homeFor, useAuth } from "@/lib/auth";

export default function AccountPage() {
  const { user } = useAuth();
  const router = useRouter();
  const target = user ? accountHref(homeFor(user)) : null;
  const inPortal = !!target && target.split("?")[0] !== "/account";
  useEffect(() => {
    if (inPortal) router.replace(target + (typeof window !== "undefined" ? window.location.search : ""));
  }, [inPortal, target, router]);
  if (inPortal) return null;
  return (
    <AppShell portal="My account" nav={[{ items: [{ href: user ? homeFor(user) : "/", label: "Back to my portal", icon: ArrowLeft }] }]}>
      <AccountContent />
    </AppShell>
  );
}
