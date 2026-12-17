"use client";
/** Friendly "page not found" (replaces Next's bare 404): a way back to where the person works. */
import Link from "next/link";
import { usePathname } from "next/navigation";
import { ACCOUNT_AREAS } from "@/lib/portals";

const NAMES: Record<string, string> = {
  "/admin": "Admin dashboard", "/noc": "Network overview", "/support-desk": "Support desk", "/tech": "Technician portal",
  "/partner-portal": "Partner portal", "/business": "Business portal", "/portal": "My account",
};

export default function NotFound() {
  const path = usePathname() || "";
  const home = ACCOUNT_AREAS.find((p) => path === p || path.startsWith(p + "/")) || "/";
  return (
    <div className="flex min-h-[70vh] items-center justify-center p-6" data-testid="not-found">
      <div className="card max-w-md p-8 text-center">
        <p className="text-5xl font-black text-electric-500">404</p>
        <h1 className="mt-3 text-xl font-bold">This page doesn&apos;t exist</h1>
        <p className="mt-2 text-sm text-slate-500">The link may be old or mistyped. Nothing has been changed.</p>
        <div className="mt-5 flex justify-center gap-2">
          <button onClick={() => window.history.back()} className="rounded-xl border border-slate-300 px-4 py-2 text-sm font-semibold dark:border-white/15">Go back</button>
          <Link href={home} className="rounded-xl bg-electric-500 px-4 py-2 text-sm font-semibold text-white hover:bg-electric-600">{NAMES[home] || "Home page"}</Link>
        </div>
      </div>
    </div>
  );
}
