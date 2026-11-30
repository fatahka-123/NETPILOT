"use client";
/** Friendly error screen for any page (replaces Next's blank "Application error"). */
import { useEffect } from "react";

const STALE = /ChunkLoadError|Loading chunk|Failed to fetch dynamically imported module|Importing a module script failed/i;

export default function PageError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    // After a new release the browser may still reference files from the previous build: reload once to fetch the new ones.
    if (STALE.test(`${error?.name} ${error?.message}`)) {
      try {
        if (!sessionStorage.getItem("netpilot.reloaded")) { sessionStorage.setItem("netpilot.reloaded", "1"); window.location.reload(); return; }
      } catch { /* storage blocked */ }
    }
    console.error(error);
  }, [error]);
  return (
    <div className="flex min-h-[60vh] items-center justify-center p-6">
      <div className="card max-w-md p-8 text-center">
        <h1 className="text-xl font-bold">Something went wrong on this page</h1>
        <p className="mt-2 text-sm text-slate-500">Your data is safe. Try again, or reload the page. If it keeps happening, contact support{error?.digest ? ` and mention code ${error.digest}` : ""}.</p>
        <div className="mt-5 flex justify-center gap-2">
          <button onClick={() => reset()} className="rounded-xl bg-electric-500 px-4 py-2 text-sm font-semibold text-white hover:bg-electric-600">Try again</button>
          <button onClick={() => window.location.reload()} className="rounded-xl border border-slate-300 px-4 py-2 text-sm font-semibold dark:border-white/15">Reload page</button>
        </div>
      </div>
    </div>
  );
}
