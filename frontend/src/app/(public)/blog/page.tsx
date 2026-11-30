"use client";
import { Empty, Loading } from "@/components/ui";
import { date } from "@/lib/format";
import { useApi } from "@/lib/hooks";

export default function Blog() {
  const { data, loading } = useApi<any>("/core/announcements/");
  return (
    <div className="mx-auto max-w-3xl px-4 py-16 sm:px-6">
      <h1 className="text-4xl font-bold">Blog & announcements</h1>
      {loading ? <Loading /> : data?.results?.length ? (
        <div className="mt-8 space-y-6">{data.results.map((a: any) => (
          <article key={a.id} className="card p-6"><p className="text-xs text-slate-500">{date(a.publish_at || a.created_at)}</p><h2 className="mt-1 text-xl font-bold">{a.title}</h2><p className="mt-2 whitespace-pre-line text-slate-600 dark:text-slate-300">{a.body}</p></article>))}</div>
      ) : <div className="mt-8"><Empty title="No announcements yet">News and service announcements will be published here.</Empty></div>}
    </div>
  );
}
