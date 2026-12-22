"use client";
import { useParams } from "next/navigation";
import { Loading } from "@/components/ui";
import { useApi } from "@/lib/hooks";
import { date } from "@/lib/format";

/** Public text pages the owner edits (terms, privacy, how to buy a voucher…). */
export default function InfoPage() {
  const { slug } = useParams<{ slug: string }>();
  const { data, loading, error } = useApi<any>(`/ops/pages/${slug}/public/`);
  if (loading) return <Loading />;
  if (error || !data) return <main className="mx-auto max-w-2xl px-4 py-16 text-center"><h1 className="text-2xl font-bold">Page not found</h1></main>;
  return (
    <main className="mx-auto max-w-2xl px-4 py-16">
      <h1 className="text-3xl font-bold">{data.title}</h1>
      <div className="mt-6 space-y-4 text-slate-700 dark:text-slate-300">{String(data.body || "").split(/\n\s*\n/).map((p: string, i: number) => <p key={i} className="whitespace-pre-line">{p}</p>)}</div>
      <p className="mt-10 text-xs text-slate-400">Updated {date(data.updated_at)}</p>
    </main>
  );
}
