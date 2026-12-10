"use client";
// Where the installed app opens: straight into the person's own portal (or sign-in).
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { homeFor, useAuth } from "@/lib/auth";
import { Spinner } from "@/components/ui";

export default function AppLauncher() {
  const { user, loading } = useAuth();
  const router = useRouter();
  useEffect(() => {
    if (loading) return;
    router.replace(user ? homeFor(user) : "/login?next=/app");
  }, [user, loading, router]);
  return <div className="grid min-h-screen place-items-center"><Spinner /></div>;
}
