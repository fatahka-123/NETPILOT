"use client";
import { useSearchParams, useRouter, usePathname } from "next/navigation";
import { Suspense } from "react";
import { PageHeader, Tabs } from "./ui";

function Inner({ title, subtitle, tabs }: { title: string; subtitle?: string; tabs: { value: string; label: string; render: () => React.ReactNode }[] }) {
  const sp = useSearchParams();
  const router = useRouter();
  const path = usePathname();
  const value = sp.get("tab") || tabs[0].value;
  const current = tabs.find((t) => t.value === value) || tabs[0];
  return (
    <div>
      <PageHeader title={title} subtitle={subtitle} />
      <Tabs tabs={tabs} value={current.value} onChange={(v) => router.replace(`${path}?tab=${v}`)} />
      <div key={current.value}>{current.render()}</div>
    </div>
  );
}

export default function TabbedPage(p: { title: string; subtitle?: string; tabs: { value: string; label: string; render: () => React.ReactNode }[] }) {
  return <Suspense><Inner {...p} /></Suspense>;
}
